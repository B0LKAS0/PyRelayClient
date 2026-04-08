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
from . import item_info

# ── pyrelay module handles ──────────────────────────────────────────────────
_map_viewer      = None
_cheat_flags     = None
_isp             = None
_wasd_plugin     = None
_follow_plugin   = None
_pending_actions = None
_vault_state     = None
_chat_plugin     = None

# ClassType picker (Realm character class object type IDs)
_CLASS_TYPES = [
    ("Rogue", 768),
    ("Archer", 775),
    ("Wizard", 782),
    ("Priest", 784),
    ("Warrior", 797),
    ("Knight", 798),
    ("Paladin", 799),
    ("Assassin", 800),
    ("Necromancer", 801),
    ("Huntress", 802),
    ("Mystic", 803),
    ("Trickster", 804),
    ("Sorcerer", 805),
    ("Ninja", 806),
    ("Samurai", 785),
    ("Bard", 814),
    ("Summoner", 818),
    ("Kensei", 829),
]

_BLOCKED_TYPES = set()  # objectType ints loaded from pyrelay Resources/blocked.txt

def _load_blocked_types(blocked_txt_path: str):
    out = set()
    try:
        with open(blocked_txt_path, "r", encoding="utf-8") as f:
            for raw in f:
                line = (raw or "").strip()
                if not line or line.startswith("#"):
                    continue
                # blocked.txt is tab-separated:  <type>\t<hex>\t<name>\t<tags...>
                parts = line.split("\t")
                if not parts:
                    continue
                try:
                    out.add(int(parts[0]))
                except Exception:
                    continue
    except Exception:
        return set()
    return out


def _ensure_pyrelay(pyrelay_root: str):
    global _map_viewer, _cheat_flags, _isp, _wasd_plugin, _follow_plugin, _pending_actions, _vault_state, _chat_plugin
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
    try:
        import Plugins.ChatPlugin as m
        _chat_plugin = m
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

# Chat log: last rendered line count so we only append new lines
_last_chat_line_count = 0

