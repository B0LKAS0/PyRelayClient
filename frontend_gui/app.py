"""
DearPyGui main application — game UI matching mockup.

Layout
------
Left  (280 px) : character stats header · Chat&Map / Cheats tabs · minimap at bottom
Center (flex)  : action buttons · map canvas · map name footer
Right (300 px) : Inventory / Vault / Stats selector · item-slot drawlist grids
"""

import json
import math
import os
import sys
import time as _time

import dearpygui.dearpygui as dpg

from . import sprites
from . import map_renderer

# ── pyrelay module handles ──────────────────────────────────────────────────
_map_viewer      = None
_cheat_flags     = None
_isp             = None
_wasd_plugin     = None
_follow_plugin   = None
_pending_actions = None
_vault_state     = None


def _ensure_pyrelay(pyrelay_root: str):
    global _map_viewer, _cheat_flags, _isp, _wasd_plugin, _follow_plugin, _pending_actions, _vault_state
    if _map_viewer is not None:
        return
    if pyrelay_root not in sys.path:
        sys.path.insert(0, pyrelay_root)
    try:
        import Plugins.MapViewerPlugin as m
        _map_viewer = m
    except Exception:
        pass
    try:
        import Plugins.CheatFlags as m
        _cheat_flags = m
    except Exception:
        pass
    try:
        import Plugins.InformationStreamPlugin as m
        _isp = m
    except Exception:
        pass
    try:
        import Plugins.WasdPlugin as m
        _wasd_plugin = m
    except Exception:
        pass
    try:
        import Plugins.FollowPlugin as m
        _follow_plugin = m
    except Exception:
        pass
    try:
        import Plugins.PendingActions as m
        _pending_actions = m
    except Exception:
        pass
    try:
        import Plugins.VaultStatePlugin as m
        _vault_state = m
    except Exception:
        pass


# ── layout tags ─────────────────────────────────────────────────────────────
_MAIN_WIN   = "main_window"
_MAP_DL     = "map_drawlist"
_MINI_DL    = "minimap_drawlist"
_EQUIP_DL   = "equip_drawlist"
_BAG_DL     = "bag_drawlist"
_POTION_DL  = "potion_drawlist"
_VAULT_DL   = "vault_drawlist"
_POT_DL     = "potions_drawlist"
_GIFT_DL    = "gift_drawlist"

# ── session tracking ─────────────────────────────────────────────────────────
_session_start       = _time.monotonic()
_session_fame_base   = None     # first fame value seen (set lazily)
_tracked_map_name    = ""       # last map we started timing
_map_entry_time      = None     # monotonic when the map last changed

# Cache for objects tree to avoid rebuilding every frame
_objects_tree_cache_hash = None  # hash of current tree data
_objects_tree_built_once = False # whether tree was built at least once

# ── frame state ──────────────────────────────────────────────────────────────
_mouse_wheel_delta = 0.0
_view_state = {
    "view_offset_x": 0.0,
    "view_offset_y": 0.0,
    "scale":         8.0,
    "auto_follow":   True,
    "last_mouse_x":  0.0,
    "last_mouse_y":  0.0,
    "dragging":      False,
    "f11_held":      False,
    "tile_outlines": True,
}
_snapshot        = {}
_canvas_size     = [800, 600]
_minimap_size    = [220, 220]
_PORTAL_USE_DIST = 0.25
_current_bag     = 0    # 0 = Bag 1 (inv 0-7), 1 = Bag 2 (inv 8-15), 2 = Bag 3 (inv 16-23)

# ── keybinds (settings popup) ─────────────────────────────────────────────────
_KEYBINDS_DEFAULTS = {
    "move_up":        dpg.mvKey_W,
    "move_down":      dpg.mvKey_S,
    "move_left":      dpg.mvKey_A,
    "move_right":     dpg.mvKey_D,
    "ability":        dpg.mvKey_Spacebar,
    "inventory":      dpg.mvKey_I,
    "minimap":        dpg.mvKey_M,
    "nearby_players": dpg.mvKey_F5,
    "debug_panel":    dpg.mvKey_F6,
    "object_panel":   dpg.mvKey_F7,
    "nexus":          dpg.mvKey_R,   # Nexus / ESCAPE
}
_KEYBINDS = dict(_KEYBINDS_DEFAULTS)
_KEYBIND_LISTENING = None   # action_id when waiting for key
_KEYBIND_PREV_DOWN = set()
_KEY_DISPLAY = {
    dpg.mvKey_Spacebar: "Space",
    dpg.mvKey_Escape:   "Esc",
    dpg.mvKey_Return:   "Enter",
    dpg.mvKey_Tab:      "Tab",
    dpg.mvKey_Up:       "Up",
    dpg.mvKey_Down:     "Down",
    dpg.mvKey_Left:     "Left",
    dpg.mvKey_Right:    "Right",
    dpg.mvKey_Insert:   "Insert",
    dpg.mvKey_Delete:   "Delete",
    dpg.mvKey_Home:     "Home",
    dpg.mvKey_End:      "End",
    dpg.mvKey_Prior:    "PgUp",
    dpg.mvKey_Next:     "PgDn",
    dpg.mvKey_0: "0", dpg.mvKey_1: "1", dpg.mvKey_2: "2", dpg.mvKey_3: "3",
    dpg.mvKey_4: "4", dpg.mvKey_5: "5", dpg.mvKey_6: "6", dpg.mvKey_7: "7",
    dpg.mvKey_8: "8", dpg.mvKey_9: "9",
    dpg.mvKey_F1:  "F1",  dpg.mvKey_F2:  "F2",  dpg.mvKey_F3:  "F3",
    dpg.mvKey_F4:  "F4",  dpg.mvKey_F5:  "F5",  dpg.mvKey_F6:  "F6",
    dpg.mvKey_F7:  "F7",  dpg.mvKey_F8:  "F8",  dpg.mvKey_F9:  "F9",
    dpg.mvKey_F10: "F10", dpg.mvKey_F11: "F11", dpg.mvKey_F12: "F12",
}
# Map every letter key by its constant value
for _letter_attr in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    _k = getattr(dpg, f"mvKey_{_letter_attr}")
    _KEY_DISPLAY[_k] = _letter_attr

# Scannable keys for keybind capture (letters + extras above)
_SCANNABLE_KEYS = list(_KEY_DISPLAY.keys())

def _key_display(key):
    return _KEY_DISPLAY.get(key, f"Key{key}")

# ── persisted settings (AppData/Local/RotmgPlayer) ───────────────────────────
_SETTINGS_DIR = os.path.join(os.environ.get("LOCALAPPDATA", ""), "RotmgPlayer")
_SETTINGS_FILE = os.path.join(_SETTINGS_DIR, "settings.json")


def _ensure_settings_dir():
    """Create settings directory in AppData/Local if it does not exist."""
    if _SETTINGS_DIR and not os.path.isdir(_SETTINGS_DIR):
        try:
            os.makedirs(_SETTINGS_DIR, exist_ok=True)
        except OSError:
            pass


def _load_settings():
    """
    Load settings from AppData/Local/RotmgPlayer/settings.json.
    Returns a dict with keys: keybinds (dict of action_id -> int), tile_outlines (bool), resolution (str).
    """
    _ensure_settings_dir()
    out = {"keybinds": {}, "tile_outlines": True, "resolution": "1440\u00d7860"}
    if not os.path.isfile(_SETTINGS_FILE):
        return out
    try:
        with open(_SETTINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data.get("keybinds"), dict):
            out["keybinds"] = {k: int(v) for k, v in data["keybinds"].items() if isinstance(v, (int, float))}
        if "tile_outlines" in data:
            out["tile_outlines"] = bool(data["tile_outlines"])
        if isinstance(data.get("resolution"), str) and data["resolution"]:
            out["resolution"] = data["resolution"]
    except Exception:
        pass
    return out


