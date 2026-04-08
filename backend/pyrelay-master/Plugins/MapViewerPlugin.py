"""
MapViewerPlugin.py  —  Serves /state.json and /sprites/ on port 8766 for frontend center canvas.
WebSocket runs on 8765 separately. Tile/portal/player state from MAPINFO and UPDATE.
"""

import json
import os
import re
import threading
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import unquote

from PluginManager import plugin, hook
import Constants.ClassIds as ClassIds
from Constants.StatTypes import StatTypes

# ---------------------------------------------------------------------------
# Config — port 8766 so WebSocket can use 8765
# ---------------------------------------------------------------------------
PORT                   = 8766
MAP_VIEWER_FPS         = 60
TILES_XML_PATH         = "Resources/tiles.xml"
OBJECTS_XML_PATH       = "Resources/objects.xml"
GROUND_TILES_JSON_PATH = "Resources/ground-tiles.json"
SPRITES_DIR            = "Resources/sprites"
PORTALS_DIR            = os.path.join(SPRITES_DIR, "portals")
TILE_SRC_PX            = 8
SHEET_COLS             = 16
ATLAS_NAME             = "groundTiles"

PLAYER_TYPES = set(ClassIds.ALL)

# In Nexus, the portal that leads to the Realm is object type 1810 (Nexus Portal).
# This is the one we show player count 0/85 and name above.
REALM_PORTAL_OBJECT_TYPE = 1810  # Nexus Portal
GUILD_HALL_PORTAL_OBJECT_TYPE = 1839  # Guild Hall portal in Nexus

# Regex to parse player count from portal name stat (e.g. "Realm of the Mad God (42/85)")
_PORTAL_COUNT_RE = re.compile(r"\((\d+)/(\d+)\)")


def _parse_portal_player_count(stats):
    """
    Parse current/max player count from portal stats.
    Uses CONNECTSTAT (41) for current count, and NAMESTAT (31) string for (current)/(max) as in FameFarm1.
    Returns (num_players, max_players); max_players may be None to use default 85 for realm.
    """
    num_players = None
    max_players = None
    name_str = None
    if not stats:
        return None, None, None
    for s in stats:
        st = getattr(s, "statType", -1)
        if st == StatTypes.CONNECTSTAT:
            num_players = getattr(s, "statValue", None)
            if num_players is not None:
                num_players = int(num_players)
        elif st == StatTypes.NAMESTAT and getattr(s, "isStringStat", lambda: False)():
            raw = getattr(s, "strStatValue", None)
            if raw:
                name_str = raw
                m = _PORTAL_COUNT_RE.search(raw)
                if m:
                    num_players = int(m.group(1)) if num_players is None else num_players
                    max_players = int(m.group(2))
    return num_players, max_players, name_str

# ---------------------------------------------------------------------------
# Startup data loading
# ---------------------------------------------------------------------------

def _hex(s):
    s = s.strip()
    return int(s, 16) if s.lower().startswith("0x") else int(s)


def _load_ground_tiles_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            print("[MapViewer] Loaded ground-tiles.json ({} sheets)".format(len(data)))
            return data
    except Exception as e:
        print("[MapViewer] ground-tiles.json load failed:", e)
    return {}