# ── frame state ──────────────────────────────────────────────────────────────
_mouse_wheel_delta = 0.0
_view_state = {
    "view_offset_x": 0.0,
    "view_offset_y": 0.0,
    "chat_input_active": False,  # True while user is typing in chat (ignore game inputs)
    "scale":         8.0,
    "auto_follow":   True,
    "last_mouse_x":  0.0,
    "last_mouse_y":  0.0,
    "dragging":      False,
    "f11_held":      False,
    "tile_outlines": True,
    "inv_drag_slot": None,  # int or None — slot index being dragged for inv-drop
    "tooltip_item_id":   None,  # item_id for which tooltip is (or was) shown
    "tooltip_hide_count": 0,    # frames without hover before hiding tooltip
}
_TOOLTIP_HIDE_DELAY_FRAMES = 15  # keep tooltip visible this many frames after leaving slot (reduces flicker)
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
    "fire":           dpg.mvMouseButton_Left,  # Click on map canvas to shoot toward cursor
}
_KEYBINDS = dict(_KEYBINDS_DEFAULTS)
_KEYBIND_LISTENING = None   # action_id when waiting for key
_KEYBIND_PREV_DOWN = set()
_KEY_DISPLAY = {
    dpg.mvMouseButton_Left:   "Left Click",
    dpg.mvMouseButton_Right:  "Right Click",
    dpg.mvMouseButton_Middle: "Middle Click",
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

# Scannable keys for keybind capture (letters + extras above; mouse buttons for "fire")
_SCANNABLE_KEYS = list(_KEY_DISPLAY.keys())
_MOUSE_BUTTONS = (dpg.mvMouseButton_Left, dpg.mvMouseButton_Right, dpg.mvMouseButton_Middle)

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
        "char_ids": [], "current_char_id": -1, "next_char_id": -1, "max_num_chars": -1,
        "blocked_tiles": set(),
        "wall_tiles": set(),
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
                s["object_type_groups"] = getattr(st, "object_type_groups", {})
                s["object_type_names"] = getattr(st, "object_type_names", {})
                s["my_pos"]  = dict(st.my_pos) if st.my_pos else None
                s["map_size"] = dict(st.map_size)
                s["map_name"] = st.map_name or ""
                # Tiles that contain a blocking object (OccupySquare) from blocked.txt
                if _BLOCKED_TYPES and s["objects"]:
                    bt = set()
                    wt = set()
                    for o in s["objects"]:
                        try:
                            if int(o.get("type", -1)) not in _BLOCKED_TYPES:
                                continue
                            bx = int(float(o.get("x", 0)))
                            by = int(float(o.get("y", 0)))
                            bt.add(f"{bx},{by}")
                            # If this blocking object also has HP, treat it as a destructible wall.
                            hp = int(o.get("hp", 0) or 0)
                            mhp = int(o.get("maxHp", 0) or 0)
                            if hp > 0 or mhp > 0:
                                wt.add(f"{bx},{by}")
                        except Exception:
                            continue
                    s["blocked_tiles"] = bt
                    s["wall_tiles"] = wt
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
            # Character list / slots (from InformationStreamPlugin globals)
            s["char_ids"] = list(getattr(_isp, "current_char_ids", []) or [])
            s["current_char_id"] = int(getattr(_isp, "current_char_id", -1))
            s["next_char_id"] = int(getattr(_isp, "next_char_id", -1))
            s["max_num_chars"] = int(getattr(_isp, "max_num_chars", -1))
            s["char_info_by_id"] = dict(getattr(_isp, "current_char_info_by_id", {}) or {})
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
    if _chat_plugin is not None:
        try:
            s["chat_lines"] = list(getattr(_chat_plugin, "chat_lines", []))
        except Exception:
            s["chat_lines"] = []
    else:
        s["chat_lines"] = []
    _snapshot = s


def _handle_wasd():
    if _wasd_plugin is None:
        return
    if _view_state.get("chat_input_active"):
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
            tex = sprites.get_renders_texture()
            uv = sprites.get_item_sprite_uv(item_id)
            if tex and uv:
                inset = 2
                pmin = (x0 + inset, y0 + inset)
                pmax = (x1 - inset, y1 - inset)
                dpg.draw_image(tex, pmin, pmax, uv_min=uv[0], uv_max=uv[1], parent=dl_tag)
            else:
                label = str(item_id)
                tx = x0 + max(0, (s - len(label) * 7) // 2)
                ty = y0 + (s - 13) // 2
                dpg.draw_text((tx, ty), label, color=_C_ITEM_TEXT, size=13, parent=dl_tag)
        if labels and idx < len(labels):
            lbl = labels[idx]
            lx = x0 + max(0, (s - len(lbl) * 6) // 2)
            ly = y1 - 14
            dpg.draw_text((lx, ly), lbl, color=(120, 120, 140, 200), size=10, parent=dl_tag)


def _get_slot_under_cursor(dl_tag, items: list, cols: int, slot_size: int, base_slot_index: int):
    """Return (global_slot_index, has_item) if cursor is over a slot, else (None, False)."""
    if not dpg.does_item_exist(dl_tag) or not items:
        return (None, False)
    try:
        rmin = dpg.get_item_rect_min(dl_tag)
        mx, my = dpg.get_mouse_pos()
        lx = mx - rmin[0]
        ly = my - rmin[1]
    except Exception:
        return (None, False)
    cell_w = slot_size + _SPAD
    c = int(lx // cell_w)
    r = int(ly // cell_w)
    if c < 0 or c >= cols or r < 0:
        return (None, False)
    idx = r * cols + c
    if idx >= len(items):
        return (None, False)
    slot = base_slot_index + idx
    has = items[idx] is not None
    return (slot, has)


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
            tex = sprites.get_renders_texture()
            uv = sprites.get_item_sprite_uv(item_id)
            if tex and uv:
                inset = 2
                pmin = (x0 + inset, 0 + inset)
                pmax = (x1 - inset, slot_h - inset)
                dpg.draw_image(tex, pmin, pmax, uv_min=uv[0], uv_max=uv[1], parent=dl_tag)
            else:
                label = str(item_id)
                tx = x0 + max(0, (slot_w - len(label) * 7) // 2)
                ty = (slot_h - 13) // 2
                dpg.draw_text((tx, ty), label, color=_C_ITEM_TEXT, size=13, parent=dl_tag)


def _wrap_text(s, width=55):
    """Wrap message text at word boundaries so long lines go to the next line."""
    if not s or width <= 0:
        return s or ""
    words = s.split()
    lines = []
    current = ""
    for w in words:
        cand = (current + " " + w).strip() if current else w
        if len(cand) <= width:
            current = cand
        else:
            if current:
                lines.append(current)
            current = w if len(w) <= width else w[:width]
    if current:
        lines.append(current)
    return "\n".join(lines)


def _send_chat():
    """Send chat input as PLAYERTEXT and clear the field. Handle /ignore (Name) locally."""
    global _pending_actions
    try:
        if not dpg.does_item_exist("chat_input"):
            return
        text = (dpg.get_value("chat_input") or "").strip()
        if not text:
            return
        # /ignore (Playername) — add to ignore list, don't send to server
        if text.lower().startswith("/ignore "):
            name = text[8:].strip()
            if name and _chat_plugin is not None:
                _chat_plugin.add_ignored(name)
            _view_state["chat_input_active"] = False
            dpg.set_value("chat_input", "")
            return
        if _pending_actions is not None:
            _pending_actions.set_pending_chat(text)
        _view_state["chat_input_active"] = False
        dpg.set_value("chat_input", "")
    except Exception as e:
        print("[app.py] send chat failed:", e)


def _send_chat_if_enter(sender, app_data):
    """On chat_input callback: if value contains Enter, send and clear. Track chat active for input ignoring."""
    _view_state["chat_input_active"] = True
    if not app_data or ("\n" not in app_data and "\r" not in app_data):
        return
    try:
        text = (app_data or "").replace("\n", "").replace("\r", "").strip()
        if not text:
            _view_state["chat_input_active"] = False
            if dpg.does_item_exist("chat_input"):
                dpg.set_value("chat_input", "")
            return
        if text.lower().startswith("/ignore "):
            name = text[8:].strip()
            if name and _chat_plugin is not None:
                _chat_plugin.add_ignored(name)
            _view_state["chat_input_active"] = False
            if dpg.does_item_exist("chat_input"):
                dpg.set_value("chat_input", "")
            return
        if _pending_actions is not None:
            _pending_actions.set_pending_chat(text)
        _view_state["chat_input_active"] = False
        if dpg.does_item_exist("chat_input"):
            dpg.set_value("chat_input", "")
    except Exception:
        pass


def _on_chat_name_teleport(sender, app_data, user_data):
    """Teleport to player by name (from chat). Resolve name -> objectId from current players."""
    name = user_data
    if not name or _pending_actions is None:
        return
    try:
        for p in (_snapshot.get("players") or []):
            if (p.get("name") or "") == name:
                oid = p.get("objectId")
                if oid is not None:
                    _pending_actions.set_pending_teleport(oid)
                break
    except Exception as e:
        print("[app.py] chat name teleport failed:", e)


def _on_chat_name_trade(sender, app_data, user_data):
    """Request trade with player by name (from chat)."""
    name = user_data
    if name and _pending_actions is not None:
        try:
            _pending_actions.set_pending_request_trade(name)
        except Exception as e:
            print("[app.py] chat name trade failed:", e)


def _on_chat_name_ignore(sender, app_data, user_data):
    """Add player name to ignore list so their chat is hidden."""
    name = user_data
    if name and _chat_plugin is not None:
        try:
            _chat_plugin.add_ignored(name)
        except Exception as e:
            print("[app.py] chat name ignore failed:", e)


def _clear_chat():
    """Clear the chat log (backend + GUI)."""
    global _last_chat_line_count
    try:
        if _chat_plugin is not None:
            _chat_plugin.clear_chat()
        _last_chat_line_count = 0
        if dpg.does_item_exist("chat_log"):
            dpg.delete_item("chat_log", children_only=True)
    except Exception as e:
        print("[app.py] clear chat failed:", e)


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
            "name":     p.get("name") or "?",
            "objectId": p.get("objectId"),
            "dist":     dist,
            "hp":       f"{hp}/{maxhp}",
            "mp":       f"{mp}/{maxmp}",
            "hp_pct":   hp_pct,
            "level":    p.get("level", 0),
            "fame":     p.get("fame", 0),
            "eq_str":   eq_str,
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

    def _on_nearby_teleport(sender, app_data, user_data):
        oid = user_data
        if oid is not None and _pending_actions is not None:
            try:
                _pending_actions.set_pending_teleport(oid)
            except Exception as e:
                print("[app.py] set_pending_teleport failed:", e)

    def _on_nearby_trade(sender, app_data, user_data):
        name = user_data
        if name and _pending_actions is not None:
            try:
                _pending_actions.set_pending_request_trade(name)
            except Exception as e:
                print("[app.py] set_pending_request_trade failed:", e)

    for r in rows:
        with dpg.table_row(parent="nearby_table"):
            name_item = dpg.add_text(r["name"], color=_C_HDR)
            with dpg.popup(name_item, mousebutton=dpg.mvMouseButton_Right):
                dpg.add_button(label="Teleport to player", callback=_on_nearby_teleport, user_data=r.get("objectId"))
                dpg.add_button(label="Request trade", callback=_on_nearby_trade, user_data=r.get("name", ""))
                def _on_nearby_debug(sender, app_data, user_data):
                    _view_state["player_debug_oid"] = user_data
                    dpg.show_item("player_debug_popup")
                dpg.add_button(label="Debug", callback=_on_nearby_debug, user_data=r.get("objectId"))
            dpg.add_text(f"{r['dist']:.1f}")
            col = (80, 200, 80, 255) if r["hp_pct"] > 0.5 else (200, 80, 80, 255)
            dpg.add_text(r["hp"], color=col)
            dpg.add_text(r["mp"], color=(80, 120, 220, 255))
            dpg.add_text(str(r["level"]) if r["level"] else "--")
            dpg.add_text(str(r["fame"])  if r["fame"]  else "--")
            dpg.add_text(r["eq_str"], color=_C_SUBTEXT)


def _update_player_debug_panel():
    """Refresh the player debug popup content when visible (each frame)."""
    try:
        if not dpg.is_item_visible("player_debug_popup"):
            return
        oid = _view_state.get("player_debug_oid")
        if oid is None:
            return
    except Exception:
        return
    players = _snapshot.get("players") or []
    p = next((x for x in players if x.get("objectId") == oid), None)
    try:
        dpg.delete_item("player_debug_content", children_only=True, slot=1)
    except Exception:
        return
    if p is None:
        dpg.add_text(parent="player_debug_content", default_value="Player no longer in range.", color=_C_SUBTEXT)
        return
    name = (p.get("name") or "").strip() or "Unknown"
    px, py = float(p.get("x", 0)), float(p.get("y", 0))
    my_pos = _snapshot.get("my_pos")
    dist = ""
    if my_pos:
        mx, my = float(my_pos.get("x", 0)), float(my_pos.get("y", 0))
        dist = "{:.1f}".format(math.hypot(px - mx, py - my))
    hp, maxhp = p.get("hp", 0), p.get("maxHp", 0)
    mp, maxmp = p.get("mp", 0), p.get("maxMp", 0)
    eq = p.get("eq") or [-1, -1, -1, -1]
    eq_str = " / ".join(str(e) if e != -1 else "--" for e in eq[:4])
    def _stat(v):
        return str(v) if v is not None and v != "" else "--"
    dpg.add_text(parent="player_debug_content", default_value=name, color=_C_HDR)
    dpg.add_separator(parent="player_debug_content")
    dpg.add_text(parent="player_debug_content", default_value="Position: x={:.2f}, y={:.2f}".format(px, py), color=_C_SUBTEXT)
    dpg.add_text(parent="player_debug_content", default_value="Distance: {} tiles".format(dist), color=_C_SUBTEXT)
    dpg.add_text(parent="player_debug_content", default_value="objectId: {}".format(p.get("objectId", "?")), color=_C_SUBTEXT)
    dpg.add_separator(parent="player_debug_content")
    dpg.add_text(parent="player_debug_content", default_value="HP: {}/{}".format(hp, maxhp), color=_C_SUBTEXT)
    dpg.add_text(parent="player_debug_content", default_value="MP: {}/{}".format(mp, maxmp), color=_C_SUBTEXT)
    dpg.add_text(parent="player_debug_content", default_value="Level: {}".format(_stat(p.get("level"))), color=_C_SUBTEXT)
    dpg.add_text(parent="player_debug_content", default_value="Fame: {}".format(_stat(p.get("fame"))), color=_C_SUBTEXT)
    dpg.add_text(parent="player_debug_content", default_value="Equipped:", color=_C_SUBTEXT)
    _EQ_ICON_SZ = 28
    _EQ_ICON_PAD = 2
    eq_dl_w = 4 * _EQ_ICON_SZ + 3 * _EQ_ICON_PAD
    eq_dl_h = _EQ_ICON_SZ
    eq_dl = dpg.add_drawlist(parent="player_debug_content", width=eq_dl_w, height=eq_dl_h)
    tex = sprites.get_renders_texture()
    for i in range(4):
        x0 = i * (_EQ_ICON_SZ + _EQ_ICON_PAD)
        x1 = x0 + _EQ_ICON_SZ
        item_id = eq[i] if i < len(eq) else -1
        has = item_id != -1 and item_id is not None
        dpg.draw_rectangle(
            (x0, 0), (x1, eq_dl_h),
            fill=_C_SLOT_FULL if has else _C_SLOT_EMPTY,
            color=_C_BORDER_FULL if has else _C_BORDER_NONE,
            thickness=1, rounding=3, parent=eq_dl,
        )
        if has:
            uv = sprites.get_item_sprite_uv(item_id)
            if tex and uv:
                inset = 2
                dpg.draw_image(tex, (x0 + inset, inset), (x1 - inset, eq_dl_h - inset),
                               uv_min=uv[0], uv_max=uv[1], parent=eq_dl)
    dpg.add_text(parent="player_debug_content", default_value="  ({})".format(eq_str), color=_C_SUBTEXT)
    dpg.add_separator(parent="player_debug_content")
    dpg.add_text(parent="player_debug_content", default_value="Atk: {}  Def: {}  Spd: {}".format(_stat(p.get("atk")), _stat(p.get("def")), _stat(p.get("spd"))), color=_C_SUBTEXT)
    dpg.add_text(parent="player_debug_content", default_value="Dex: {}  Vit: {}  Wis: {}".format(_stat(p.get("dex")), _stat(p.get("vit")), _stat(p.get("wis"))), color=_C_SUBTEXT)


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
    # Load list of blocking object types (OccupySquare) for map overlay
    global _BLOCKED_TYPES
    try:
        blocked_path = os.path.join(pyrelay_root, "Resources", "blocked.txt")
        _BLOCKED_TYPES = _load_blocked_types(blocked_path)
    except Exception:
        _BLOCKED_TYPES = set()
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
    item_info.init(resources_root)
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
            if _cheat_flags is None or name not in _cheat_flags.flags:
                return
            # Use the checkbox's current value as source of truth (DPG sometimes passes old value)
            tag = f"cheat_{name}"
            try:
                current = dpg.get_value(tag)
                if current is not None:
                    value = bool(current)
            except Exception:
                pass
            _cheat_flags.set_flag(name, value)
            try:
                dpg.set_value(tag, value)
            except Exception:
                pass

        def _on_warp_safe_radius(value):
            if _cheat_flags is None:
                return
            _cheat_flags.set_value("warp_safe_radius", value)
            try:
                if dpg.does_item_exist("cheat_warp_safe_radius"):
                    dpg.set_value("cheat_warp_safe_radius", value)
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

        def _on_characters():
            try:
                dpg.show_item("chars_modal")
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
                dpg.add_button(label=" Characters ", callback=lambda: _on_characters())
                dpg.add_spacer(width=8)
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
                        dpg.add_child_window(tag="chat_log", height=-270, border=True, no_scrollbar=False)
                        with dpg.group(horizontal=True):
                            dpg.add_input_text(tag="chat_input", hint="Message... (Enter to send)", width=-110,
                                               callback=lambda s, a, u: _send_chat_if_enter(s, a))
                            dpg.add_button(label="Send", width=-1, callback=_send_chat)
                            dpg.add_button(label="Clear", width=-1, callback=_clear_chat)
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
                            ("Noclip",              "noclip"),
                        ):
                            dpg.add_checkbox(
                                label=lbl, tag=f"cheat_{key}",
                                callback=lambda s, v, u, k=key: _on_cheat(k, v),
                            )
                        dpg.add_spacer(height=2)
                        dpg.add_slider_float(
                            label="Safe TP radius (tiles)", tag="cheat_warp_safe_radius",
                            min_value=0.5, max_value=5.0, default_value=1.8, format="%.1f",
                            callback=lambda s, v, u: _on_warp_safe_radius(v),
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
        global _KEYBIND_LISTENING, _KEYBIND_PREV_DOWN
        _KEYBIND_LISTENING = action_id
        # Seed current key/mouse state so the click that opened this isn't captured
        down_now = set()
        for k in _SCANNABLE_KEYS:
            try:
                if k in _MOUSE_BUTTONS:
                    if dpg.is_mouse_button_down(k):
                        down_now.add(k)
                elif dpg.is_key_down(k):
                    down_now.add(k)
            except Exception:
                pass
        _KEYBIND_PREV_DOWN = down_now
        try:
            dpg.configure_item(f"kb_btn_{action_id}", label="Press key...")
        except Exception:
            pass

    def _reset_keybinds():
        global _KEYBINDS
        _KEYBINDS.clear()
        _KEYBINDS.update(_KEYBINDS_DEFAULTS)
        for aid in _KEYBINDS:
            try:
                dpg.configure_item(f"kb_btn_{aid}", label=_key_display(_KEYBINDS[aid]))
            except Exception:
                pass

    def _close_settings(save_first=False):
        global _KEYBIND_LISTENING
        try:
            if save_first:
                _save_settings()
            if _KEYBIND_LISTENING is not None:
                try:
                    dpg.configure_item(
                        f"kb_btn_{_KEYBIND_LISTENING}",
                        label=_key_display(_KEYBINDS.get(_KEYBIND_LISTENING, 0)),
                    )
                except Exception:
                    pass
                _KEYBIND_LISTENING = None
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
                    ("fire",           "Fire (click on map)"),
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

    # ── Characters modal — create new character by classType ──────────────────
    def _chars_class_label_to_id(label: str) -> int:
        s = (label or "").strip()
        for name, cid in _CLASS_TYPES:
            if s == f"{name} ({cid})" or s == name:
                return int(cid)
        try:
            if "(" in s and s.endswith(")"):
                return int(s.rsplit("(", 1)[1].rstrip(") ").strip())
        except Exception:
            pass
        return 0

    def _chars_do_create():
        if _pending_actions is None:
            return
        try:
            label = dpg.get_value("chars_class_combo") or ""
            class_type = _chars_class_label_to_id(label)
            is_seasonal = bool(dpg.get_value("chars_seasonal_chk")) if dpg.does_item_exist("chars_seasonal_chk") else False
            is_challenger = bool(dpg.get_value("chars_challenger_chk")) if dpg.does_item_exist("chars_challenger_chk") else False
            is_bonus = bool(dpg.get_value("chars_bonus_chk")) if dpg.does_item_exist("chars_bonus_chk") else False
            _pending_actions.set_pending_create_character(
                class_type,
                skin_type=0,
                is_challenger=is_challenger,
                is_seasonal=is_seasonal,
                is_bonus=is_bonus,
            )
            dpg.hide_item("chars_modal")
        except Exception as e:
            print("[app.py] create character failed:", e)

    _class_items = [f"{n} ({cid})" for (n, cid) in _CLASS_TYPES]
    _default_class = "Wizard (782)" if "Wizard (782)" in _class_items else (_class_items[0] if _class_items else "")
    with dpg.window(tag="chars_modal", modal=True, show=False, width=420, height=340, label="Characters"):
        dpg.add_text("Current characters", color=_C_HDR)
        dpg.add_separator()
        dpg.add_text(tag="chars_info_text", default_value="Chars: --/--  Current: --", color=_C_SUBTEXT)
        # Selection list + info
        _view_state.setdefault("chars_selected_id", None)
        def _on_char_select(sender, app_data, user_data):
            try:
                # app_data is selected string from listbox
                s = str(app_data or "")
                # Expect "12345 - ..." at start
                cid = int(s.split("-", 1)[0].strip())
                _view_state["chars_selected_id"] = cid
            except Exception:
                _view_state["chars_selected_id"] = None
        with dpg.child_window(height=150, border=True):
            dpg.add_listbox(
                tag="chars_listbox",
                items=[],
                num_items=6,
                width=-1,
                callback=_on_char_select,
            )
        dpg.add_spacer(height=6)
        with dpg.child_window(height=60, border=True):
            dpg.add_text(tag="chars_detail_text", default_value="(select a character)", color=_C_SUBTEXT)
        dpg.add_spacer(height=8)
        with dpg.group(horizontal=True):
            def _chars_do_load_selected():
                if _pending_actions is None:
                    return
                try:
                    cid = _view_state.get("chars_selected_id", None)
                    if cid is None:
                        return
                    _pending_actions.set_pending_load_character(int(cid))
                    dpg.hide_item("chars_modal")
                except Exception as e:
                    print("[app.py] load character failed:", e)
            dpg.add_button(label=" Load Selected (reconnect) ", width=210, callback=lambda: _chars_do_load_selected())
            dpg.add_spacer(width=8)
            dpg.add_button(label=" Close ", width=90, callback=lambda: dpg.hide_item("chars_modal"))
        dpg.add_spacer(height=6)

        dpg.add_text("Create new character", color=_C_HDR)
        dpg.add_separator()
        dpg.add_combo(tag="chars_class_combo", items=_class_items, default_value=_default_class, width=-1)
        with dpg.group(horizontal=True):
            dpg.add_checkbox(tag="chars_seasonal_chk", label="Seasonal", default_value=False)
            dpg.add_spacer(width=10)
            dpg.add_checkbox(tag="chars_challenger_chk", label="Challenger", default_value=False)
            dpg.add_spacer(width=10)
            dpg.add_checkbox(tag="chars_bonus_chk", label="Bonus", default_value=False)
        dpg.add_spacer(height=10)
        with dpg.group(horizontal=True):
            dpg.add_button(label=" Create (reconnect) ", width=170, callback=lambda: _chars_do_create())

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
            dpg.add_table_column(label="Name",     width_stretch=True, init_width_or_weight=0.20)
            dpg.add_table_column(label="Dist",     width_stretch=True, init_width_or_weight=0.07)
            dpg.add_table_column(label="HP",       width_stretch=True, init_width_or_weight=0.12)
            dpg.add_table_column(label="MP",       width_stretch=True, init_width_or_weight=0.12)
            dpg.add_table_column(label="Lv",       width_stretch=True, init_width_or_weight=0.05)
            dpg.add_table_column(label="Fame",     width_stretch=True, init_width_or_weight=0.10)
            dpg.add_table_column(label="Equipped", width_stretch=True, init_width_or_weight=0.34)

    # ── Player Debug popup (right-click Debug in Nearby Players) ─────────────
    with dpg.window(tag="player_debug_popup", label="Player Debug",
                    show=False, width=320, height=400,
                    no_scrollbar=False):
        with dpg.child_window(tag="player_debug_content", height=-36, border=True):
            dpg.add_text(default_value="(select a player via right-click Debug in Nearby Players)", color=_C_SUBTEXT)
        dpg.add_spacer(height=4)
        def _close_player_debug():
            _view_state.pop("player_debug_oid", None)
            dpg.hide_item("player_debug_popup")
        dpg.add_button(label=" Close ", callback=_close_player_debug)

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

    # ── item tooltip (floating window, shown on hover over equip/bag slot) ─────
    with dpg.window(tag="item_tooltip_win", no_title_bar=True, no_move=True, no_resize=True,
                    no_scrollbar=True, show=False):
        dpg.add_text(tag="item_tooltip_text", default_value="")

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
        # Skip when user is typing in chat so keys don't trigger game actions
        try:
            if _view_state.get("chat_input_active"):
                pass  # skip hotkey handling below
            else:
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

        # ── characters modal live text ─────────────────────────────────────────
        try:
            if dpg.does_item_exist("chars_info_text"):
                ids = _snapshot.get("char_ids") or []
                cur = _snapshot.get("current_char_id", -1)
                mx = _snapshot.get("max_num_chars", -1)
                info_by_id = _snapshot.get("char_info_by_id") or {}
                info = f"Chars: {len(ids)}/{mx if mx >= 0 else '--'}  Current: {cur if cur >= 0 else '--'}"
                dpg.set_value("chars_info_text", info)
                # Build listbox entries (keep stable order)
                if dpg.does_item_exist("chars_listbox"):
                    items = []
                    for cid in ids:
                        cinfo = info_by_id.get(int(cid), {}) if isinstance(info_by_id, dict) else {}
                        ct = int(cinfo.get("classType", 0) or 0) if isinstance(cinfo, dict) else 0
                        lvl = int(cinfo.get("level", 0) or 0) if isinstance(cinfo, dict) else 0
                        fame = int(cinfo.get("fame", 0) or 0) if isinstance(cinfo, dict) else 0
                        mark = " *" if int(cid) == int(cur) else ""
                        if ct or lvl or fame:
                            items.append(f"{int(cid)} - classType {ct}  Lv{lvl}  Fame {fame}{mark}")
                        else:
                            items.append(f"{int(cid)}{mark}")
                    dpg.configure_item("chars_listbox", items=items)
                    # If nothing selected yet, default to current char.
                    if _view_state.get("chars_selected_id", None) is None and cur >= 0:
                        _view_state["chars_selected_id"] = int(cur)
                # Details pane
                if dpg.does_item_exist("chars_detail_text"):
                    sel = _view_state.get("chars_selected_id", None)
                    if sel is None:
                        dpg.set_value("chars_detail_text", "(select a character)")
                    else:
                        cinfo = info_by_id.get(int(sel), {}) if isinstance(info_by_id, dict) else {}
                        if not isinstance(cinfo, dict) or not cinfo:
                            dpg.set_value("chars_detail_text", f"CharId {int(sel)}\n(no extra info yet)")
                        else:
                            ct = int(cinfo.get("classType", 0) or 0)
                            lvl = int(cinfo.get("level", 0) or 0)
                            fame = int(cinfo.get("fame", 0) or 0)
                            exp = int(cinfo.get("exp", 0) or 0)
                            eq = cinfo.get("equipment", [])
                            eq_str = ""
                            try:
                                if isinstance(eq, (list, tuple)) and eq:
                                    eq_str = "\nEquip: " + ", ".join(str(int(x)) for x in eq[:8])
                            except Exception:
                                eq_str = ""
                            dpg.set_value(
                                "chars_detail_text",
                                f"CharId {int(sel)}\nclassType: {ct}  level: {lvl}  fame: {fame}  exp: {exp}{eq_str}",
                            )
        except Exception:
            pass

        # ── chat log: append new lines from snapshot ─────────────────────────────
        global _last_chat_line_count
        chat_lines_snapshot = _snapshot.get("chat_lines") or []
        try:
            if dpg.does_item_exist("chat_log"):
                if len(chat_lines_snapshot) < _last_chat_line_count:
                    dpg.delete_item("chat_log", children_only=True)
                    _last_chat_line_count = 0
                added = 0
                for i in range(_last_chat_line_count, len(chat_lines_snapshot)):
                    line = chat_lines_snapshot[i]
                    name = line.get("name", "?")
                    text = line.get("text", "")
                    with dpg.group(horizontal=True, parent="chat_log"):
                        name_item = dpg.add_text(default_value=name + ":")
                        with dpg.popup(name_item, mousebutton=dpg.mvMouseButton_Right):
                            dpg.add_button(label="Teleport to player", callback=_on_chat_name_teleport, user_data=name)
                            dpg.add_button(label="Request trade", callback=_on_chat_name_trade, user_data=name)
                            dpg.add_button(label="Ignore", callback=_on_chat_name_ignore, user_data=name)
                        dpg.add_text(default_value=" " + _wrap_text(text))
                    added += 1
                _last_chat_line_count = len(chat_lines_snapshot)
                if added > 0:
                    try:
                        dpg.set_y_scroll("chat_log", 1.0)
                    except Exception:
                        pass
        except Exception:
            pass

        # ── nearby players popup ───────────────────────────────────────────────
        _update_nearby_players()
        _update_player_debug_panel()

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

        # ── item tooltip on hover (equip / bag slots) ──────────────────────────
        # Only count "leave" when cursor leaves the drawlists; then hide after N frames
        _in_inv_area = dpg.is_item_hovered(_EQUIP_DL) or dpg.is_item_hovered(_BAG_DL)
        _hovered_item_id = None
        if dpg.is_item_hovered(_EQUIP_DL):
            slot, has = _get_slot_under_cursor(_EQUIP_DL, eq, 4, _EQ_SLOT, 0)
            if has and slot is not None and 0 <= slot < len(eq):
                _hovered_item_id = eq[slot]
        elif dpg.is_item_hovered(_BAG_DL):
            slot, has = _get_slot_under_cursor(_BAG_DL, bag_items, 4, _SLOT, 4 + _current_bag * 8)
            if has and slot is not None:
                idx = slot - (4 + _current_bag * 8)
                if 0 <= idx < len(bag_items):
                    _hovered_item_id = bag_items[idx]
        if _hovered_item_id is not None:
            _view_state["tooltip_hide_count"] = 0
            lines = item_info.get_item_tooltip_lines(_hovered_item_id)
            if _view_state.get("tooltip_item_id") != _hovered_item_id:
                _view_state["tooltip_item_id"] = _hovered_item_id
                dpg.set_value("item_tooltip_text", "\n".join(lines))
            else:
                _view_state["tooltip_item_id"] = _hovered_item_id
            try:
                mx, my = dpg.get_mouse_pos()
                ox, oy = 15, 10
                tx, ty = mx + ox, my + oy
                vp_w = dpg.get_viewport_width()
                vp_h = dpg.get_viewport_height()
                tw, th = 220, max(20, len(lines) * 18)
                if tx + tw > vp_w:
                    tx = vp_w - tw
                if ty + th > vp_h:
                    ty = vp_h - th
                if tx < 0:
                    tx = 0
                if ty < 0:
                    ty = 0
                dpg.set_item_pos("item_tooltip_win", (tx, ty))
                dpg.show_item("item_tooltip_win")
            except Exception:
                dpg.hide_item("item_tooltip_win")
        elif _view_state.get("tooltip_item_id") is not None and _in_inv_area:
            # Still over equip/bag but slot check failed this frame: keep showing, don't start hide timer
            try:
                dpg.show_item("item_tooltip_win")
            except Exception:
                pass
        elif not _in_inv_area:
            # Left the drawlists: count frames and hide after delay
            hide_count = _view_state.get("tooltip_hide_count", 0) + 1
            _view_state["tooltip_hide_count"] = hide_count
            if hide_count >= _TOOLTIP_HIDE_DELAY_FRAMES:
                _view_state["tooltip_item_id"] = None
                dpg.hide_item("item_tooltip_win")
            elif _view_state.get("tooltip_item_id") is not None:
                try:
                    dpg.show_item("item_tooltip_win")
                except Exception:
                    pass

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
                    # Portals: type -> list of portal data
                    portal_types = {}
                    for p in (_snapshot.get("portals") or []):
                        px, py = float(p.get("x", 0)), float(p.get("y", 0))
                        if math.hypot(px - x, py - y) <= radius:
                            otype = p.get("objectType", p.get("type", "?"))
                            label = (p.get("label") or "").strip() or "Portal"
                            portal_types.setdefault(otype, []).append({
                                "objectId": p.get("objectId", "?"),
                                "label": label,
                                "x": px, "y": py,
                                "is_portal": True,
                                "cat": p.get("cat"),
                                "img": p.get("img"),
                                "numPlayers": p.get("numPlayers"),
                                "maxPlayers": p.get("maxPlayers"),
                            })
                    # Objects: bucket by category (Pet, Projectile, Container, Enemy, Other)
                    type_groups = _snapshot.get("object_type_groups") or {}
                    by_category = {"Pets": [], "Projectiles": [], "Containers": [], "Enemies": [], "Other": []}
                    for o in (_snapshot.get("objects") or []):
                        ox, oy = float(o.get("x", 0)), float(o.get("y", 0))
                        if math.hypot(ox - x, oy - y) > radius:
                            continue
                        raw_type = o.get("type", 0)
                        try:
                            otype = int(raw_type) if isinstance(raw_type, int) else int(str(raw_type), 16)
                        except (ValueError, TypeError):
                            otype = 0
                        obj_data = {
                            "objectId": o.get("objectId", "?"),
                            "label": None,
                            "x": ox, "y": oy,
                            "type": otype,
                        }
                        assigned = False
                        for group in ("Pet", "Player", "Projectile", "Container", "Enemy"):
                            if otype in (type_groups.get(group) or []):
                                key = group + "s" if group != "Pet" else "Pets"
                                if key == "Players":
                                    continue
                                by_category[key].append(obj_data)
                                assigned = True
                                break
                        if not assigned:
                            by_category["Other"].append(obj_data)
                    # Hash for cache
                    hash_parts = []
                    for otype in sorted(portal_types.keys(), key=lambda t: str(t).lower()):
                        items = portal_types[otype]
                        hash_parts.append("p:{}:{}".format(otype, ",".join(sorted([str(obj.get("objectId", "?")) for obj in items]))))
                    for cat in ("Pets", "Projectiles", "Containers", "Enemies", "Other"):
                        for obj in by_category[cat]:
                            hash_parts.append("{}:{}:{}".format(cat, obj.get("type"), obj.get("objectId", "?")))
                    current_hash = hash("|".join(hash_parts)) if hash_parts else "empty"
                    if just_opened or not _objects_tree_built_once or _objects_tree_cache_hash is None:
                        _objects_tree_cache_hash = current_hash
                        dpg.delete_item("debug_objects_tree_container", children_only=True)
                        has_any = portal_types or any(by_category[k] for k in by_category)
                        if has_any:
                            search_str = (dpg.get_value("objects_search_input") or "").strip().lower()
                            added_any_node = False

                            def _type_matches(otype, type_label):
                                if not search_str:
                                    return True
                                return search_str in str(otype).lower() or search_str in (type_label or "").lower()

                            # Portals: single group, no sub-types
                            if portal_types:
                                if search_str:
                                    portal_types = {k: v for k, v in portal_types.items() if _type_matches(k, (v[0].get("label") if v else None))}
                                if portal_types:
                                    added_any_node = True
                                    portals_node = dpg.add_tree_node(parent="debug_objects_tree_container", label="Portals  [{} types]".format(len(portal_types)), leaf=False, default_open=True)
                                    for otype in sorted(portal_types.keys(), key=lambda t: str(t).lower()):
                                        items = portal_types[otype]
                                        type_label = items[0].get("label") if items and items[0].get("label") else None
                                        count = len(items)
                                        is_nexus_portal = (str(otype) == "1810")
                                        header_label = "Type {} ({})  [{}]".format(otype, type_label, count) if type_label else "Type {}  [{}]".format(otype, count)
                                        type_node = dpg.add_tree_node(parent=portals_node, label=header_label, leaf=False, default_open=False)
                                        for obj in sorted(items, key=lambda o: str(o.get("objectId", "")).lower()):
                                            oid, label, obj_x, obj_y = obj.get("objectId", "?"), obj.get("label"), obj.get("x", 0), obj.get("y", 0)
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

                            # Pets, Projectiles, Containers, Enemies, Other: each its own dropdown
                            object_type_names = _snapshot.get("object_type_names") or {}
                            group_order = ("Pets", "Projectiles", "Containers", "Enemies", "Other")
                            for group_name in group_order:
                                items = by_category[group_name]
                                if search_str:
                                    items = [o for o in items if _type_matches(o.get("type"), object_type_names.get(o.get("type")) or o.get("label"))]
                                if not items:
                                    continue
                                added_any_node = True
                                by_type_in_cat = {}
                                for o in items:
                                    otype = o.get("type", 0)
                                    by_type_in_cat.setdefault(otype, []).append(o)
                                n_types = len(by_type_in_cat)
                                group_node = dpg.add_tree_node(parent="debug_objects_tree_container", label="{}  [{} types]".format(group_name, n_types), leaf=False, default_open=False)
                                for otype in sorted(by_type_in_cat.keys(), key=lambda t: str(t).lower()):
                                    type_items = by_type_in_cat[otype]
                                    type_name = object_type_names.get(otype) or object_type_names.get(str(otype)) or ""
                                    type_label = "Type {} ({})  [{}]".format(otype, type_name, len(type_items)) if type_name else "Type {}  [{}]".format(otype, len(type_items))
                                    type_node = dpg.add_tree_node(parent=group_node, label=type_label, leaf=False, default_open=False)
                                    for obj in sorted(type_items, key=lambda o: str(o.get("objectId", "")).lower()):
                                        oid, obj_x, obj_y = obj.get("objectId", "?"), obj.get("x", 0), obj.get("y", 0)
                                        with dpg.tree_node(parent=type_node, label="objectId: {}".format(oid), leaf=False, default_open=False):
                                            dpg.add_text(default_value="Position: x={:.2f}, y={:.2f}".format(obj_x, obj_y), color=_C_SUBTEXT)

                            if has_any and not added_any_node:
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
                        if k in _MOUSE_BUTTONS:
                            if dpg.is_mouse_button_down(k):
                                down_now.add(k)
                        elif dpg.is_key_down(k):
                            down_now.add(k)
                    except Exception:
                        pass
                newly_down = down_now - _KEYBIND_PREV_DOWN
                _KEYBIND_PREV_DOWN = down_now
                if newly_down:
                    key_choice = next(iter(newly_down))
                    _KEYBINDS[_KEYBIND_LISTENING] = key_choice
                    try:
                        dpg.configure_item(f"kb_btn_{_KEYBIND_LISTENING}", label=_key_display(key_choice))
                    except Exception:
                        pass
                    _KEYBIND_LISTENING = None
            else:
                if _KEYBIND_LISTENING is not None:
                    try:
                        dpg.configure_item(
                            f"kb_btn_{_KEYBIND_LISTENING}",
                            label=_key_display(_KEYBINDS.get(_KEYBIND_LISTENING, 0)),
                        )
                    except Exception:
                        pass
                    _KEYBIND_LISTENING = None
                _KEYBIND_PREV_DOWN = set()
        except Exception:
            _KEYBIND_LISTENING = None
            _KEYBIND_PREV_DOWN = set()

        # ── cheats: sync checkboxes from backend only when the Cheats tab first becomes visible ─
        # (never overwrite while the tab is open, so user toggles stick and UI matches backend when opening)
        try:
            cheats_visible = _cheat_flags is not None and dpg.is_item_visible("cheats_tab")
            was_visible = _view_state.get("cheats_tab_was_visible", False)
            if cheats_visible and not was_visible:
                for key in ("autonexus", "autoability", "autododge", "autoloot",
                            "projectileNoclip", "follow", "ctrl_teleport", "noclip"):
                    tag = f"cheat_{key}"
                    if dpg.does_item_exist(tag):
                        try:
                            dpg.set_value(tag, _cheat_flags.flags.get(key, False))
                        except Exception:
                            pass
                if dpg.does_item_exist("cheat_warp_safe_radius"):
                    try:
                        dpg.set_value("cheat_warp_safe_radius",
                                      _cheat_flags.get_value("warp_safe_radius", 1.8))
                    except Exception:
                        pass
            _view_state["cheats_tab_was_visible"] = cheats_visible
        except Exception:
            _view_state["cheats_tab_was_visible"] = False

        # ── map drag / CTRL-warp / click-to-fire ───────────────────────────────
        ctrl_held = (dpg.is_key_down(dpg.mvKey_LControl) or
                     dpg.is_key_down(dpg.mvKey_RControl))
        fire_btn = _KEYBINDS.get("fire", dpg.mvMouseButton_Left)
        left_down = dpg.is_mouse_button_down(dpg.mvMouseButton_Left)
        right_down = dpg.is_mouse_button_down(dpg.mvMouseButton_Right)
        middle_down = dpg.is_mouse_button_down(dpg.mvMouseButton_Middle)
        if left_down:
            current_btn = dpg.mvMouseButton_Left
        elif right_down:
            current_btn = dpg.mvMouseButton_Right
        elif middle_down:
            current_btn = dpg.mvMouseButton_Middle
        else:
            current_btn = None
        left_just_pressed = left_down and not _view_state.get("last_left_down", False)
        _view_state["last_left_down"] = left_down

        # CTRL teleport: use checkbox as source of truth (UI may be toggled before backend sync)
        ctrl_teleport_enabled = False
        if _cheat_flags is not None:
            ctrl_teleport_enabled = _cheat_flags.flags.get("ctrl_teleport", False)
        try:
            if dpg.does_item_exist("cheat_ctrl_teleport") and dpg.get_value("cheat_ctrl_teleport"):
                ctrl_teleport_enabled = True
        except Exception:
            pass

        map_hovered = dpg.is_item_hovered(_MAP_DL)
        # Mouse inside map rect (fallback when hover is lost e.g. with Ctrl held)
        mouse_on_map = False
        try:
            mx_tmp, my_tmp = dpg.get_mouse_pos()
            rmin = dpg.get_item_rect_min(_MAP_DL)
            rmax = dpg.get_item_rect_max(_MAP_DL)
            if len(rmin) >= 2 and len(rmax) >= 2:
                mouse_on_map = (rmin[0] <= mx_tmp <= rmax[0] and rmin[1] <= my_tmp <= rmax[1])
        except Exception:
            pass

        # Ctrl+click on equip/bag slot with item → drop immediately (no drag)
        if left_just_pressed and ctrl_held and _pending_actions is not None:
            if dpg.is_item_hovered(_EQUIP_DL):
                eq_inp = _snapshot.get("equipment") or [None] * 4
                slot, has = _get_slot_under_cursor(_EQUIP_DL, eq_inp, 4, _EQ_SLOT, 0)
                if has and slot is not None:
                    _pending_actions.set_pending_inv_drop(slot)
            elif dpg.is_item_hovered(_BAG_DL):
                inv_inp = _snapshot.get("inventory") or [None] * 24
                bag_inp = inv_inp[_current_bag * 8 : _current_bag * 8 + 8]
                slot, has = _get_slot_under_cursor(_BAG_DL, bag_inp, 4, _SLOT, 4 + _current_bag * 8)
                if has and slot is not None:
                    _pending_actions.set_pending_inv_drop(slot)

        # Start inv-drop drag: left down on equipment or bag slot with item (no Ctrl)
        if left_down and not ctrl_held and _view_state.get("inv_drag_slot") is None:
            if dpg.is_item_hovered(_EQUIP_DL):
                eq = _snapshot.get("equipment") or [None] * 4
                slot, has = _get_slot_under_cursor(_EQUIP_DL, eq, 4, _EQ_SLOT, 0)
                if has and slot is not None:
                    _view_state["inv_drag_slot"] = slot
            elif dpg.is_item_hovered(_BAG_DL):
                inv = _snapshot.get("inventory") or [None] * 24
                bag_items = inv[_current_bag * 8 : _current_bag * 8 + 8]
                slot, has = _get_slot_under_cursor(_BAG_DL, bag_items, 4, _SLOT, 4 + _current_bag * 8)
                if has and slot is not None:
                    _view_state["inv_drag_slot"] = slot

        if map_hovered or mouse_on_map:
            if current_btn is not None:
                # If user is dragging an item for inv-drop, don't pan or record press
                if _view_state.get("inv_drag_slot") is not None:
                    pass
                else:
                    mx, my2 = dpg.get_mouse_pos()
                    if ctrl_held and current_btn == dpg.mvMouseButton_Left:
                        if (
                            _pending_actions is not None
                            and ctrl_teleport_enabled
                            and not _view_state.get("ctrl_warp_sent", False)
                        ):
                            try:
                                dl_rect = dpg.get_item_rect_min(_MAP_DL)
                                lx = mx - dl_rect[0]
                                ly = my2 - dl_rect[1]
                                cw, ch = float(_canvas_size[0]), float(_canvas_size[1])
                                wx = _view_state["view_offset_x"] + (lx - cw / 2) / _view_state["scale"]
                                wy = _view_state["view_offset_y"] + (ly - ch / 2) / _view_state["scale"]
                                # Send actual click position; backend chains 1.8-tile steps until we get there
                                _pending_actions.set_pending_warp(wx, wy)
                                _view_state["ctrl_warp_sent"] = True
                            except Exception:
                                pass
                        _view_state["dragging"] = False
                    else:
                        _view_state["ctrl_warp_sent"] = False
                        if not _view_state.get("dragging"):
                            _view_state["press_x"] = mx
                            _view_state["press_y"] = my2
                            _view_state["press_button"] = current_btn
                        if current_btn == dpg.mvMouseButton_Left and not ctrl_held:
                            if _view_state["dragging"]:
                                dx = (mx - _view_state["last_mouse_x"]) / _view_state["scale"]
                                dy = (my2 - _view_state["last_mouse_y"]) / _view_state["scale"]
                                _view_state["view_offset_x"] -= dx
                                _view_state["view_offset_y"] -= dy
                        _view_state["dragging"] = True
                        _view_state["last_mouse_x"] = mx
                        _view_state["last_mouse_y"] = my2
            else:
                # Mouse released: commit inv-drop if we were dragging onto map
                inv_drag = _view_state.get("inv_drag_slot")
                if inv_drag is not None:
                    if _pending_actions is not None:
                        _pending_actions.set_pending_inv_drop(inv_drag)
                    _view_state["inv_drag_slot"] = None
                was_dragging = _view_state.get("dragging", False)
                _view_state["dragging"] = False
                _view_state["ctrl_warp_sent"] = False
                # Click (no drag) with fire keybind → shoot toward mouse
                if was_dragging and _pending_actions is not None:
                    press_button = _view_state.get("press_button")
                    if press_button == fire_btn:
                        press_x = _view_state.get("press_x")
                        press_y = _view_state.get("press_y")
                        if press_x is not None and press_y is not None:
                            dx = _view_state["last_mouse_x"] - press_x
                            dy = _view_state["last_mouse_y"] - press_y
                            if math.hypot(dx, dy) < 8:
                                try:
                                    dl_rect = dpg.get_item_rect_min(_MAP_DL)
                                    lx = _view_state["last_mouse_x"] - dl_rect[0]
                                    ly = _view_state["last_mouse_y"] - dl_rect[1]
                                    cw, ch = float(_canvas_size[0]), float(_canvas_size[1])
                                    wx = _view_state["view_offset_x"] + (lx - cw / 2) / _view_state["scale"]
                                    wy = _view_state["view_offset_y"] + (ly - ch / 2) / _view_state["scale"]
                                    my = _snapshot.get("my_pos")
                                    if my is not None:
                                        my_x = float(my.get("x", 0)) + 0.5
                                        my_y = float(my.get("y", 0)) + 0.5
                                        angle = math.atan2(wy - my_y, wx - my_x)
                                        _pending_actions.set_pending_shoot_angle(angle)
                                except Exception:
                                    pass
        else:
            _view_state["dragging"] = False
            _view_state["ctrl_warp_sent"] = False
            if current_btn is None:
                _view_state["inv_drag_slot"] = None  # cancel inv-drop drag when release outside map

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
