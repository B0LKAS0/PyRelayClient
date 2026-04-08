"""
Consumes pending use-portal, teleport, and warp actions set by the DearPyGui frontend.
Sends USEPORTAL / TELEPORT in NEWTICK, and directly sets client.pos for warp.
Used when WebSocketServerPlugin is disabled.
"""

import math
from PluginManager import plugin, hook
from Networking.PacketHelper import createPacket

import Plugins.PendingActions as PendingActions

PORTAL_USE_DIST = 0.25


@plugin(active=True)
class PendingActionsPlugin:
    """Handle GUI-triggered Use Portal, Teleport, CTRL-warp, and ESCAPE (nexus)."""

    @hook("NEWTICK")
    def onNewTick(self, client, packet):
        """Process pending GUI actions once per tick.

        ESCAPE (nexus) is treated as highest-priority and sent before any
        other action; when requested we send it immediately and skip the rest
        of the actions for this tick.
        """
        # Highest priority: ESCAPE (nexus) request from GUI
        if PendingActions.take_pending_escape():
            try:
                pkt = createPacket("ESCAPE")
                client.send(pkt)
                print("[PendingActions] Sent ESCAPE (nexus)")
            except Exception as e:
                print("[PendingActions] ESCAPE failed:", e)
            # Nothing is more important than ESCAPE; skip other actions
            return packet

        try:
            import Plugins.MapViewerPlugin as _mvp
        except Exception:
            return packet

        # Use Portal
        oid = PendingActions.take_pending_use_portal()
        if oid is not None:
            try:
                with _mvp.STATE.lock:
                    portal = _mvp.STATE.portals.get(oid)
                    my = _mvp.STATE.my_pos
                if portal is not None and my is not None:
                    pos = getattr(client, "pos", None)
                    if pos is not None:
                        px = float(portal.get("x", 0))
                        py = float(portal.get("y", 0))
                        if math.hypot(float(pos.x) - px, float(pos.y) - py) <= PORTAL_USE_DIST:
                            pkt = createPacket("USEPORTAL")
                            pkt.objectId = oid
                            client.send(pkt)
                            print("[PendingActions] Sent USEPORTAL objectId={}".format(oid))
            except Exception as e:
                print("[PendingActions] usePortal failed:", e)

        # Create character (reconnect; CREATE is sent after MAPINFO)
        create_req = PendingActions.take_pending_create_character()
        if create_req is not None:
            try:
                setattr(client, "needsNewChar", True)
                setattr(client, "createCharParams", dict(create_req))
                try:
                    client.disconnect()
                except Exception:
                    pass
                try:
                    client.connect()
                except Exception:
                    pass
                print("[PendingActions] Requested CREATE classType={} (reconnecting)".format(create_req.get("classType")))
            except Exception as e:
                print("[PendingActions] CREATE request failed:", e)

        # Load existing character (reconnect; LOAD is sent after MAPINFO)
        load_cid = PendingActions.take_pending_load_character()
        if load_cid is not None:
            try:
                setattr(client, "needsNewChar", False)
                try:
                    client.charData.currentCharId = int(load_cid)
                except Exception:
                    pass
                try:
                    client.disconnect()
                except Exception:
                    pass
                try:
                    client.connect()
                except Exception:
                    pass
                print("[PendingActions] Requested LOAD charId={} (reconnecting)".format(load_cid))
            except Exception as e:
                print("[PendingActions] LOAD request failed:", e)

        # Teleport to player
        toid = PendingActions.take_pending_teleport()
        if toid is not None:
            try:
                with _mvp.STATE.lock:
                    target_player = _mvp.STATE.players.get(toid)
                player_name = target_player.get("name", "") if target_player else ""
                pkt = createPacket("TELEPORT")
                pkt.objectId = toid
                pkt.playerName = player_name
                client.send(pkt)
                print("[PendingActions] Sent TELEPORT objectId={} name='{}'".format(toid, player_name))
            except Exception as e:
                print("[PendingActions] teleport failed:", e)

        # Chat (PLAYERTEXT)
        chat_text = PendingActions.take_pending_chat()
        if chat_text is not None and chat_text.strip():
            try:
                pkt = createPacket("PLAYERTEXT")
                pkt.text = chat_text.strip()
                client.send(pkt)
            except Exception as e:
                print("[PendingActions] PLAYERTEXT failed:", e)

        # Request trade (by player name)
        trade_name = PendingActions.take_pending_request_trade()
        if trade_name is not None and trade_name.strip():
            try:
                pkt = createPacket("REQUESTTRADE")
                pkt.name = trade_name.strip()
                client.send(pkt)
                print("[PendingActions] Sent REQUESTTRADE name='{}'".format(trade_name.strip()))
            except Exception as e:
                print("[PendingActions] REQUESTTRADE failed:", e)

        # Shoot toward angle (e.g. left-click on map canvas)
        shoot_angle = PendingActions.take_pending_shoot_angle()
        if shoot_angle is not None:
            try:
                if client.shoot(shoot_angle):
                    pass  # shoot sent
                # else rate-limited or invalid; no need to print
            except Exception as e:
                print("[PendingActions] shoot failed:", e)

        # Inv drop (e.g. drag item onto map)
        drop_slot = PendingActions.take_pending_inv_drop()
        if drop_slot is not None:
            try:
                pd = getattr(client, "playerData", None)
                inv = getattr(pd, "inv", None) if pd else None
                if inv is not None and 0 <= drop_slot < len(inv) and inv[drop_slot] != -1:
                    from Data.SlotObjectData import SlotObjectData
                    pkt = createPacket("INVDROP")
                    pkt.slotObject = SlotObjectData(client.objectId, drop_slot, inv[drop_slot])
                    pkt.unknownByte = -1
                    client.send(pkt)
                    print("[PendingActions] Sent INVDROP slot={} type={}".format(drop_slot, inv[drop_slot]))
            except Exception as e:
                print("[PendingActions] INVDROP failed:", e)

        # CTRL-warp: teleport toward click, capped at safe radius. No tile/object checks.
        warp = PendingActions.take_pending_warp()
        if warp is not None and client.pos is not None:
            try:
                from Data.WorldPosData import WorldPosData
                import Plugins.CheatFlags as CheatFlags

                target_x, target_y = warp
                ox, oy = float(client.pos.x), float(client.pos.y)
                dx = target_x - ox
                dy = target_y - oy
                dist = math.hypot(dx, dy)
                max_step = CheatFlags.get_value("warp_safe_radius", 1.8)
                max_step = max(0.25, min(5.0, float(max_step)))

                if dist < 1e-6:
                    wx, wy = ox, oy
                elif dist <= max_step:
                    wx, wy = target_x, target_y
                else:
                    scale = max_step / dist
                    wx = ox + dx * scale
                    wy = oy + dy * scale

                client.pos = WorldPosData(wx, wy)
                client.nextPos = []
                client.goto_target = None
                print("[PendingActions] Warped to ({:.2f}, {:.2f})".format(wx, wy))
            except Exception as e:
                print("[PendingActions] warp failed:", e)

        return packet