def _build_tile_info(path, ground_tiles_data):
    info = {}
    try:
        root = ET.parse(path).getroot()
    except Exception as e:
        print("[MapViewer] tiles.xml parse error:", e)
        return info

    for g in root.findall("Ground"):
        t = g.get("type")
        if not t:
            continue
        t_int = _hex(t)
        raw_col = g.findtext("Color")
        if raw_col:
            try:
                c = _hex(raw_col)
                color = "#{:06x}".format(c)
            except Exception:
                color = "#1a1a2e"
        else:
            color = "#1a1a2e"

        tex = g.find("./Texture")
        if tex is None:
            tex = g.find("./RandomTexture/Texture")
        sheet = ""
        idx = 0
        if tex is not None:
            sheet = (tex.findtext("File") or "").strip()
            raw_idx = tex.findtext("Index")
            if raw_idx:
                try:
                    idx = _hex(raw_idx)
                except Exception:
                    idx = 0

        entry = {"color": color, "sheet": sheet, "idx": idx}
        if sheet and ground_tiles_data:
            sheet_data = ground_tiles_data.get(sheet, {})
            rect_data = sheet_data.get(str(idx)) or sheet_data.get(str(hex(idx)))
            if isinstance(rect_data, dict) and "x" in rect_data and "y" in rect_data:
                entry["atlas"] = ATLAS_NAME
                entry["rect"] = [
                    int(rect_data.get("x", 0)),
                    int(rect_data.get("y", 0)),
                    int(rect_data.get("w", 8)),
                    int(rect_data.get("h", 8)),
                ]
        info[t_int] = entry

    print("[MapViewer] Loaded {} tile types from tiles.xml".format(len(info)))
    return info


def _normalize_for_match(s):
    s = (s or "").lower().replace("'s", "").replace("'", "").replace(" portal", "").strip()
    return "".join(c for c in s if c.isalnum() or c.isspace()).replace(" ", "")


def _build_portal_image_lookup():
    lookup = {}
    if not os.path.isdir(PORTALS_DIR):
        return lookup
    for fname in os.listdir(PORTALS_DIR):
        if not fname.lower().endswith(".png"):
            continue
        stem = fname[:-4]
        key = _normalize_for_match(stem)
        lookup[key] = "portals/{}".format(fname)
    return lookup


def _best_portal_image(portal_name, cat, image_lookup):
    if cat == "vault":
        return "portals/vault_portal.png" if os.path.isfile(os.path.join(SPRITES_DIR, "portals", "vault_portal.png")) else ""
    if cat == "pet":
        return "portals/pet_yard.png" if os.path.isfile(os.path.join(SPRITES_DIR, "portals", "pet_yard.png")) else ""
    if cat == "guild":
        return "portals/guild_hall.png" if os.path.isfile(os.path.join(SPRITES_DIR, "portals", "guild_hall.png")) else ""
    if cat == "realm":
        for name in ("Battle for the Nexus.png", "realm_portal.png"):
            if os.path.isfile(os.path.join(PORTALS_DIR, name)):
                return "portals/{}".format(name)
        return ""
    key = _normalize_for_match(portal_name)
    if key in image_lookup:
        return image_lookup[key]
    for file_key, path in image_lookup.items():
        if len(file_key) < 4:
            continue
        if key in file_key or file_key in key:
            return path
    return ""


def _build_portal_map(path):
    portal_map = {}
    try:
        root = ET.parse(path).getroot()
    except Exception:
        return portal_map
    image_lookup = _build_portal_image_lookup()
    for obj in root.findall(".//Object"):
        t = obj.get("type")
        if not t:
            continue
        t_int = _hex(t)
        if not (obj.find("Portal") is not None or obj.findtext("Class") == "Portal"):
            continue
        name = obj.get("id") or obj.findtext("DisplayId") or "Portal"
        nl = name.lower()
        if "vault" in nl or "storage" in nl:
            cat = "vault"
        elif "pet" in nl or "yard" in nl:
            cat = "pet"
        elif "guild" in nl or "hall" in nl:
            cat = "guild"
        elif "realm" in nl or "nexus" in nl:
            cat = "realm"
        else:
            cat = "dungeon"
        img = _best_portal_image(name, cat, image_lookup)
        portal_map[t_int] = {"name": name, "cat": cat, "img": img}
    # Ensure 1810 (Nexus Portal) is always treated as realm portal for 0/85 + name display
    if REALM_PORTAL_OBJECT_TYPE not in portal_map:
        img = _best_portal_image("Nexus Portal", "realm", image_lookup)
        portal_map[REALM_PORTAL_OBJECT_TYPE] = {"name": "Nexus Portal", "cat": "realm", "img": img}
    else:
        portal_map[REALM_PORTAL_OBJECT_TYPE]["cat"] = "realm"
        portal_map[REALM_PORTAL_OBJECT_TYPE]["name"] = "Nexus Portal"
    # Ensure 1839 is mapped to Guild Hall and uses guild_hall.png
    if GUILD_HALL_PORTAL_OBJECT_TYPE not in portal_map:
        img = _best_portal_image("Guild Hall", "guild", image_lookup)
        portal_map[GUILD_HALL_PORTAL_OBJECT_TYPE] = {"name": "Guild Hall", "cat": "guild", "img": img}
    else:
        portal_map[GUILD_HALL_PORTAL_OBJECT_TYPE]["cat"] = "guild"
        portal_map[GUILD_HALL_PORTAL_OBJECT_TYPE]["name"] = "Guild Hall"
        portal_map[GUILD_HALL_PORTAL_OBJECT_TYPE]["img"] = _best_portal_image("Guild Hall", "guild", image_lookup)
    print("[MapViewer] Loaded {} portal types".format(len(portal_map)))
    return portal_map


