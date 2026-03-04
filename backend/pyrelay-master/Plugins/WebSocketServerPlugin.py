"""
WebSocket server on 8765 for frontend: broadcast player_stats + map UI (myPos, portals, portalInRange).
Handle usePortal command: validate distance, send USEPORTAL from client.
"""

import asyncio
import json
import math
import threading

try:
    import websockets
except ImportError:
    websockets = None

from PluginManager import plugin, hook
from Networking.PacketHelper import createPacket

# Reuse same distance as EnterRealmPlugin
PORTAL_USE_DIST = 0.25
WS_PORT = 8765
BROADCAST_INTERVAL = 1 / 60  # 60 Hz

# Shared: set by WS thread, read by main thread in NEWTICK
_pending_use_portal_object_id = None
_pending_teleport_object_id = None
_pending_lock = threading.Lock()


def _get_portal_in_range():
    """From MapViewer STATE compute portalInRange (objectId or None)."""
    if _mvp_mod is None:
        return None
    try:
        state = _mvp_mod.STATE
        with state.lock:
            my = state.my_pos
            if my is None:
                return None
            mx, my_y = float(my.get("x", 0)), float(my.get("y", 0))
            for oid, p in state.portals.items():
                px = float(p.get("x", 0))
                py = float(p.get("y", 0))
                if math.hypot(mx - px, my_y - py) <= PORTAL_USE_DIST:
                    return oid
    except Exception:
        pass
    return None


# Cache module references so _build_payload doesn't re-import every call
_isp_mod = None
_cheat_mod = None
_mvp_mod = None


def _ensure_modules():
    global _isp_mod, _cheat_mod, _mvp_mod
    try:
        if _isp_mod is None:
            import Plugins.InformationStreamPlugin as _m; _isp_mod = _m
    except Exception:
        pass
    try:
        if _cheat_mod is None:
            import Plugins.CheatFlags as _m; _cheat_mod = _m
    except Exception:
        pass
    try:
        if _mvp_mod is None:
            import Plugins.MapViewerPlugin as _m; _mvp_mod = _m
    except Exception:
        pass


def _build_payload():
    """Build JSON payload: player_stats, inventory, equipment, cheats, map UI."""
    _ensure_modules()

    payload = {
        "player_stats": None,
        "inventory": None,
        "equipment": None,
        "cheats": None,
        "myPos": None,
        "portals": [],
        "players": [],
        "mapSize": None,
        "portalInRange": None,
    }

    if _isp_mod is not None and _cheat_mod is not None:
        try:
            pd = getattr(_isp_mod, "current_player_data", None)
            if pd is not None:
                payload["player_stats"] = {
                    "hp": getattr(pd, "hp", 0),
                    "maxHp": getattr(pd, "maxHp", 0),
                    "mp": getattr(pd, "mp", 0),
                    "maxMp": getattr(pd, "maxMp", 0),
                    "level": getattr(pd, "level", 1),
                    "fame": getattr(pd, "fame", 0),
                    "vit": getattr(pd, "vit", 0),
                    "def": getattr(pd, "defense", 0),
                    "spd": getattr(pd, "spd", 0),
                    "atk": getattr(pd, "atk", 0),
                    "dex": getattr(pd, "dex", 0),
                    "wis": getattr(pd, "wis", 0),
                }
                inv = getattr(pd, "inv", None)
                if inv is not None and len(inv) >= 20:
                    payload["equipment"] = {
                        "weapon": inv[0] if inv[0] != -1 else None,
                        "ability": inv[1] if inv[1] != -1 else None,
                        "armor": inv[2] if inv[2] != -1 else None,
                        "ring": inv[3] if inv[3] != -1 else None,
                    }
                    payload["inventory"] = [inv[i] if inv[i] != -1 else None for i in range(4, 20)]
            payload["cheats"] = dict(_cheat_mod.flags)
        except Exception:
            pass

    if _mvp_mod is not None:
        try:
            with _mvp_mod.STATE.lock:
                payload["myPos"] = _mvp_mod.STATE.my_pos
                payload["portals"] = list(_mvp_mod.STATE.portals.values())
                payload["players"] = [
                    {"objectId": oid, "x": p["x"], "y": p["y"], "name": p.get("name", ""), "isYou": p.get("isYou", False)}
                    for oid, p in _mvp_mod.STATE.players.items()
                ]
                payload["mapSize"] = _mvp_mod.STATE.map_size
            payload["portalInRange"] = _get_portal_in_range()
        except Exception:
            pass

    return payload


