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