def _save_settings():
    """Write current settings to AppData/Local/RotmgPlayer/settings.json."""
    _ensure_settings_dir()
    try:
        keybinds = dict(_KEYBINDS) if _KEYBINDS else {}
        resolution = "1440\u00d7860"
        if dpg.does_item_exist("res_picker"):
            resolution = dpg.get_value("res_picker") or resolution
        data = {
            "keybinds": keybinds,
            "tile_outlines": _view_state.get("tile_outlines", True),
            "resolution": resolution,
        }
        with open(_SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass

# ── slot grid constants ──────────────────────────────────────────────────────
_SLOT      = 56   # px per bag/vault slot square
_EQ_SLOT   = 72   # px per equipment slot (larger, centred)
_SPAD      =  3   # px gap between slots
_COLS      =  4

def _dl_w(cols: int = _COLS) -> int:
    return cols * _SLOT + (cols - 1) * _SPAD

def _dl_h(rows: int) -> int:
    return rows * _SLOT + (rows - 1) * _SPAD

# ── colours ──────────────────────────────────────────────────────────────────
_C_SLOT_FULL   = (28,  28,  40, 255)
_C_SLOT_EMPTY  = (16,  16,  24, 255)
_C_BORDER_FULL = (70,  90, 120, 255)
_C_BORDER_NONE = (40,  40,  58, 255)
_C_ITEM_TEXT   = (210, 200, 150, 255)
_C_HDR         = (150, 170, 210, 255)
_C_SUBTEXT     = (100, 100, 120, 255)


# ── snapshot reader ──────────────────────────────────────────────────────────
def _read_state():
    global _snapshot
    s = {
        "tiles": {}, "players": [], "portals": [], "objects": [],
        "my_pos": None, "map_size": {"w": 0, "h": 0}, "map_name": "",
        "player_stats": None, "inventory": None, "equipment": None,
        "cheats": {}, "portal_in_range": None,
        "vault": None, "vault_potions": None, "vault_gift": None,
    }
    if _map_viewer is not None:
        try:
            with _map_viewer.STATE.lock:
                st = _map_viewer.STATE
                for k, t_int in st.full_tiles.items():
                    s["tiles"][k] = t_int
                s["players"] = [dict(p, objectId=oid) for oid, p in st.players.items()]
                s["portals"] = [dict(p) for p in st.portals.values()]
                s["objects"] = [dict(o, objectId=oid) for oid, o in st.objects.items()]
                s["my_pos"]  = dict(st.my_pos) if st.my_pos else None
                s["map_size"] = dict(st.map_size)
                s["map_name"] = st.map_name or ""
        except Exception:
            pass
    if _isp is not None:
        try:
            pd = getattr(_isp, "current_player_data", None)
            if pd is not None:
                s["player_stats"] = {
                    "hp":    getattr(pd, "hp",      0),
                    "maxHp": getattr(pd, "maxHp",   0),
                    "mp":    getattr(pd, "mp",      0),
                    "maxMp": getattr(pd, "maxMp",   0),
                    "level": getattr(pd, "level",   1),
                    "fame":  getattr(pd, "fame",    0),
                    "vit":   getattr(pd, "vit",     0),
                    "def":   getattr(pd, "defense", 0),
                    "spd":   getattr(pd, "spd",     0),
                    "atk":   getattr(pd, "atk",     0),
                    "dex":   getattr(pd, "dex",     0),
                    "wis":   getattr(pd, "wis",     0),
                }
                inv = getattr(pd, "inv", None)
                if inv is not None and len(inv) >= 20:
                    s["equipment"] = [inv[i] if inv[i] != -1 else None for i in range(4)]
                    # Read up to 24 inventory slots (3 bags of 8); pad with None if shorter
                    raw_inv = [inv[i] if inv[i] != -1 else None for i in range(4, min(len(inv), 28))]
                    while len(raw_inv) < 24:
                        raw_inv.append(None)
                    s["inventory"] = raw_inv
        except Exception:
            pass
    if _cheat_flags is not None:
        try:
            s["cheats"] = dict(_cheat_flags.flags)
        except Exception:
            pass
    if _vault_state is not None:
        try:
            # Vault is stored by account guid (like FameFarm); use current client's guid
            current_guid = ""
            if _isp is not None:
                current_guid = getattr(_isp, "current_guid", "") or ""
            vault_by_guid = getattr(_vault_state, "vault_by_guid", {}) or {}
            vd = vault_by_guid.get(current_guid, {})
            # Debug output once per second max
            import time as _time
            now = int(_time.monotonic())
            if not hasattr(_read_state, "_last_vault_debug") or now > _read_state._last_vault_debug:
                _read_state._last_vault_debug = now
                guid_short = current_guid[:8] if current_guid else "EMPTY"
                print(f"[app.py] current_guid={guid_short}... vault_keys={list(vault_by_guid.keys())[:2]} has_data={bool(vd)} vault_len={len(vd.get('vault', []))}")
            raw = vd.get("vault", [])
            s["vault"] = [x if x != -1 else None for x in (raw + [-1] * 32)[:32]]
            raw = vd.get("potions", [])
            s["vault_potions"] = [x if x != -1 else None for x in (raw + [-1] * 8)[:8]]
            raw = vd.get("gift", [])
            s["vault_gift"] = [x if x != -1 else None for x in (raw + [-1] * 16)[:16]]
        except Exception as e:
            print(f"[app.py] vault error: {e}")
            s["vault"] = [None] * 32
            s["vault_potions"] = [None] * 8
            s["vault_gift"] = [None] * 16
    else:
        # No vault plugin: show empty slots so vault panel still updates
        s["vault"] = [None] * 32
        s["vault_potions"] = [None] * 8
        s["vault_gift"] = [None] * 16
    if _map_viewer is not None and s["my_pos"]:
        try:
            mx, my2 = float(s["my_pos"]["x"]), float(s["my_pos"]["y"])
            for p in s["portals"]:
                if math.hypot(mx - float(p.get("x", 0)), my2 - float(p.get("y", 0))) <= _PORTAL_USE_DIST:
                    s["portal_in_range"] = p.get("objectId")
                    break
        except Exception:
            pass
    _snapshot = s


def _handle_wasd():
    if _wasd_plugin is None:
        return
    try:
        w = dpg.is_key_down(_KEYBINDS.get("move_up",    dpg.mvKey_W))
        a = dpg.is_key_down(_KEYBINDS.get("move_left",  dpg.mvKey_A))
        s = dpg.is_key_down(_KEYBINDS.get("move_down",  dpg.mvKey_S))
        d = dpg.is_key_down(_KEYBINDS.get("move_right", dpg.mvKey_D))  # noqa: E741
        _wasd_plugin.set_keys(w, a, s, d)
    except Exception:
        pass


def _update_view():
    my = _snapshot.get("my_pos")
    if my and _view_state["auto_follow"]:
        # Backend already smooths at 120fps; snap camera directly to avoid
        # double-smoothing micro-jitters between backend and frontend.
        _view_state["view_offset_x"] = float(my.get("x", 0)) + 0.5
        _view_state["view_offset_y"] = float(my.get("y", 0)) + 0.5


# ── slot grid drawing ────────────────────────────────────────────────────────
def _draw_slots(dl_tag: str, items: list, cols: int = _COLS, labels: list = None,
                slot_size: int = None):
    """Redraw an item-slot grid onto a drawlist. labels (optional) shown below each slot."""
    s = slot_size if slot_size is not None else _SLOT
    dpg.delete_item(dl_tag, children_only=True)
    for idx, item_id in enumerate(items):
        r, c = divmod(idx, cols)
        x0 = c * (s + _SPAD)
        y0 = r * (s + _SPAD)
        x1, y1 = x0 + s, y0 + s
        has = item_id is not None
        dpg.draw_rectangle(
            (x0, y0), (x1, y1),
            fill=_C_SLOT_FULL if has else _C_SLOT_EMPTY,
            color=_C_BORDER_FULL if has else _C_BORDER_NONE,
            thickness=1, rounding=3, parent=dl_tag,
        )
        if has:
            label = str(item_id)
            tx = x0 + max(0, (s - len(label) * 7) // 2)
            ty = y0 + (s - 13) // 2
            dpg.draw_text((tx, ty), label, color=_C_ITEM_TEXT, size=13, parent=dl_tag)
        if labels and idx < len(labels):
            lbl = labels[idx]
            lx = x0 + max(0, (s - len(lbl) * 6) // 2)
            ly = y1 - 14
            dpg.draw_text((lx, ly), lbl, color=(120, 120, 140, 200), size=10, parent=dl_tag)


def _draw_potion_slots(dl_tag: str, items: list = None):
    """Draw 3 slim potion slots (blank slot style, same as bag/equip). items: [id or None, ...] for sprite/ID display."""
    if items is None:
        items = [None, None, None]
    slot_w = (_EQ_SLOT * 4 + _SPAD * 3 - _SPAD * 2) // 3  # 97px
    slot_h = 26
    dpg.delete_item(dl_tag, children_only=True)
    for i in range(3):
        item_id = items[i] if i < len(items) else None
        x0 = i * (slot_w + _SPAD)
        x1 = x0 + slot_w
        has = item_id is not None
        dpg.draw_rectangle(
            (x0, 0), (x1, slot_h),
            fill=_C_SLOT_FULL if has else _C_SLOT_EMPTY,
            color=_C_BORDER_FULL if has else _C_BORDER_NONE,
            thickness=1, rounding=3, parent=dl_tag,
        )
        if has:
            label = str(item_id)
            tx = x0 + max(0, (slot_w - len(label) * 7) // 2)
            ty = (slot_h - 13) // 2
            dpg.draw_text((tx, ty), label, color=_C_ITEM_TEXT, size=13, parent=dl_tag)


def _update_nearby_players():
    """Rebuild the nearby-players table each frame (only when visible)."""
    try:
        if not dpg.is_item_visible("nearby_popup"):
            return
    except Exception:
        return

    players = _snapshot.get("players") or []
    my_pos  = _snapshot.get("my_pos")
    mx = float(my_pos["x"]) if my_pos else 0.0
    my = float(my_pos["y"]) if my_pos else 0.0

    sort_mode = dpg.get_value("nearby_sort") if dpg.does_item_exist("nearby_sort") else "Distance"

    rows = []
    for p in players:
        if p.get("isYou"):
            continue
        px, py = float(p.get("x", 0)), float(p.get("y", 0))
        dist = math.hypot(px - mx, py - my)
        hp, maxhp = p.get("hp", 0), p.get("maxHp", 0)
        mp, maxmp = p.get("mp", 0), p.get("maxMp", 0)
        hp_pct = hp / max(1, maxhp)
        eq = p.get("eq") or [-1, -1, -1, -1]
        eq_str = " / ".join(str(e) if e != -1 else "--" for e in eq[:4])
        rows.append({
            "name":    p.get("name") or "?",
            "dist":    dist,
            "hp":      f"{hp}/{maxhp}",
            "mp":      f"{mp}/{maxmp}",
            "hp_pct":  hp_pct,
            "level":   p.get("level", 0),
            "fame":    p.get("fame", 0),
            "eq_str":  eq_str,
        })

    if sort_mode == "Name":
        rows.sort(key=lambda r: r["name"].lower())
    elif sort_mode == "HP%":
        rows.sort(key=lambda r: r["hp_pct"])
    else:
        rows.sort(key=lambda r: r["dist"])

    # Delete old rows and repopulate
    try:
        dpg.delete_item("nearby_table", children_only=True, slot=1)
    except Exception:
        return

    for r in rows:
        with dpg.table_row(parent="nearby_table"):
            dpg.add_text(r["name"], color=_C_HDR)
            dpg.add_text(f"{r['dist']:.1f}")
            col = (80, 200, 80, 255) if r["hp_pct"] > 0.5 else (200, 80, 80, 255)
            dpg.add_text(r["hp"], color=col)
            dpg.add_text(r["mp"], color=(80, 120, 220, 255))
            dpg.add_text(str(r["level"]) if r["level"] else "--")
            dpg.add_text(str(r["fame"])  if r["fame"]  else "--")
            dpg.add_text(r["eq_str"], color=_C_SUBTEXT)


def _fmt_duration(secs: float) -> str:
    """Format elapsed seconds as HH:MM:SS."""
    s = int(secs)
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def _update_session(ps, map_name: str):
    """Update session tracking widgets each frame."""
    global _session_fame_base, _tracked_map_name, _map_entry_time

    now = _time.monotonic()
    active_str = _fmt_duration(now - _session_start)

    fame = ps.get("fame", 0) if ps else None
    if fame is not None:
        if _session_fame_base is None:
            _session_fame_base = fame
        elapsed_min = (now - _session_start) / 60.0
        fpm = (fame - _session_fame_base) / max(0.01, elapsed_min)
        dpg.set_value("sess_fame", f"Fame: {fame}")
        dpg.set_value("sess_fpm",  f"Fame/min: {fpm:.1f}")

    dpg.set_value("sess_active", f"Active: {active_str}")

    if map_name and map_name != _tracked_map_name:
        _tracked_map_name = map_name
        _map_entry_time   = now

    game_str = _fmt_duration(now - _map_entry_time) if _map_entry_time else "00:00:00"
    dpg.set_value("sess_game",     f"Game: {_tracked_map_name or '--'}")
    dpg.set_value("sess_gametime", f"In game: {game_str}")


# ── public entry ─────────────────────────────────────────────────────────────
def run(pyrelay_root: str, resources_root: str):
    import traceback
    try:
        _run_inner(pyrelay_root, resources_root)
    except Exception:
        traceback.print_exc()
        input("\n[GUI] Crashed — press Enter to close...")


def _run_inner(pyrelay_root: str, resources_root: str):
    global _mouse_wheel_delta, _current_bag, _KEYBINDS, _view_state

    _ensure_pyrelay(pyrelay_root)
    # Load persisted settings before building UI
    _loaded_settings = _load_settings()
    for k, v in _loaded_settings.get("keybinds", {}).items():
        if k in _KEYBINDS_DEFAULTS:
            _KEYBINDS[k] = v
    _view_state["tile_outlines"] = _loaded_settings.get("tile_outlines", True)

    map_renderer.set_cheat_flags(_cheat_flags)
    tile_info  = _map_viewer.TILE_INFO  if _map_viewer else {}
    portal_map = _map_viewer.PORTAL_MAP if _map_viewer else {}

    dpg.create_context()

    _tex_registry = dpg.add_texture_registry()
    sprites.init_sprites(resources_root, texture_registry_tag=_tex_registry)
    ground_tex = sprites.get_ground_tiles_texture()
    ground_w, ground_h = sprites.get_ground_tiles_size()

    _res_w, _res_h = 1440, 860
    try:
        _res_str = _loaded_settings.get("resolution", "1440\u00d7860") or "1440\u00d7860"
        _parts = _res_str.replace("\u00d7", "x").split("x")
        if len(_parts) >= 2:
            _res_w = int(_parts[0].strip())
            _res_h = int(_parts[1].strip())
    except Exception:
        pass
    dpg.create_viewport(title="RotMG Player", width=_res_w, height=_res_h, decorated=False, resizable=False)
    dpg.setup_dearpygui()

    # ── global dark theme ────────────────────────────────────────────────────
    with dpg.theme() as _theme:
        with dpg.theme_component(dpg.mvAll):
            dpg.add_theme_color(dpg.mvThemeCol_WindowBg,       ( 10,  10,  16, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ChildBg,        ( 16,  16,  24, 255))
            dpg.add_theme_color(dpg.mvThemeCol_FrameBg,        ( 28,  28,  42, 255))
            dpg.add_theme_color(dpg.mvThemeCol_FrameBgHovered, ( 36,  36,  54, 255))
            dpg.add_theme_color(dpg.mvThemeCol_Button,         ( 35,  55,  90, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered,  ( 50,  80, 125, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ButtonActive,   ( 25,  45,  75, 255))
            dpg.add_theme_color(dpg.mvThemeCol_Header,         ( 35,  55,  90, 255))
            dpg.add_theme_color(dpg.mvThemeCol_HeaderHovered,  ( 50,  80, 125, 255))
            dpg.add_theme_color(dpg.mvThemeCol_Tab,            ( 22,  32,  52, 255))
            dpg.add_theme_color(dpg.mvThemeCol_TabHovered,     ( 50,  80, 125, 255))
            dpg.add_theme_color(dpg.mvThemeCol_TabActive,      ( 40,  62,  98, 255))
            dpg.add_theme_color(dpg.mvThemeCol_TitleBgActive,  ( 20,  24,  40, 255))
            dpg.add_theme_color(dpg.mvThemeCol_Separator,      ( 45,  45,  65, 255))
            dpg.add_theme_color(dpg.mvThemeCol_CheckMark,      ( 90, 200, 110, 255))
            dpg.add_theme_color(dpg.mvThemeCol_Text,           (210, 212, 220, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ScrollbarBg,    ( 10,  10,  16, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrab,  ( 45,  55,  80, 255))
            dpg.add_theme_style(dpg.mvStyleVar_WindowRounding,  4)
            dpg.add_theme_style(dpg.mvStyleVar_ChildRounding,   4)
            dpg.add_theme_style(dpg.mvStyleVar_FrameRounding,   3)
            dpg.add_theme_style(dpg.mvStyleVar_GrabRounding,    3)
            dpg.add_theme_style(dpg.mvStyleVar_TabRounding,     4)
            dpg.add_theme_style(dpg.mvStyleVar_WindowPadding,   6, 6)
            dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing,     6, 4)
    dpg.bind_theme(_theme)

    with dpg.theme() as _hp_theme:
        with dpg.theme_component(dpg.mvProgressBar):
            dpg.add_theme_color(dpg.mvThemeCol_PlotHistogram, (200, 45, 45, 255))
            dpg.add_theme_color(dpg.mvThemeCol_FrameBg,       ( 60, 15, 15, 255))

    with dpg.theme() as _mp_theme:
        with dpg.theme_component(dpg.mvProgressBar):
            dpg.add_theme_color(dpg.mvThemeCol_PlotHistogram, ( 45, 95, 215, 255))
            dpg.add_theme_color(dpg.mvThemeCol_FrameBg,       ( 12, 25,  60, 255))

    with dpg.theme() as _titlebar_theme:
        with dpg.theme_component(dpg.mvChildWindow):
            dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (18, 18, 28, 255))

    # ── mouse wheel handler ──────────────────────────────────────────────────
    def _on_wheel(sender, app_data, user_data):
        global _mouse_wheel_delta
        try:
            if isinstance(app_data, (int, float)):
                _mouse_wheel_delta = float(app_data)
            elif isinstance(app_data, (list, tuple)) and app_data:
                _mouse_wheel_delta = float(app_data[0])
        except Exception:
            pass

    with dpg.handler_registry():
        dpg.add_mouse_wheel_handler(callback=_on_wheel)

    DL_W = _dl_w()  # 4-column drawlist width

    # ═══════════════════════════ WINDOW LAYOUT ════════════════════════════════
    with dpg.window(tag=_MAIN_WIN, no_title_bar=True):

        # ── callbacks ────────────────────────────────────────────────────────
        def _on_center():
            my = _snapshot.get("my_pos")
            if my:
                _view_state["view_offset_x"] = float(my.get("x", 0)) + 0.5
                _view_state["view_offset_y"] = float(my.get("y", 0)) + 0.5

        def _on_toggle_follow():
            _view_state["auto_follow"] = not _view_state["auto_follow"]

        def _on_use_portal():
            oid = _snapshot.get("portal_in_range")
            if oid is not None and _pending_actions is not None:
                try:
                    _pending_actions.set_pending_use_portal(oid)
                except Exception:
                    pass

        def _on_cheat(name, value):
            if _cheat_flags is not None and name in _cheat_flags.flags:
                _cheat_flags.set_flag(name, value)
                # Keep checkbox in sync immediately so sync loop doesn't overwrite before next frame
                try:
                    dpg.set_value(f"cheat_{name}", bool(value))
                except Exception:
                    pass

        def _on_set_follow():
            try:
                name = dpg.get_value("follow_name_input") or ""
                if _follow_plugin is not None:
                    _follow_plugin.set_follow_target_from_gui(name.strip() or None)
            except Exception:
                pass

        def _select_right(panel: str):
            for t in ("inv_panel", "vault_panel", "stats_panel"):
                try:
                    dpg.configure_item(t, show=(t == panel))
                except Exception:
                    pass

        def _set_bag(idx: int):
            global _current_bag
            _current_bag = idx

        def _on_fullscreen():
            try:
                dpg.toggle_viewport_fullscreen()
            except Exception:
                pass

        def _on_settings():
            try:
                dpg.set_value("settings_tile_outlines", _view_state.get("tile_outlines", True))
                dpg.show_item("settings_modal")
            except Exception:
                pass

        # Compact top bar: actions + settings/fullscreen only (no title or map name)
        with dpg.child_window(tag="title_bar", height=36, border=False, no_scrollbar=True):
            dpg.bind_item_theme("title_bar", _titlebar_theme)
            with dpg.group(horizontal=True):
                dpg.add_spacer(width=8)
                dpg.add_button(label=" Center ",         callback=lambda: _on_center())
                dpg.add_spacer(width=3)
                dpg.add_button(label=" Follow ",         tag="btn_follow_top", callback=lambda: _on_toggle_follow())
                dpg.add_spacer(width=3)
                dpg.add_button(label=" Use Portal ",     callback=lambda: _on_use_portal())
                dpg.add_spacer(width=3)
                dpg.add_button(label=" Nearby Players ", callback=lambda: dpg.show_item("nearby_popup"))
                dpg.add_spacer(width=3)
                dpg.add_button(label=" Debug ", callback=lambda: dpg.show_item("debug_popup"))
                dpg.add_spacer(width=20)
                dpg.add_button(label="  \u2699  ", tag="btn_settings",   callback=_on_settings)
                dpg.add_spacer(width=4)
                dpg.add_button(label=" \u26f6 Fullscreen ", tag="btn_fullscreen", callback=_on_fullscreen)
                dpg.add_spacer(width=8)
        dpg.add_text(tag="top_map_name", default_value="", show=False)

        dpg.add_spacer(height=2)

        # ── three-column body ─────────────────────────────────────────────────
        with dpg.group(horizontal=True):

            # ╔══════════════ LEFT PANEL (280px) ══════════════╗
            with dpg.child_window(width=280, border=True, tag="left_panel", no_scrollbar=True, resizable_x=False, resizable_y=False):

                # ── Session info ──────────────────────────────────────────────
                dpg.add_text("Session", color=_C_HDR)
                dpg.add_separator()
                dpg.add_text(tag="sess_fame",    default_value="Fame: --",      color=_C_SUBTEXT)
                dpg.add_text(tag="sess_fpm",     default_value="Fame/min: --",  color=_C_SUBTEXT)
                dpg.add_text(tag="sess_active",  default_value="Active: --",    color=_C_SUBTEXT)
                dpg.add_separator()
                dpg.add_text(tag="sess_game",    default_value="Game: --",      color=_C_SUBTEXT)
                dpg.add_text(tag="sess_gametime",default_value="In game: --",   color=_C_SUBTEXT)
                dpg.add_separator()

                # Tab bar: Chat & Map  |  Cheats
                with dpg.tab_bar(tag="left_tabs"):

                    with dpg.tab(label="Chat & Map"):
                        # height=-270: fills tab space leaving exactly:
                        #   input(~28) + spacer(8) + minimap(220) + bottom(12) = 268px + 2px buffer
                        dpg.add_child_window(tag="chat_log", height=-270, border=True, no_scrollbar=True)
                        with dpg.group(horizontal=True):
                            dpg.add_input_text(tag="chat_input", hint="Message...", width=-55)
                            dpg.add_button(label="Send", width=-1)
                        dpg.add_spacer(height=8)
                        # Minimap: 12px padding each side; width updated dynamically each frame
                        with dpg.group(horizontal=True):
                            dpg.add_spacer(width=12)
                            dpg.add_drawlist(tag=_MINI_DL, width=220, height=220)  # height fixed; width updated each frame
                        dpg.add_spacer(height=12)

                    with dpg.tab(label="Cheats", tag="cheats_tab"):
                        dpg.add_spacer(height=4)
                        for lbl, key in (
                            ("Auto Nexus",          "autonexus"),
                            ("Auto Ability",        "autoability"),
                            ("Auto Dodge",          "autododge"),
                            ("Auto Loot",           "autoloot"),
                            ("Projectile Noclip",   "projectileNoclip"),
                            ("Follow (auto-walk)",  "follow"),
                            ("CTRL Teleport",       "ctrl_teleport"),
                        ):
                            dpg.add_checkbox(
                                label=lbl, tag=f"cheat_{key}",
                                callback=lambda s, v, u, k=key: _on_cheat(k, v),
                            )
                        dpg.add_separator()
                        dpg.add_text("Follow target:", color=_C_SUBTEXT)
                        dpg.add_input_text(tag="follow_name_input", hint="Player name", width=-1)
                        dpg.add_button(label="Set Follow Target", width=-1,
                                       callback=lambda: _on_set_follow())

            # ╔══════════════ CENTER (flex) ══════════════╗
            # width=-322 leaves 320px for the right panel
            with dpg.child_window(width=-322, border=True, tag="center_panel", no_scrollbar=True, resizable_x=False, resizable_y=False):
                dpg.add_drawlist(tag=_MAP_DL, width=-1, height=-1)
                dpg.add_text(tag="map_name_text", default_value="", show=False)

            # ╔══════════════ RIGHT PANEL (320px) ══════════════╗
            with dpg.child_window(width=320, border=True, tag="right_panel", no_scrollbar=True, resizable_x=False, resizable_y=False):

                # HP / MP bars at the very top of the right panel
                dpg.add_progress_bar(tag="hp_bar", default_value=1.0, width=-1, overlay="HP")
                dpg.add_spacer(height=2)
                dpg.add_progress_bar(tag="mp_bar", default_value=1.0, width=-1, overlay="MP")
                dpg.bind_item_theme("hp_bar", _hp_theme)
                dpg.bind_item_theme("mp_bar", _mp_theme)
                dpg.add_separator()

                # Selector row — 3 equal buttons centred in right panel (304px inner)
                # 3×97 + 2×4 = 299 → left pad (304-299)//2 = 2
                _inv_btn_w, _inv_gap = 97, 4
                _inv_row_w = 3 * _inv_btn_w + 2 * _inv_gap
                _inv_pad = max(0, (304 - _inv_row_w) // 2)
                with dpg.group(horizontal=True):
                    dpg.add_spacer(width=_inv_pad)
                    dpg.add_button(label=" Inventory ", width=_inv_btn_w,
                                   callback=lambda: _select_right("inv_panel"))
                    dpg.add_spacer(width=_inv_gap)
                    dpg.add_button(label="  Vault   ", width=_inv_btn_w,
                                   callback=lambda: _select_right("vault_panel"))
                    dpg.add_spacer(width=_inv_gap)
                    dpg.add_button(label="  Stats   ", width=_inv_btn_w,
                                   callback=lambda: _select_right("stats_panel"))
                dpg.add_separator()

                # ── Inventory panel ──────────────────────────────────────────
                # Equipment slots: _EQ_SLOT px each, 4 cols → DL width = 4*72+3*3 = 297px
                # Right panel inner ≈ 320-16=304px → left pad = (304-297)//2 = 3px
                _EQ_W   = 4 * _EQ_SLOT + 3 * _SPAD   # 297
                _eq_pad = max(0, (304 - _EQ_W) // 2)
                with dpg.child_window(tag="inv_panel", show=True, border=False):
                    dpg.add_spacer(height=4)
                    with dpg.group(horizontal=True):
                        dpg.add_spacer(width=_eq_pad)
                        dpg.add_drawlist(tag=_EQUIP_DL, width=_EQ_W, height=_EQ_SLOT)
                    dpg.add_spacer(height=8)
                    dpg.add_separator()
                    dpg.add_spacer(height=4)
                    # Bag selector — 3×90 + 2×6 = 282px, centred in 304px → 11px pad each side
                    with dpg.group(horizontal=True):
                        dpg.add_spacer(width=11)
                        dpg.add_button(label="  Bag 1  ", width=90, tag="bag_btn_1",
                                       callback=lambda: _set_bag(0))
                        dpg.add_spacer(width=6)
                        dpg.add_button(label="  Bag 2  ", width=90, tag="bag_btn_2",
                                       callback=lambda: _set_bag(1))
                        dpg.add_spacer(width=6)
                        dpg.add_button(label="  Bag 3  ", width=90, tag="bag_btn_3",
                                       callback=lambda: _set_bag(2))
                    # Bag drawlist: 4 cols × _SLOT px, centred in ~304px inner width
                    _bag_pad = max(0, (304 - DL_W) // 2)
                    with dpg.group(horizontal=True):
                        dpg.add_spacer(width=_bag_pad)
                        dpg.add_drawlist(tag=_BAG_DL, width=DL_W, height=_dl_h(2))
                    dpg.add_spacer(height=6)
                    # Potion slots: 3 slim slots matching equip width (_EQ_W=297px)
                    # each slot = (297 - 2*3) / 3 = 97px wide, 26px tall
                    _POT_SLOT_W = (_EQ_W - 2 * _SPAD) // 3   # 97px
                    _POT_SLOT_H = 26
                    _pot_dl_w   = 3 * _POT_SLOT_W + 2 * _SPAD  # 297px
                    with dpg.group(horizontal=True):
                        dpg.add_spacer(width=_eq_pad)
                        dpg.add_drawlist(tag=_POTION_DL, width=_pot_dl_w, height=_POT_SLOT_H)

                # ── Vault panel ───────────────────────────────────────────────
                # DL_W=233px centred in ~304px → 35px left pad
                _vault_pad = max(0, (304 - DL_W) // 2)
                with dpg.child_window(tag="vault_panel", show=False, border=False):
                    with dpg.tab_bar(tag="vault_tabs"):
                        with dpg.tab(label="Vault"):
                            dpg.add_text("Vault Storage", color=_C_HDR)
                            dpg.add_text("(Enter vault to populate)", color=_C_SUBTEXT)
                            with dpg.group(horizontal=True):
                                dpg.add_spacer(width=_vault_pad)
                                dpg.add_drawlist(tag=_VAULT_DL, width=DL_W, height=_dl_h(8))
                        with dpg.tab(label="Potions"):
                            dpg.add_text("Potion Vault", color=_C_HDR)
                            dpg.add_text("(Enter vault to populate)", color=_C_SUBTEXT)
                            with dpg.group(horizontal=True):
                                dpg.add_spacer(width=_vault_pad)
                                dpg.add_drawlist(tag=_POT_DL, width=DL_W, height=_dl_h(2))
                        with dpg.tab(label="Gift Chest"):
                            dpg.add_text("Gift Chest", color=_C_HDR)
                            dpg.add_text("(Enter vault to populate)", color=_C_SUBTEXT)
                            with dpg.group(horizontal=True):
                                dpg.add_spacer(width=_vault_pad)
                                dpg.add_drawlist(tag=_GIFT_DL, width=DL_W, height=_dl_h(4))

                # ── Stats panel ───────────────────────────────────────────────
                # Each stat row is ~120px; centre in 304px → ~92px left pad
                with dpg.child_window(tag="stats_panel", show=False, border=False):
                    dpg.add_text("Base Stats", color=_C_HDR)
                    dpg.add_separator()
                    dpg.add_spacer(height=8)
                    for row in (("ATK", "rs_atk", "DEF", "rs_def"),
                                ("SPD", "rs_spd", "DEX", "rs_dex"),
                                ("VIT", "rs_vit", "WIS", "rs_wis")):
                        with dpg.group(horizontal=True):
                            dpg.add_spacer(width=82)
                            dpg.add_text(f"{row[0]}:", color=_C_SUBTEXT)
                            dpg.add_text(tag=row[1], default_value="--")
                            dpg.add_spacer(width=20)
                            dpg.add_text(f"{row[2]}:", color=_C_SUBTEXT)
                            dpg.add_text(tag=row[3], default_value="--")
                        dpg.add_spacer(height=4)

    # ── bind primary window ──────────────────────────────────────────────────
    dpg.set_primary_window(_MAIN_WIN, True)

    # ── Settings modal — must be top-level (not inside any window) ────────────
    def _start_listen_key(action_id):
        global _KEYBIND_LISTENING
        _KEYBIND_LISTENING = action_id
        try:
            dpg.set_value(f"kb_btn_{action_id}", "Press key...")
        except Exception:
            pass

    def _reset_keybinds():
        global _KEYBINDS
        _KEYBINDS.clear()
        _KEYBINDS.update(_KEYBINDS_DEFAULTS)
        for aid in _KEYBINDS:
            try:
                dpg.set_value(f"kb_btn_{aid}", _key_display(_KEYBINDS[aid]))
            except Exception:
                pass

    def _close_settings(save_first=False):
        try:
            if save_first:
                _save_settings()
            dpg.hide_item("settings_modal")
        except Exception:
            pass

    with dpg.window(tag="settings_modal", modal=True, show=False,
                    width=440, height=400, no_title_bar=False,
                    label="\u2699  Settings"):
        with dpg.tab_bar(tag="settings_tabs"):
            with dpg.tab(label="Audio"):
                dpg.add_spacer(height=8)
                dpg.add_text("Audio options (placeholder)", color=_C_SUBTEXT)
            with dpg.tab(label="Graphics"):
                dpg.add_spacer(height=12)
                dpg.add_text("Resolution", color=_C_HDR)
                dpg.add_separator()
                dpg.add_spacer(height=6)
                _resolutions = ["1280\u00d7720", "1440\u00d7860", "1600\u00d7900", "1920\u00d71080", "2560\u00d71440"]
                _res_default = _loaded_settings.get("resolution", "1440\u00d7860")
                if _res_default not in _resolutions:
                    _res_default = "1440\u00d7860"
                dpg.add_combo(
                    tag="res_picker",
                    items=_resolutions,
                    default_value=_res_default,
                    width=-1,
                )
                dpg.add_spacer(height=12)
                def _apply_resolution():
                    try:
                        val = dpg.get_value("res_picker")
                        parts = val.split("\u00d7")
                        w, h = int(parts[0].strip()), int(parts[1].strip())
                        dpg.set_viewport_width(w)
                        dpg.set_viewport_height(h)
                    except Exception:
                        pass
                dpg.add_button(label=" Apply Resolution ", callback=_apply_resolution)
                dpg.add_spacer(height=16)
                dpg.add_text("Map", color=_C_HDR)
                dpg.add_separator()
                dpg.add_spacer(height=6)
                dpg.add_checkbox(
                    tag="settings_tile_outlines",
                    label="Show black tile outlines on map",
                    default_value=_view_state.get("tile_outlines", True),
                    callback=lambda s, v, u: _view_state.__setitem__("tile_outlines", v),
                )
            with dpg.tab(label="Gameplay"):
                dpg.add_spacer(height=8)
                dpg.add_text("Gameplay options (placeholder)", color=_C_SUBTEXT)
            with dpg.tab(label="Controls"):
                dpg.add_spacer(height=6)
                _ctrl_labels = [
                    ("move_up",        "Move Up"),
                    ("move_down",      "Move Down"),
                    ("move_left",      "Move Left"),
                    ("move_right",     "Move Right"),
                    ("ability",        "Ability"),
                    ("inventory",      "Inventory"),
                    ("minimap",        "Minimap"),
                    ("nearby_players", "Nearby Players"),
                    ("debug_panel",    "Debug Panel"),
                    ("object_panel",   "Object Panel"),
                    ("nexus",          "Nexus / Escape"),
                ]
                for _cid, _clabel in _ctrl_labels:
                    with dpg.group(horizontal=True):
                        dpg.add_text(f"{_clabel:<14}", color=_C_SUBTEXT)
                        dpg.add_spacer(width=8)
                        dpg.add_button(
                            tag=f"kb_btn_{_cid}",
                            label=_key_display(_KEYBINDS.get(_cid, 0)),
                            width=110,
                            callback=lambda s, a, u: _start_listen_key(u),
                            user_data=_cid,
                        )
                    dpg.add_spacer(height=4)
                dpg.add_spacer(height=8)
        dpg.add_separator()
        dpg.add_spacer(height=6)
        with dpg.group(horizontal=True):
            dpg.add_spacer(width=60)
            dpg.add_button(label="Reset to Default", width=130, callback=lambda: _reset_keybinds())
            dpg.add_spacer(width=10)
            dpg.add_button(label="Save Changes", width=110, callback=lambda: _close_settings(save_first=True))
            dpg.add_spacer(width=10)
            dpg.add_button(label=" \u2715 ", callback=lambda: _close_settings(save_first=False))

    # ── Nearby Players popup (top-level, not a modal so it doesn't block) ────
    with dpg.window(tag="nearby_popup", label="\U0001f465  Nearby Players",
                    show=False, width=560, height=400,
                    no_scrollbar=False):
        with dpg.group(horizontal=True):
            dpg.add_text("Sort by:", color=_C_SUBTEXT)
            dpg.add_spacer(width=4)
            dpg.add_radio_button(
                tag="nearby_sort",
                items=["Distance", "Name", "HP%"],
                default_value="Distance",
                horizontal=True,
            )
            dpg.add_spacer(width=12)
            dpg.add_button(label=" \u2715 Close ", callback=lambda: dpg.hide_item("nearby_popup"))
        dpg.add_separator()
        dpg.add_spacer(height=2)
        # Table: columns
        with dpg.table(tag="nearby_table",
                       header_row=True, borders_innerH=True, borders_outerH=True,
                       borders_innerV=True, borders_outerV=True,
                       scrollY=True, freeze_rows=1, policy=dpg.mvTable_SizingStretchProp):
            dpg.add_table_column(label="Name",     width_stretch=True, init_width_or_weight=0.22)
            dpg.add_table_column(label="Dist",     width_stretch=True, init_width_or_weight=0.09)
            dpg.add_table_column(label="HP",       width_stretch=True, init_width_or_weight=0.16)
            dpg.add_table_column(label="MP",       width_stretch=True, init_width_or_weight=0.16)
            dpg.add_table_column(label="Lv",       width_stretch=True, init_width_or_weight=0.07)
            dpg.add_table_column(label="Fame",     width_stretch=True, init_width_or_weight=0.12)
            dpg.add_table_column(label="Equipped", width_stretch=True, init_width_or_weight=0.18)

    # ── Debug popup (player position and other debug info) ───────────────────
    _DEBUG_NEARBY_RADIUS = 25  # tiles; objects within this distance of player
    with dpg.window(tag="debug_popup", label="Debug",
                    show=False, width=320, height=180,
                    no_scrollbar=False):
        dpg.add_text("Player position", color=_C_HDR)
        dpg.add_separator()
        dpg.add_text(tag="debug_pos_text", default_value="x: --  y: --", color=_C_SUBTEXT)
        dpg.add_spacer(height=8)
        dpg.add_button(label="View Objects Tree", callback=lambda: dpg.show_item("debug_objects_popup"))
        dpg.add_spacer(height=8)
        dpg.add_button(label=" Close ", callback=lambda: dpg.hide_item("debug_popup"))

    # ── Objects Tree popup (file tree of nearby objects by type) ─────────────
    with dpg.window(tag="debug_objects_popup", label="Nearby Objects",
                    show=False, width=460, height=540,
                    no_scrollbar=False, no_close=False):
        dpg.add_text("Objects within {} tiles".format(_DEBUG_NEARBY_RADIUS), color=_C_HDR)
        dpg.add_separator()
        with dpg.group(horizontal=True):
            dpg.add_text("Filter by type:", color=_C_SUBTEXT)
            dpg.add_spacer(width=4)
            dpg.add_input_text(tag="objects_search_input", hint="e.g. 1810 or portal", width=-80)
        dpg.add_spacer(height=2)
        with dpg.child_window(tag="debug_objects_tree_container", height=-44, border=True):
            dpg.add_text(default_value="(open when in-game to see objects)", color=_C_SUBTEXT)
        dpg.add_spacer(height=4)
        with dpg.group(horizontal=True):
            def _force_refresh_tree():
                global _objects_tree_cache_hash
                _objects_tree_cache_hash = None  # Force rebuild on next frame
            dpg.add_button(label=" Refresh ", callback=_force_refresh_tree)
            dpg.add_button(label=" Close ", callback=lambda: dpg.hide_item("debug_objects_popup"))

    dpg.show_viewport()
    try:
        dpg.set_viewport_resizable(False)
    except Exception:
        pass

    # Draw empty vault/potion/gift slots once (static placeholders)
    _draw_slots(_VAULT_DL, [None] * 32)
    _draw_slots(_POT_DL,   [None] * 8)
    _draw_slots(_GIFT_DL,  [None] * 16)

    _canvas_size  = [830, 800]   # updated each frame from actual drawlist size
    _minimap_size = [252, 190]

    # ════════════════════════════ RENDER LOOP ══════════════════════════════════
    while dpg.is_dearpygui_running():
        # Global declarations for variables modified in nested scopes
        global _objects_tree_cache_hash, _objects_tree_built_once
        _read_state()
        _handle_wasd()
        _update_view()

        # F11: toggle fullscreen (one toggle per key press)
        try:
            f11_down = dpg.is_key_down(dpg.mvKey_F11)
            if f11_down and not _view_state.get("f11_held"):
                dpg.toggle_viewport_fullscreen()
                _view_state["f11_held"] = True
            if not f11_down:
                _view_state["f11_held"] = False
        except Exception:
            _view_state["f11_held"] = False

        # Hotkeys: Nearby Players, Debug Panel, Object Panel, Nexus (one trigger per key press)
        try:
            nearby_key = _KEYBINDS.get("nearby_players", dpg.mvKey_F5)
            debug_key = _KEYBINDS.get("debug_panel", dpg.mvKey_F6)
            nexus_key = _KEYBINDS.get("nexus", dpg.mvKey_R)
            nearby_down = dpg.is_key_down(nearby_key)
            debug_down = dpg.is_key_down(debug_key)
            nexus_down = dpg.is_key_down(nexus_key)
            if nearby_down and not _view_state.get("nearby_key_held"):
                dpg.show_item("nearby_popup")
                _view_state["nearby_key_held"] = True
            if not nearby_down:
                _view_state["nearby_key_held"] = False
            if debug_down and not _view_state.get("debug_key_held"):
                dpg.show_item("debug_popup")
                _view_state["debug_key_held"] = True
            if not debug_down:
                _view_state["debug_key_held"] = False
            object_down = dpg.is_key_down(_KEYBINDS.get("object_panel", dpg.mvKey_F7))
            if object_down and not _view_state.get("object_panel_key_held"):
                dpg.show_item("debug_objects_popup")
                _view_state["object_panel_key_held"] = True
            if not object_down:
                _view_state["object_panel_key_held"] = False
            # Nexus / ESCAPE hotkey: send ESCAPE packet via PendingActionsPlugin
            if nexus_down and not _view_state.get("nexus_key_held"):
                if _pending_actions is not None:
                    try:
                        _pending_actions.set_pending_escape()
                    except Exception as e:
                        print("[app.py] set_pending_escape failed:", e)
                _view_state["nexus_key_held"] = True
            if not nexus_down:
                _view_state["nexus_key_held"] = False
        except Exception:
            _view_state["nearby_key_held"] = False
            _view_state["debug_key_held"] = False

        try:
            # Size map drawlist from center panel so it fills and scales with window/fullscreen.
            # If panel size is 0 (before layout), use fallback so drawlist is never 0x0 (DPG clips to control size).
            cp_w = dpg.get_item_width("center_panel")
            cp_h = dpg.get_item_height("center_panel")
            if cp_w > 0 and cp_h > 0:
                w, h = cp_w, cp_h
            else:
                w = max(800, _canvas_size[0])
                h = max(600, _canvas_size[1])
            dpg.configure_item(_MAP_DL, width=w, height=h)
            _canvas_size[0] = w
            _canvas_size[1] = h
        except Exception:
            pass
        try:
            # Resize minimap width only so it stays centred with 12px margins each side.
            # Height stays fixed at 220px to avoid pushing content out of the left panel.
            lpw = dpg.get_item_width("left_panel")
            mini_w = max(50, lpw - 16 - 24)   # inner width (- DPG 8px padding each side) - 24px margins
            dpg.configure_item(_MINI_DL, width=mini_w)
            _minimap_size[0] = mini_w
            _minimap_size[1] = dpg.get_item_height(_MINI_DL)
        except Exception:
            pass

        # ── map ───────────────────────────────────────────────────────────────
        map_renderer.draw_map(
            _MAP_DL, _snapshot,
            _view_state["view_offset_x"], _view_state["view_offset_y"],
            _view_state["scale"], _canvas_size[0], _canvas_size[1],
            tile_info, portal_map, resources_root, ground_tex, ground_w, ground_h,
            show_tile_outlines=_view_state.get("tile_outlines", True),
        )

        # ── minimap ───────────────────────────────────────────────────────────
        map_renderer.draw_minimap(_MINI_DL, _snapshot, _minimap_size[0], _minimap_size[1])

        # ── HP / MP bars ──────────────────────────────────────────────────────
        ps = _snapshot.get("player_stats")
        if ps:
            hp_r = ps.get("hp", 0) / max(1, ps.get("maxHp", 1))
            mp_r = ps.get("mp", 0) / max(1, ps.get("maxMp", 1))
            dpg.set_value("hp_bar", hp_r)
            dpg.set_value("mp_bar", mp_r)
            # HP regen: 2 * (1 + 0.12 * VIT) per second (same formula as AutoNexusPlugin)
            vit = ps.get("vit", 0)
            hp_regen = 2.0 * (1.0 + 0.12 * vit)
            dpg.configure_item("hp_bar",
                overlay=f"{ps.get('hp',0)}/{ps.get('maxHp',0)}  +{round(hp_regen, 1)}/s")
            mp_regen = round(ps.get("wis", 0) / 10.0, 1)
            dpg.configure_item("mp_bar",
                overlay=f"{ps.get('mp',0)}/{ps.get('maxMp',0)}  +{mp_regen}/s")
            for stat in ("atk", "def", "spd", "dex", "vit", "wis"):
                v = str(ps.get(stat, "--"))
                dpg.set_value(f"rs_{stat}", v)

        # ── session stats ──────────────────────────────────────────────────────
        _update_session(ps, _snapshot.get("map_name", "") or "")

        # ── nearby players popup ───────────────────────────────────────────────
        _update_nearby_players()

        map_name = _snapshot.get("map_name", "") or ""
        dpg.set_value("top_map_name",  map_name)
        dpg.set_value("map_name_text", map_name or "Waiting for map...")

        # ── equipment slot drawlist ───────────────────────────────────────────
        eq = _snapshot.get("equipment") or [None] * 4
        _draw_slots(_EQUIP_DL, eq, labels=["Wpn", "Abl", "Arm", "Rng"], slot_size=_EQ_SLOT)

        # ── bag slot drawlist ─────────────────────────────────────────────────
        inv = _snapshot.get("inventory") or [None] * 16
        bag_items = inv[_current_bag * 8 : _current_bag * 8 + 8]
        _draw_slots(_BAG_DL, bag_items)

        # ── vault storage (from VAULTINFO) ────────────────────────────────────
        vault_items = _snapshot.get("vault")
        if vault_items is not None:
            _draw_slots(_VAULT_DL, vault_items)
        pot_items = _snapshot.get("vault_potions")
        if pot_items is not None:
            _draw_slots(_POT_DL, pot_items)
        gift_items = _snapshot.get("vault_gift")
        if gift_items is not None:
            _draw_slots(_GIFT_DL, gift_items)

        # ── debug popup: player position ───────────────────────────────────────
        try:
            if dpg.is_item_visible("debug_popup"):
                my = _snapshot.get("my_pos")
                if my:
                    x, y = float(my.get("x", 0)), float(my.get("y", 0))
                    dpg.set_value("debug_pos_text", "x: {}  y: {}".format(x, y))
                else:
                    dpg.set_value("debug_pos_text", "x: --  y: --")
        except Exception:
            pass

        # ── objects tree popup: rebuild only when data changes ──────────────────
        try:
            objects_popup_visible = dpg.is_item_visible("debug_objects_popup")
            if objects_popup_visible:
                global _objects_tree_cache_hash, _objects_tree_built_once
                my = _snapshot.get("my_pos")
                # If just opened (wasn't visible before), force rebuild
                just_opened = not _objects_tree_built_once
                if not my:
                    if just_opened or dpg.get_item_children("debug_objects_tree_container", slot=1):
                        dpg.delete_item("debug_objects_tree_container", children_only=True)
                        dpg.add_text(parent="debug_objects_tree_container", default_value="(no position yet)", color=_C_SUBTEXT)
                        _objects_tree_cache_hash = None
                        _objects_tree_built_once = True
                else:
                    x, y = float(my.get("x", 0)), float(my.get("y", 0))
                    radius = _DEBUG_NEARBY_RADIUS
                    # Group by object type: type -> list of full object data
                    by_type = {}
                    # Process portals (include full portal data)
                    for p in (_snapshot.get("portals") or []):
                        px, py = float(p.get("x", 0)), float(p.get("y", 0))
                        if math.hypot(px - x, py - y) <= radius:
                            otype = p.get("objectType", p.get("type", "?"))
                            label = (p.get("label") or "").strip() or "Portal"
                            by_type.setdefault(otype, []).append({
                                "objectId": p.get("objectId", "?"),
                                "label": label,
                                "x": px, "y": py,
                                "is_portal": True,
                                "cat": p.get("cat"),
                                "img": p.get("img"),
                                "numPlayers": p.get("numPlayers"),
                                "maxPlayers": p.get("maxPlayers"),
                            })
                    # Process other objects
                    for o in (_snapshot.get("objects") or []):
                        ox, oy = float(o.get("x", 0)), float(o.get("y", 0))
                        if math.hypot(ox - x, oy - y) <= radius:
                            otype = o.get("type", "?")
                            by_type.setdefault(otype, []).append({
                                "objectId": o.get("objectId", "?"),
                                "label": None,
                                "x": ox, "y": oy,
                                "is_portal": False,
                            })
                    # Create a hash of current data to detect changes
                    hash_parts = []
                    for otype in sorted(by_type.keys(), key=lambda t: str(t).lower()):
                        items = by_type[otype]
                        oids = sorted([str(obj.get("objectId", "?")) for obj in items])
                        hash_parts.append("{}:{}".format(otype, ",".join(oids)))
                    current_hash = hash("|".join(hash_parts)) if hash_parts else "empty"
                    # Rebuild only when first opened or user clicked Refresh (cache cleared); not on data change
                    if just_opened or not _objects_tree_built_once or _objects_tree_cache_hash is None:
                        _objects_tree_cache_hash = current_hash
                        dpg.delete_item("debug_objects_tree_container", children_only=True)
                        if by_type:
                            search_str = (dpg.get_value("objects_search_input") or "").strip().lower()
                            def _type_matches(otype, type_label):
                                if not search_str:
                                    return True
                                return search_str in str(otype).lower() or search_str in (type_label or "").lower()

                            portal_types = {k: v for k, v in by_type.items() if v and v[0].get("is_portal")}
                            other_types = {k: v for k, v in by_type.items() if not (v and v[0].get("is_portal"))}
                            if search_str:
                                portal_types = {k: v for k, v in portal_types.items() if _type_matches(k, (v[0].get("label") if v else None))}
                                other_types = {k: v for k, v in other_types.items() if _type_matches(k, (v[0].get("label") if v else None))}

                            # Portals: Portals → object type → objectId → information
                            if portal_types:
                                portals_node = dpg.add_tree_node(parent="debug_objects_tree_container", label="Portals  [{} types]".format(len(portal_types)), leaf=False, default_open=True)
                                for otype in sorted(portal_types.keys(), key=lambda t: str(t).lower()):
                                    items = portal_types[otype]
                                    type_label = items[0].get("label") if items and items[0].get("label") else None
                                    count = len(items)
                                    is_nexus_portal = (str(otype) == "1810")
                                    if type_label:
                                        header_label = "Type {} ({})  [{}]".format(otype, type_label, count)
                                    else:
                                        header_label = "Type {}  [{}]".format(otype, count)
                                    type_node = dpg.add_tree_node(parent=portals_node, label=header_label, leaf=False, default_open=False)
                                    sorted_items = sorted(items, key=lambda obj: str(obj.get("objectId", "")).lower())
                                    for obj in sorted_items:
                                        oid = obj.get("objectId", "?")
                                        label = obj.get("label")
                                        obj_x, obj_y = obj.get("x", 0), obj.get("y", 0)
                                        obj_label = "objectId: {}  ({})".format(oid, label) if label else "objectId: {}".format(oid)
                                        with dpg.tree_node(parent=type_node, label=obj_label, leaf=False, default_open=False):
                                            dpg.add_text(default_value="Position: x={:.2f}, y={:.2f}".format(obj_x, obj_y), color=_C_SUBTEXT)
                                            if is_nexus_portal and obj.get("is_portal"):
                                                dpg.add_text(default_value="--- Portal Details ---", color=_C_HDR)
                                                if obj.get("cat"):
                                                    dpg.add_text(default_value="Category: {}".format(obj.get("cat")), color=_C_SUBTEXT)
                                                if obj.get("img"):
                                                    dpg.add_text(default_value="Image: {}".format(obj.get("img")), color=_C_SUBTEXT)
                                                if obj.get("numPlayers") is not None:
                                                    dpg.add_text(default_value="Players: {}/{}".format(obj.get("numPlayers"), obj.get("maxPlayers", 85)), color=_C_SUBTEXT)
                                                if obj.get("maxPlayers"):
                                                    dpg.add_text(default_value="Max Players: {}".format(obj.get("maxPlayers")), color=_C_SUBTEXT)

                            # Other objects: object type (top) → objectId → information
                            for otype in sorted(other_types.keys(), key=lambda t: str(t).lower()):
                                items = other_types[otype]
                                type_label = items[0].get("label") if items and items[0].get("label") else None
                                count = len(items)
                                if type_label:
                                    header_label = "Type {} ({})  [{}]".format(otype, type_label, count)
                                else:
                                    header_label = "Type {}  [{}]".format(otype, count)
                                type_node = dpg.add_tree_node(parent="debug_objects_tree_container", label=header_label, leaf=False, default_open=False)
                                sorted_items = sorted(items, key=lambda obj: str(obj.get("objectId", "")).lower())
                                for obj in sorted_items:
                                    oid = obj.get("objectId", "?")
                                    label = obj.get("label")
                                    obj_x, obj_y = obj.get("x", 0), obj.get("y", 0)
                                    obj_label = "objectId: {}  ({})".format(oid, label) if label else "objectId: {}".format(oid)
                                    with dpg.tree_node(parent=type_node, label=obj_label, leaf=False, default_open=False):
                                        dpg.add_text(default_value="Position: x={:.2f}, y={:.2f}".format(obj_x, obj_y), color=_C_SUBTEXT)

                            if not portal_types and not other_types:
                                dpg.add_text(parent="debug_objects_tree_container", default_value="(no objects match filter)" if search_str else "(no objects within {} tiles)".format(radius), color=_C_SUBTEXT)
                        else:
                            dpg.add_text(parent="debug_objects_tree_container", default_value="(no objects within {} tiles)".format(radius), color=_C_SUBTEXT)
                        _objects_tree_built_once = True
            else:
                # Popup is hidden - reset cache so it rebuilds fresh when reopened
                if _objects_tree_built_once:
                    _objects_tree_cache_hash = None
                    _objects_tree_built_once = False
        except Exception:
            pass

        # ── potion slots (3 slim slots below bag) ─────────────────────────────
        _draw_potion_slots(_POTION_DL)

        # Highlight active bag button
        for i, btag in enumerate(("bag_btn_1", "bag_btn_2", "bag_btn_3")):
            try:
                if i == _current_bag:
                    dpg.configure_item(btag, small=True)
                else:
                    dpg.configure_item(btag, small=False)
            except Exception:
                pass

        # ── keybind capture (settings modal listening) ─────────────────────────
        global _KEYBIND_LISTENING, _KEYBIND_PREV_DOWN
        try:
            if _KEYBIND_LISTENING and dpg.is_item_visible("settings_modal"):
                down_now = set()
                for k in _SCANNABLE_KEYS:
                    try:
                        if dpg.is_key_down(k):
                            down_now.add(k)
                    except Exception:
                        pass
                newly_down = down_now - _KEYBIND_PREV_DOWN
                _KEYBIND_PREV_DOWN = down_now
                if newly_down:
                    key_choice = next(iter(newly_down))
                    _KEYBINDS[_KEYBIND_LISTENING] = key_choice
                    dpg.set_value(f"kb_btn_{_KEYBIND_LISTENING}", _key_display(key_choice))
                    _KEYBIND_LISTENING = None
            else:
                _KEYBIND_PREV_DOWN = set()
        except Exception:
            _KEYBIND_LISTENING = None
            _KEYBIND_PREV_DOWN = set()

        # ── cheats sync when Cheats tab is active (only when visible, not every frame) ─
        try:
            if _cheat_flags is not None and dpg.is_item_visible("cheats_tab"):
                for key in ("autonexus", "autoability", "autododge", "autoloot",
                            "projectileNoclip", "follow", "ctrl_teleport"):
                    tag = f"cheat_{key}"
                    if dpg.does_item_exist(tag):
                        try:
                            backend_val = _cheat_flags.flags.get(key, False)
                            dpg.set_value(tag, backend_val)
                        except Exception:
                            pass
        except Exception:
            pass

        # ── map drag / CTRL-warp ──────────────────────────────────────────────
        ctrl_held = (dpg.is_key_down(dpg.mvKey_LControl) or
                     dpg.is_key_down(dpg.mvKey_RControl))
        if dpg.is_item_hovered(_MAP_DL):
            if dpg.is_mouse_button_down(dpg.mvMouseButton_Left):
                mx, my2 = dpg.get_mouse_pos()
                if ctrl_held:
                    if (
                        _pending_actions is not None
                        and _cheat_flags is not None
                        and _cheat_flags.flags.get("ctrl_teleport", False)
                        and not _view_state.get("ctrl_warp_sent", False)
                    ):
                        try:
                            dl_rect = dpg.get_item_rect_min(_MAP_DL)
                            lx = mx - dl_rect[0]
                            ly = my2 - dl_rect[1]
                            cw, ch = float(_canvas_size[0]), float(_canvas_size[1])
                            wx = _view_state["view_offset_x"] + (lx - cw / 2) / _view_state["scale"]
                            wy = _view_state["view_offset_y"] + (ly - ch / 2) / _view_state["scale"]
                            _pending_actions.set_pending_warp(wx, wy)
                            _view_state["ctrl_warp_sent"] = True
                        except Exception:
                            pass
                    _view_state["dragging"] = False
                else:
                    _view_state["ctrl_warp_sent"] = False
                    if _view_state["dragging"]:
                        dx = (mx - _view_state["last_mouse_x"]) / _view_state["scale"]
                        dy = (my2 - _view_state["last_mouse_y"]) / _view_state["scale"]
                        _view_state["view_offset_x"] -= dx
                        _view_state["view_offset_y"] -= dy
                    _view_state["dragging"]     = True
                    _view_state["last_mouse_x"] = mx
                    _view_state["last_mouse_y"] = my2
            else:
                _view_state["dragging"] = False
                _view_state["ctrl_warp_sent"] = False
        else:
            _view_state["dragging"] = False
            _view_state["ctrl_warp_sent"] = False

        # ── zoom ──────────────────────────────────────────────────────────────
        if dpg.is_item_hovered(_MAP_DL) and _mouse_wheel_delta != 0:
            _view_state["scale"] = max(2, min(32, _view_state["scale"] * (1 + _mouse_wheel_delta * 0.1)))
            _mouse_wheel_delta = 0.0

        # ── minimap click → teleport ──────────────────────────────────────────
        if dpg.is_item_clicked(_MINI_DL) and _pending_actions is not None:
            try:
                mp2 = dpg.get_mouse_pos()
                dl_rect = dpg.get_item_rect(_MINI_DL)
                if dl_rect and len(dl_rect) >= 4:
                    mlx = mp2[0] - dl_rect[0]
                    mly = mp2[1] - dl_rect[1]
                    ms  = _snapshot.get("map_size") or {}
                    hit = map_renderer.minimap_hit_to_world(
                        mlx, mly, _minimap_size[0], _minimap_size[1],
                        max(1, ms.get("w", 1)), max(1, ms.get("h", 1)),
                    )
                    if hit is not None:
                        wx2, wy2 = hit
                        best_oid, best_d = None, float("inf")
                        for p in (_snapshot.get("players") or []):
                            if p.get("isYou"):
                                continue
                            d = (p.get("x", 0) + 0.5 - wx2) ** 2 + (p.get("y", 0) + 0.5 - wy2) ** 2
                            if d < best_d:
                                best_d, best_oid = d, p.get("objectId")
                        if best_oid is not None and best_d < 4:
                            _pending_actions.set_pending_teleport(best_oid)
            except Exception:
                pass

        dpg.render_dearpygui_frame()

    try:
        _save_settings()
    except Exception:
        pass
    dpg.destroy_context()