def _build_object_type_groups(path):
    """
    Parse objects.xml and return type -> group mapping for debug tree.
    Returns dict: "Pet" | "Player" | "Projectile" | "Container" | "Enemy" -> list of object type ints.
    """
    out = {"Pet": [], "Player": [], "Projectile": [], "Container": [], "Enemy": []}
    try:
        root = ET.parse(path).getroot()
    except Exception:
        return out
    for obj in root.findall(".//Object"):
        t = obj.get("type")
        if not t:
            continue
        try:
            t_int = _hex(t)
        except (ValueError, TypeError):
            continue
        cls = (obj.findtext("Class") or "").strip()
        has_pet = obj.find("Pet") is not None
        has_player = obj.find("Player") is not None
        has_container = obj.find("Container") is not None
        has_enemy = obj.find("Enemy") is not None
        if cls == "Pet" or has_pet:
            out["Pet"].append(t_int)
        if cls == "Player" or has_player:
            out["Player"].append(t_int)
        if cls == "Projectile":
            out["Projectile"].append(t_int)
        if cls == "Container" or has_container:
            out["Container"].append(t_int)
        if cls == "Enemy" or has_enemy:
            out["Enemy"].append(t_int)
    return out


def _build_object_type_names(path):
    """
    Parse objects.xml and return type_int -> id_string for debug tree display names.
    Returns dict: int (object type) -> str (id attribute, e.g. "Loot Bag 0").
    """
    out = {}
    try:
        root = ET.parse(path).getroot()
    except Exception:
        return out
    for obj in root.findall(".//Object"):
        t = obj.get("type")
        if not t:
            continue
        try:
            t_int = _hex(t)
        except (ValueError, TypeError):
            continue
        name = (obj.get("id") or obj.findtext("DisplayId") or "").strip()
        if name:
            out[t_int] = name
    return out


_ground_tiles_data = _load_ground_tiles_json(GROUND_TILES_JSON_PATH)
try:
    TILE_INFO = _build_tile_info(TILES_XML_PATH, _ground_tiles_data)
except Exception as e:
    print("[MapViewer] tile info load failed:", e)
    TILE_INFO = {}

try:
    PORTAL_MAP = _build_portal_map(OBJECTS_XML_PATH)
except Exception as e:
    print("[MapViewer] portal map load failed:", e)
    PORTAL_MAP = {}

# ---------------------------------------------------------------------------
# Shared state (used by HTTP and WebSocket)
# ---------------------------------------------------------------------------

class _State:
    def __init__(self):
        self.lock = threading.Lock()
        self.full_tiles = {}
        self.players = {}
        self.enemies = {}
        self.portals = {}
        self.objects = {}
        self.my_pos = None
        self.map_name = ""
        self.map_size = {"w": 0, "h": 0}

    def reset(self):
        self.full_tiles.clear()
        self.players.clear()
        self.enemies.clear()
        self.portals.clear()
        self.objects.clear()
        self.my_pos = None
        self.map_name = ""
        self.map_size = {"w": 0, "h": 0}


STATE = _State()

try:
    STATE.object_type_groups = _build_object_type_groups(OBJECTS_XML_PATH)
