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

        # CTRL-warp: directly move client position to the requested world coord
        warp = PendingActions.take_pending_warp()
        if warp is not None and client.pos is not None:
            try:
                from Data.WorldPosData import WorldPosData
                wx, wy = warp
                client.pos = WorldPosData(wx, wy)
                client.nextPos = []
                client.records = []
                print("[PendingActions] Warped to ({:.2f}, {:.2f})".format(wx, wy))
            except Exception as e:
                print("[PendingActions] warp failed:", e)

        return packet
