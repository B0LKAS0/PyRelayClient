"""
Plugins/WasdPlugin.py

WASD keyboard movement with simple tile collision.

Reads key state from a shared dict written by the DearPyGui frontend
(via set_keys) on every newTick and steers client.nextPos so the client
walks in the pressed direction.

Controls
--------
  W / A / S / D  — north / west / south / east
  Diagonal combos (WA, WD, SA, SD) produce normalised diagonal movement.

Collision
---------
  Manual movement only blocks on KNOWN nowalk/sink/occupied tiles so the
  player never walks onto a tile that would cause a server disconnect.
  Unknown tiles (not yet received from the server) are treated as walkable
  to avoid freezing the player on map edges.

  For diagonal input, if the target tile is blocked the plugin tries each
  cardinal axis separately so the player can slide along walls without
  needing to change direction manually.

Notes
-----
  - While any WASD key is held this plugin owns client.nextPos.
  - On the first tick after all keys are released, nextPos is cleared so
    other plugins (pathfinding, EnterRealm, etc.) can take over again.
  - Key state is set by the GUI each frame (dpg.is_key_down -> set_keys).
  - client.pf_state.tile_map is populated by FollowPlugin on every UPDATE
    packet, so collision data is always current even when not following.
"""

import math

from Data.WorldPosData import WorldPosData
from PluginManager import plugin, hook

# ~200 ms per server tick (5 ticks/sec). Waypoint one tick ahead = full speed while held.
TICK_MS = 200

# ---------------------------------------------------------------------------
# Shared key state (written by GUI, read in on_new_tick)
# ---------------------------------------------------------------------------

_key_state = {"w": False, "a": False, "s": False, "d": False}


def set_keys(w: bool, a: bool, s: bool, d: bool):
    """Called by the DearPyGui frontend each frame with current WASD state."""
    _key_state["w"] = w
    _key_state["a"] = a
    _key_state["s"] = s
    _key_state["d"] = d


# ---------------------------------------------------------------------------
# Tile collision helpers
# ---------------------------------------------------------------------------

def _blocks_manual(pf_state, tx: int, ty: int) -> bool:
    """
    Return True only when (tx, ty) is a KNOWN blocked tile.
    Unknown tiles (not yet received) return False so movement is never
    frozen on unloaded map edges. When noclip cheat is on, never block.
    """
    try:
        import Plugins.CheatFlags as CheatFlags
        if CheatFlags.flags.get("noclip", False):
            return False
    except Exception:
        pass
    tile_type = pf_state.tile_map.get((tx, ty))
    if tile_type is None:
        return False  # not yet received — allow movement
    if tile_type < 0:
        return True
    if tile_type in pf_state.nowalk_tiles or tile_type in pf_state.sink_tiles:
        return True
    if pf_state.obj_map.get((tx, ty)):
        return True
    return False


def _pick_target(pf_state, pos, ndx: float, ndy: float, step: float):
    """
    Return a WorldPosData for the best allowed movement step, or None if
    the player is fully blocked in the requested direction(s).

    Priority:
      1. Full direction (diagonal or cardinal)
      2. X-only component  (slide vertically along a wall)
      3. Y-only component  (slide horizontally along a wall)
      4. None — no movement possible
    """
    cx, cy = pos.x, pos.y
    diagonal = ndx != 0.0 and ndy != 0.0

    # Full movement
    tx = int(cx + ndx * step)
    ty = int(cy + ndy * step)
    if not _blocks_manual(pf_state, tx, ty):
        return WorldPosData(cx + ndx * step, cy + ndy * step)

    if diagonal:
        # Try X axis alone
        if not _blocks_manual(pf_state, int(cx + ndx * step), int(cy)):
            return WorldPosData(cx + ndx * step, cy)
        # Try Y axis alone
        if not _blocks_manual(pf_state, int(cx), int(cy + ndy * step)):
            return WorldPosData(cx, cy + ndy * step)

    return None  # fully blocked


# ---------------------------------------------------------------------------
# Plugin
# ---------------------------------------------------------------------------

@plugin(active=True)
class WasdPlugin:
    """Move the client with W/A/S/D keys using continuous frame-based movement."""

    def __init__(self):
        print("[WASD] Loaded — use W/A/S/D to move")

    @hook("newTick")
    def on_new_tick(self, client, packet):
        """Update movement direction based on keys. updateFrameTime handles actual movement."""
        if client.pos is None:
            return

        w = _key_state["w"]
        a = _key_state["a"]
        s = _key_state["s"]
        d = _key_state["d"]

        dx = (1.0 if d else 0.0) - (1.0 if a else 0.0)
        dy = (1.0 if s else 0.0) - (1.0 if w else 0.0)

        # Normalize direction for consistent speed in all directions including diagonal
        length = math.hypot(dx, dy)
        if length > 0.001:
            client.move_dir["x"] = dx / length
            client.move_dir["y"] = dy / length
        else:
            client.move_dir["x"] = 0.0
            client.move_dir["y"] = 0.0