except Exception as e:
    print("[MapViewer] object type groups load failed:", e)
    STATE.object_type_groups = {}

try:
    STATE.object_type_names = _build_object_type_names(OBJECTS_XML_PATH)
except Exception as e:
    print("[MapViewer] object type names load failed:", e)
    STATE.object_type_names = {}

# In-memory tilemap cache for current session.
# Keyed by map name (e.g. "Nexus", "Vault", dungeon names). We only persist
# tiles and map_size; players/enemies/portals/objects are always live.
_TILEMAP_CACHE = {}

# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------

class _Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _send(self, code, body, ct):
        self.send_response(code)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = unquote(self.path.split("?")[0])
        if path in ("/", "/index.html"):
            html = _HTML.replace("POLL_MS", str(max(1, round(1000 / MAP_VIEWER_FPS))))
            self._send(200, html.encode(), "text/html; charset=utf-8")
            return
        if path == "/state.json":
            with STATE.lock:
                tile_data = {}
                for k, t_int in STATE.full_tiles.items():
                    ti = TILE_INFO.get(t_int)
                    if ti:
                        tile_data[k] = ti
                    else:
                        tile_data[k] = {"color": "#1a1a2e", "sheet": "", "idx": 0}
                payload = {
                    "myPos": STATE.my_pos,
                    "mapName": STATE.map_name,
                    "mapSize": STATE.map_size,
                    "tiles": tile_data,
                    "players": list(STATE.players.values()),
                    "enemies": list(STATE.enemies.values()),
                    "portals": list(STATE.portals.values()),
                    "objects": list(STATE.objects.values()),
                }
            self._send(200, json.dumps(payload).encode(), "application/json")
            return
        if path.startswith("/sprites/"):
            rel = path[len("/sprites/"):].lstrip("/").replace("..", "")
            fpath = os.path.join(SPRITES_DIR, rel)
            if os.path.isfile(fpath):
                with open(fpath, "rb") as f:
                    self._send(200, f.read(), "image/png")
            else:
                self._send(404, b"", "text/plain")
            return
        self._send(404, b"not found", "text/plain")


# Minimal HTML for standalone map viewer page (frontend will use state.json in center canvas)
_HTML = r"""<!doctype html><html><head><meta charset="utf-8"><title>Map</title></head><body><p>Map state at <a href="/state.json">/state.json</a>. Use frontend center canvas.</p><script>setTimeout(function(){ location.href="/state.json"; }, 100);</script></body></html>"""

_server_thread = None

def _start_server():
    srv = HTTPServer(("127.0.0.1", PORT), _Handler)
    print("[MapViewer] http://127.0.0.1:{} (state.json, sprites)".format(PORT))
    srv.serve_forever()


# ---------------------------------------------------------------------------
# Plugin
# ---------------------------------------------------------------------------