def _set_pending_use_portal(object_id):
    with _pending_lock:
        global _pending_use_portal_object_id
        _pending_use_portal_object_id = object_id


def _take_pending_use_portal():
    with _pending_lock:
        global _pending_use_portal_object_id
        oid = _pending_use_portal_object_id
        _pending_use_portal_object_id = None
        return oid


def _set_pending_teleport(object_id):
    with _pending_lock:
        global _pending_teleport_object_id
        _pending_teleport_object_id = object_id


def _take_pending_teleport():
    with _pending_lock:
        global _pending_teleport_object_id
        oid = _pending_teleport_object_id
        _pending_teleport_object_id = None
        return oid


_connected = None
_connected_lock = None


async def _broadcast_loop():
    """Single loop: build payload and send to all connected clients."""
    while True:
        payload = _build_payload()
        msg = json.dumps(payload)
        async with _connected_lock:
            dead = set()
            for ws in _connected:
                try:
                    await ws.send(msg)
                except Exception:
                    dead.add(ws)
            for ws in dead:
                _connected.discard(ws)
        await asyncio.sleep(BROADCAST_INTERVAL)


async def _handle_client(websocket, path):
    """Register client, handle usePortal messages, unregister on disconnect."""
    async with _connected_lock:
        _connected.add(websocket)
    try:
        async for raw in websocket:
            try:
                data = json.loads(raw)
                if data.get("type") == "usePortal":
                    oid = data.get("objectId")
                    if oid is not None:
                        _set_pending_use_portal(int(oid))
                elif data.get("type") == "teleport":
                    oid = data.get("objectId")
                    if oid is not None:
                        _set_pending_teleport(int(oid))
                elif data.get("type") == "setCheat":
                    name = data.get("name")
                    enabled = data.get("enabled", False)
                    if name and _cheat_mod is not None:
                        try:
                            _cheat_mod.set_flag(name, enabled)
                        except Exception:
                            pass
            except (json.JSONDecodeError, TypeError, ValueError):
                pass
    except Exception:
        pass
    finally:
        async with _connected_lock:
            _connected.discard(websocket)


async def _run_server():
    global _connected, _connected_lock
    _connected = set()
    _connected_lock = asyncio.Lock()
    async with websockets.serve(_handle_client, "127.0.0.1", WS_PORT, ping_interval=10, ping_timeout=5):
        await _broadcast_loop()


def _run_ws_thread():
    asyncio.run(_run_server())


@plugin(active=False)
class WebSocketServerPlugin:
    def __init__(self):
        if websockets is None:
            print("[WebSocketServer] Install 'websockets' to enable ws://127.0.0.1:{}".format(WS_PORT))
            return
        self._thread = threading.Thread(target=_run_ws_thread, daemon=True)
        self._thread.start()
        print("[WebSocketServer] ws://127.0.0.1:{} (stats + map + usePortal)".format(WS_PORT))

    @hook("NEWTICK")
    def onNewTick(self, client, packet):
        """Handle pending usePortal and teleport commands from the frontend."""
        # --- usePortal ---
        oid = _take_pending_use_portal()
        if oid is not None and _mvp_mod is not None:
            try:
                with _mvp_mod.STATE.lock:
                    portal = _mvp_mod.STATE.portals.get(oid)
                    my = _mvp_mod.STATE.my_pos
                if portal is not None and my is not None:
                    pos = getattr(client, "pos", None)
                    if pos is not None:
                        px = float(portal.get("x", 0))
                        py = float(portal.get("y", 0))
                        if math.hypot(float(pos.x) - px, float(pos.y) - py) <= PORTAL_USE_DIST:
                            pkt = createPacket("USEPORTAL")
                            pkt.objectId = oid
                            client.send(pkt)
                            print("[WebSocketServer] Sent USEPORTAL objectId={}".format(oid))
            except Exception as e:
                print("[WebSocketServer] usePortal failed:", e)

        # --- teleport ---
        toid = _take_pending_teleport()
        if toid is not None and _mvp_mod is not None:
            try:
                with _mvp_mod.STATE.lock:
                    target_player = _mvp_mod.STATE.players.get(toid)
                player_name = target_player.get("name", "") if target_player else ""
                pkt = createPacket("TELEPORT")
                pkt.objectId = toid
                pkt.playerName = player_name
                client.send(pkt)
                print("[WebSocketServer] Sent TELEPORT objectId={} name='{}'".format(toid, player_name))
            except Exception as e:
                print("[WebSocketServer] teleport failed:", e)

        return packet
