"""
Shared pending actions for the DearPyGui frontend.
The GUI calls set_pending_use_portal(oid) / set_pending_teleport(oid) /
set_pending_warp(x, y); PendingActionsPlugin consumes them in NEWTICK.
"""

import threading

_pending_use_portal_object_id = None
_pending_teleport_object_id = None
_pending_warp = None          # (x: float, y: float) or None
_pending_escape = False       # True when GUI requested ESCAPE (nexus)
_pending_chat_text = None     # str or None — next PLAYERTEXT to send
_pending_request_trade_name = None  # str or None — REQUESTTRADE with this player name
_pending_shoot_angle = None   # float (radians) or None — shoot toward this angle (from canvas click)
_pending_inv_drop_slot = None  # int or None — slot index to drop (0-3 equip, 4+ inv)
_pending_create_character = None  # dict or None — {classType, skinType, isChallenger, isSeasonal, isBonus}
_pending_load_character_id = None  # int or None — LOAD this charId (reconnect)
_lock = threading.Lock()


def set_pending_use_portal(object_id):
    with _lock:
        global _pending_use_portal_object_id
        _pending_use_portal_object_id = object_id


def set_pending_teleport(object_id):
    with _lock:
        global _pending_teleport_object_id
        _pending_teleport_object_id = object_id


def set_pending_escape():
    """Request sending an ESCAPE packet on the next tick."""
    with _lock:
        global _pending_escape
        _pending_escape = True


def set_pending_warp(x: float, y: float):
    """Warp the player to an arbitrary world position on the next tick."""
    with _lock:
        global _pending_warp
        _pending_warp = (float(x), float(y))


def take_pending_use_portal():
    with _lock:
        global _pending_use_portal_object_id
        oid = _pending_use_portal_object_id
        _pending_use_portal_object_id = None
        return oid


def take_pending_teleport():
    with _lock:
        global _pending_teleport_object_id
        oid = _pending_teleport_object_id
        _pending_teleport_object_id = None
        return oid


def take_pending_warp():
    """Return (x, y) and clear, or None if nothing pending."""
    with _lock:
        global _pending_warp
        pos = _pending_warp
        _pending_warp = None
        return pos


def take_pending_escape():
    """Return True once when an ESCAPE was requested, else False."""
    with _lock:
        global _pending_escape
        val = _pending_escape
        _pending_escape = False
        return val


def set_pending_chat(text):
    """Queue a chat message to send as PLAYERTEXT (next tick)."""
    with _lock:
        global _pending_chat_text
        _pending_chat_text = str(text) if text else None


def take_pending_chat():
    """Return queued chat text and clear, or None."""
    with _lock:
        global _pending_chat_text
        t = _pending_chat_text
        _pending_chat_text = None
        return t


def set_pending_request_trade(player_name):
    """Queue REQUESTTRADE for the given player name (next tick)."""
    with _lock:
        global _pending_request_trade_name
        _pending_request_trade_name = str(player_name) if player_name else None


def take_pending_request_trade():
    """Return queued trade target name and clear, or None."""
    with _lock:
        global _pending_request_trade_name
        n = _pending_request_trade_name
        _pending_request_trade_name = None
        return n


def set_pending_shoot_angle(angle_radians: float):
    """Queue a shoot toward the given angle (e.g. from left-click on map canvas)."""
    with _lock:
        global _pending_shoot_angle
        _pending_shoot_angle = float(angle_radians)


def take_pending_shoot_angle():
    """Return queued shoot angle (radians) and clear, or None."""
    with _lock:
        global _pending_shoot_angle
        a = _pending_shoot_angle
        _pending_shoot_angle = None
        return a


def set_pending_inv_drop(slot_id: int):
    """Queue an INVDROP for the given slot (0-3 equipment, 4+ inventory) on next tick."""
    with _lock:
        global _pending_inv_drop_slot
        _pending_inv_drop_slot = int(slot_id)


def take_pending_inv_drop():
    """Return queued inv-drop slot index and clear, or None."""
    with _lock:
        global _pending_inv_drop_slot
        s = _pending_inv_drop_slot
        _pending_inv_drop_slot = None
        return s


def set_pending_create_character(class_type: int, skin_type: int = 0,
                                 is_challenger: bool = False, is_seasonal: bool = False, is_bonus: bool = False):
    """Queue a CREATE request. Plugin will reconnect and create on next MAPINFO."""
    with _lock:
        global _pending_create_character
        _pending_create_character = {
            "classType": int(class_type),
            "skinType": int(skin_type),
            "isChallenger": bool(is_challenger),
            "isSeasonal": bool(is_seasonal),
            "isBonus": bool(is_bonus),
        }


def take_pending_create_character():
    """Return queued create request dict and clear, or None."""
    with _lock:
        global _pending_create_character
        d = _pending_create_character
        _pending_create_character = None
        return d


def set_pending_load_character(char_id: int):
    """Queue loading an existing character by charId. Plugin will reconnect and LOAD on next MAPINFO."""
    with _lock:
        global _pending_load_character_id
        _pending_load_character_id = int(char_id)


def take_pending_load_character():
    """Return queued load charId and clear, or None."""
    with _lock:
        global _pending_load_character_id
        cid = _pending_load_character_id
        _pending_load_character_id = None
        return cid