@plugin(active=True)
class MapViewerPlugin:
    def __init__(self):
        global _server_thread
        if not (_server_thread and _server_thread.is_alive()):
            _server_thread = threading.Thread(target=_start_server, daemon=True)
            _server_thread.start()

    @hook("MAPINFO")
    def onMapInfo(self, client, packet):
        global _TILEMAP_CACHE
        new_name = getattr(packet, "displayName", None) or getattr(packet, "name", "")
        new_size = {
            "w": getattr(packet, "width", 0),
            "h": getattr(packet, "height", 0),
        }
        with STATE.lock:
            # Save current map's tiles into session cache before switching.
            if STATE.map_name and STATE.full_tiles:
                # Shallow copies are enough; values are ints.
                _TILEMAP_CACHE[STATE.map_name] = {
                    "tiles": dict(STATE.full_tiles),
                    "map_size": dict(STATE.map_size),
                }

            STATE.reset()
            STATE.map_name = new_name
            STATE.map_size = new_size

            # If we've seen this map before in this session, restore its tiles.
            cached = _TILEMAP_CACHE.get(new_name)
            if cached:
                STATE.full_tiles.update(cached.get("tiles", {}))
                if cached.get("map_size"):
                    STATE.map_size = dict(cached["map_size"])
        return packet

    @hook("UPDATE")
    def onUpdate(self, client, packet):
        try:
            with STATE.lock:
                for t in (packet.tiles or []):
                    key = "{},{}".format(int(t.x), int(t.y))
                    new_type = int(t.type)
                    # Only update if tile is new or type changed — avoids visual shift on re-sends
                    if key not in STATE.full_tiles or STATE.full_tiles[key] != new_type:
                        STATE.full_tiles[key] = new_type
                for o in (packet.newObjs or []):
                    otype = int(o.objectType)
                    pos = o.status.pos
                    if pos is None:
                        continue
                    oid = o.status.objectId
                    ox, oy = float(pos.x), float(pos.y)

                    if otype in PLAYER_TYPES:
                        pdata = {"x": ox, "y": oy, "name": "", "isYou": (oid == client.objectId),
                                 "hp": 0, "maxHp": 0, "mp": 0, "maxMp": 0,
                                 "level": 0, "fame": 0,
                                 "atk": 0, "def": 0, "spd": 0, "vit": 0, "wis": 0, "dex": 0,
                                 "eq": [-1, -1, -1, -1]}
                        _PSTAT_MAP = {
                            StatTypes.NAMESTAT:    ("name",  True),
                            StatTypes.HPSTAT:      ("hp",    False),
                            StatTypes.MAXHPSTAT:   ("maxHp", False),
                            StatTypes.MPSTAT:      ("mp",    False),
                            StatTypes.MAXMPSTAT:   ("maxMp", False),
                            StatTypes.LEVELSTAT:   ("level", False),
                            StatTypes.CURRFAMESTAT:("fame",  False),
                            StatTypes.ATTACKSTAT:  ("atk",   False),
                            StatTypes.DEFENSESTAT: ("def",   False),
                            StatTypes.SPEEDSTAT:   ("spd",   False),
                            StatTypes.VITALITYSTAT:("vit",   False),
                            StatTypes.WISDOMSTAT:  ("wis",   False),
                            StatTypes.DEXTERITYSTAT:("dex",  False),
                        }
                        for s in (o.status.stats or []):
                            st = getattr(s, "statType", -1)
                            if st in _PSTAT_MAP:
                                k, is_str = _PSTAT_MAP[st]
                                pdata[k] = getattr(s, "strStatValue" if is_str else "statValue", pdata[k])
                            elif StatTypes.INVENTORY0STAT <= st <= StatTypes.INVENTORY3STAT:
                                pdata["eq"][st - StatTypes.INVENTORY0STAT] = getattr(s, "statValue", -1)
                        STATE.players[oid] = pdata

                    elif otype in PORTAL_MAP:
                        pm = PORTAL_MAP[otype]
                        num_players, max_from_stat, name_str = _parse_portal_player_count(o.status.stats)
                        max_players = max_from_stat if max_from_stat is not None else (85 if pm["cat"] == "realm" else 0)
                        # Use realm name from name stat if present (e.g. "Realm of the Mad God (42/85)" -> "Realm of the Mad God")
                        label = pm["name"]
                        if name_str:
                            label = _PORTAL_COUNT_RE.sub("", name_str).strip() or label
                        STATE.portals[oid] = {
                            "x": ox, "y": oy,
                            "label": label, "cat": pm["cat"],
                            "img": pm.get("img", ""),
                            "objectId": oid,
                            "objectType": otype,
                            "numPlayers": num_players if num_players is not None else 0,
                            "maxPlayers": max_players,
                        }

                    else:
                        odata = {"x": ox, "y": oy, "type": otype}
                        # Capture HP/MAXHP for destructible blockers (walls) and other objects.
                        try:
                            for s in (o.status.stats or []):
                                st = getattr(s, "statType", -1)
                                if st == StatTypes.HPSTAT:
                                    odata["hp"] = int(getattr(s, "statValue", 0) or 0)
                                elif st == StatTypes.MAXHPSTAT:
                                    odata["maxHp"] = int(getattr(s, "statValue", 0) or 0)
                        except Exception:
                            pass
                        STATE.objects[oid] = odata

                for oid in (packet.drops or []):
                    STATE.players.pop(oid, None)
                    STATE.portals.pop(oid, None)
                    STATE.objects.pop(oid, None)

        except Exception:
            import traceback
            traceback.print_exc()
        return packet

    @hook("NEWTICK")
    def onNewTick(self, client, packet):
        try:
            with STATE.lock:
                _TICK_PSTAT = {
                    StatTypes.HPSTAT:      ("hp",    False),
                    StatTypes.MAXHPSTAT:   ("maxHp", False),
                    StatTypes.MPSTAT:      ("mp",    False),
                    StatTypes.MAXMPSTAT:   ("maxMp", False),
                    StatTypes.LEVELSTAT:   ("level", False),
                    StatTypes.CURRFAMESTAT:("fame",  False),
                    StatTypes.NAMESTAT:    ("name",  True),
                    StatTypes.ATTACKSTAT:  ("atk",   False),
                    StatTypes.DEFENSESTAT: ("def",   False),
                    StatTypes.SPEEDSTAT:   ("spd",   False),
                    StatTypes.VITALITYSTAT:("vit",   False),
                    StatTypes.WISDOMSTAT:  ("wis",   False),
                    StatTypes.DEXTERITYSTAT:("dex",   False),
                }
                for status in (packet.statuses or []):
                    oid = status.objectId
                    pos = getattr(status, "pos", None)
                    if oid in STATE.players:
                        if pos is not None:
                            STATE.players[oid]["x"] = float(pos.x)
                            STATE.players[oid]["y"] = float(pos.y)
                        for s in (getattr(status, "stats", None) or []):
                            st = getattr(s, "statType", -1)
                            if st in _TICK_PSTAT:
                                k, is_str = _TICK_PSTAT[st]
                                STATE.players[oid][k] = getattr(s, "strStatValue" if is_str else "statValue", STATE.players[oid].get(k))
                            elif StatTypes.INVENTORY0STAT <= st <= StatTypes.INVENTORY3STAT:
                                idx = st - StatTypes.INVENTORY0STAT
                                if "eq" not in STATE.players[oid]:
                                    STATE.players[oid]["eq"] = [-1, -1, -1, -1]
                                STATE.players[oid]["eq"][idx] = getattr(s, "statValue", -1)
                    elif oid in STATE.objects:
                        # Non-player objects: keep position (if present) and update hp/maxHp if sent.
                        if pos is not None:
                            STATE.objects[oid]["x"] = float(pos.x)
                            STATE.objects[oid]["y"] = float(pos.y)
                        try:
                            for s in (getattr(status, "stats", None) or []):
                                st = getattr(s, "statType", -1)
                                if st == StatTypes.HPSTAT:
                                    STATE.objects[oid]["hp"] = int(getattr(s, "statValue", 0) or 0)
                                elif st == StatTypes.MAXHPSTAT:
                                    STATE.objects[oid]["maxHp"] = int(getattr(s, "statValue", 0) or 0)
                        except Exception:
                            pass
                    elif oid in STATE.portals:
                        num_p, max_p, name_str = _parse_portal_player_count(getattr(status, "stats", None) or [])
                        if num_p is not None:
                            STATE.portals[oid]["numPlayers"] = num_p
                        if max_p is not None:
                            STATE.portals[oid]["maxPlayers"] = max_p
                        if name_str:
                            label = _PORTAL_COUNT_RE.sub("", name_str).strip()
                            if label:
                                STATE.portals[oid]["label"] = label
        except Exception:
            pass
        return packet

    @hook("GOTO")
    def onGoto(self, client, packet):
        try:
            if getattr(packet, "objectId", -1) == client.objectId:
                pos = getattr(packet, "pos", None)
                if pos:
                    with STATE.lock:
                        STATE.my_pos = {"x": float(pos.x), "y": float(pos.y)}
        except Exception:
            pass
        return packet
