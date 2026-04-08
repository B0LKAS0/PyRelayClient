"""
Helpers/Pathfinding.py

Weighted A* pathfinding with:
  - 8-directional movement (diagonal corner-cutting blocked)
  - Tile walkability cache (nowalk / sink)
  - Static blocking objects (OccupySquare)
  - Live enemy obstacle avoidance
  - Incremental map ingestion per UPDATE packet
  - Smart replan triggers (tile change, new obstacle, enemy on path)
  - Partial-path fallback when goal is unreachable
  - oid_to_pos alias for plugin compatibility (blocked_oid_to_pos)

Public API
----------
  create_pathfinding_state(...)        -> PathfindingState
  reset_pathfinding_state(state, client)
  update_enemy_positions(state, packet)
  walk_to_goal(state, client, packet, goal, **kwargs) -> bool
"""

import heapq
import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Dict, Optional, Set, Tuple

from Data.WorldPosData import WorldPosData

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
OBJECTS_PATH  = "Resources/objects.xml"
_SQRT2        = math.sqrt(2)
_SQRT2_MINUS1 = _SQRT2 - 1.0
_DIAG_COST    = _SQRT2          # ≈ 1.4142135
_INF          = float("inf")


# ---------------------------------------------------------------------------
# PathfindingState
# ---------------------------------------------------------------------------
@dataclass
class PathfindingState:
    # tile_type by integer grid coord
    tile_map:          Dict[Tuple[int,int], int]  = field(default_factory=dict)

    # Static blocking objects  {grid_pos -> set(oids)}
    obj_map:           Dict[Tuple[int,int], Set]  = field(default_factory=dict)
    # oid -> grid_pos  (blocked objects)
    blocked_oid_to_pos: Dict[int, Tuple[int,int]] = field(default_factory=dict)

    # Live enemy positions  {grid_pos -> set(oids)}
    enemy_map:         Dict[Tuple[int,int], Set]  = field(default_factory=dict)
    # oid -> grid_pos  (enemies only)
    enemy_oid_to_pos:  Dict[int, Tuple[int,int]]  = field(default_factory=dict)

    # Current planned path: list of (ix, iy)
    committed_path:    list  = field(default_factory=list)
    # Set version of committed_path[1:] kept in sync for O(1) overlap checks
    committed_set:     set   = field(default_factory=set)
    is_partial_path:   bool  = False
    retry_countdown:   int   = 0

    # Loaded from resource files / objects.xml
    nowalk_tiles:      Set[int] = field(default_factory=set)
    sink_tiles:        Set[int] = field(default_factory=set)
    blocked_types:     Set[int] = field(default_factory=set)
    enemy_types:       Set[int] = field(default_factory=set)

    # ------------------------------------------------------------------
    # Plugin-compatibility alias:  state.oid_to_pos == state.blocked_oid_to_pos
    # ------------------------------------------------------------------
    @property
    def oid_to_pos(self) -> Dict[int, Tuple[int,int]]:
        return self.blocked_oid_to_pos

    @oid_to_pos.setter
    def oid_to_pos(self, value):
        self.blocked_oid_to_pos = value


# ---------------------------------------------------------------------------
# Heap node  (slots for minimal memory / fast attribute access)
# ---------------------------------------------------------------------------
class _Node:
    __slots__ = ("x", "y", "g", "h", "f", "parent")

    def __init__(self, x: int, y: int, g: float = 0.0, h: float = 0.0, parent=None):
        self.x      = x
        self.y      = y
        self.g      = g
        self.h      = h
        self.f      = g + h
        self.parent = parent

    def __lt__(self, other: "_Node") -> bool:
        return self.f < other.f


# ---------------------------------------------------------------------------
# Resource loaders
# ---------------------------------------------------------------------------
def _load_enemy_types(path: str = OBJECTS_PATH) -> Set[int]:
    enemy_types: Set[int] = set()
    try:
        root = ET.parse(path).getroot()
        for obj in root.findall("Object"):
            if obj.find("Enemy") is not None:
                raw = obj.get("type")
                try:
                    enemy_types.add(int(raw, 16))
                except (ValueError, TypeError):
                    pass
    except (FileNotFoundError, ET.ParseError) as exc:
        print(f"[Pathfinding] WARNING: could not load enemy types – {exc}")
    print(f"[Pathfinding] Enemy types loaded: {len(enemy_types)}")
    return enemy_types


def _load_tile_set(filepath: str) -> Set[int]:
    result: Set[int] = set()
    try:
        with open(filepath, "r", encoding="utf-8") as fh:
            for raw in fh:
                parts = raw.strip().split("\t")
                if not parts or not parts[0]:
                    continue
                try:
                    result.add(int(parts[0]))
                except ValueError:
                    pass
    except FileNotFoundError:
        print(f"[Pathfinding] WARNING: not found – {filepath}")
    except OSError as exc:
        print(f"[Pathfinding] ERROR reading {filepath}: {exc}")
    return result


def _load_blocked_objects(filepath: str) -> Set[int]:
    result: Set[int] = set()
    try:
        with open(filepath, "r", encoding="utf-8") as fh:
            for raw in fh:
                parts = raw.strip().split("\t")
                if len(parts) < 4:
                    continue
                if "OccupySquare" not in parts[3]:
                    continue
                try:
                    result.add(int(parts[0]))
                except ValueError:
                    pass
    except FileNotFoundError:
        print(f"[Pathfinding] WARNING: not found – {filepath}")
    except OSError as exc:
        print(f"[Pathfinding] ERROR reading {filepath}: {exc}")
    return result


# ---------------------------------------------------------------------------
# Public state management
# ---------------------------------------------------------------------------
def create_pathfinding_state(
    nowalk_path:  str = "Resources/nowalk.txt",
    sink_path:    str = "Resources/sink.txt",
    blocked_path: str = "Resources/blocked.txt",
) -> PathfindingState:
    state = PathfindingState()
    state.nowalk_tiles   = _load_tile_set(nowalk_path)
    state.sink_tiles     = _load_tile_set(sink_path)
    state.blocked_types  = _load_blocked_objects(blocked_path)
    state.enemy_types    = _load_enemy_types()
    print(
        "[Pathfinding] Loaded | "
        f"nowalk={len(state.nowalk_tiles)} | "
        f"sink={len(state.sink_tiles)} | "
        f"blocking_objects={len(state.blocked_types)}"
    )
    return state


def reset_pathfinding_state(state: PathfindingState, client) -> None:
    """Call on MAPINFO / reconnect to wipe all cached world data."""
    state.tile_map.clear()
    state.obj_map.clear()
    state.blocked_oid_to_pos.clear()
    state.enemy_map.clear()
    state.enemy_oid_to_pos.clear()
    state.committed_path  = []
    state.committed_set   = set()
    state.is_partial_path = False
    state.retry_countdown = 0
    client.nextPos        = []


# ---------------------------------------------------------------------------
# Enemy tracking  (called from walk_to_goal AND standalone by plugins)
# ---------------------------------------------------------------------------
def update_enemy_positions(state: PathfindingState, packet) -> None:
    """
    Keep state.enemy_map / state.enemy_oid_to_pos current from any packet
    that carries newObjs, statuses, or drops attributes.
    """
    enemy_types      = state.enemy_types
    enemy_map        = state.enemy_map
    enemy_oid_to_pos = state.enemy_oid_to_pos

    # ---- new / entering objects ----------------------------------------
    for obj in getattr(packet, "newObjs", ()):
        if obj.objectType not in enemy_types:
            continue
        oid     = obj.status.objectId
        new_key = (int(obj.status.pos.x), int(obj.status.pos.y))
        old_key = enemy_oid_to_pos.get(oid)
        if old_key is not None and old_key != new_key:
            _discard_from_map(enemy_map, old_key, oid)
        enemy_map.setdefault(new_key, set()).add(oid)
        enemy_oid_to_pos[oid] = new_key

    # ---- position updates from NEWTICK ---------------------------------
    for status in getattr(packet, "statuses", ()):
        oid     = status.objectId
        old_key = enemy_oid_to_pos.get(oid)
        if old_key is None:
            continue
        new_key = (int(status.pos.x), int(status.pos.y))
        if new_key != old_key:
            _discard_from_map(enemy_map, old_key, oid)
            enemy_map.setdefault(new_key, set()).add(oid)
            enemy_oid_to_pos[oid] = new_key

    # ---- despawning objects --------------------------------------------
    for oid in getattr(packet, "drops", ()):
        key = enemy_oid_to_pos.pop(oid, None)
        if key is not None:
            _discard_from_map(enemy_map, key, oid)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------
def _discard_from_map(mapping: dict, key, oid: int) -> None:
    """Remove oid from mapping[key]; delete key if the set becomes empty."""
    bucket = mapping.get(key)
    if bucket is None:
        return
    bucket.discard(oid)
    if not bucket:
        del mapping[key]


def _is_walkable(state: PathfindingState, x: int, y: int) -> bool:
    try:
        import Plugins.CheatFlags as CheatFlags
        if CheatFlags.flags.get("noclip", False):
            tile_type = state.tile_map.get((x, y))
            if tile_type is None or tile_type < 0:
                return False
            return True
    except Exception:
        pass
    tile_type = state.tile_map.get((x, y))
    if tile_type is None or tile_type < 0:
        return False
    if tile_type in state.nowalk_tiles or tile_type in state.sink_tiles:
        return False
    if state.obj_map.get((x, y)):
        return False
    if state.enemy_map.get((x, y)):
        return False
    return True


def _heuristic(x1: int, y1: int, x2: int, y2: int) -> float:
    """Octile distance – admissible for 8-directional grids."""
    dx = abs(x1 - x2)
    dy = abs(y1 - y2)
    # max(dx,dy) + (√2-1)*min(dx,dy)  — avoids a branch
    if dx > dy:
        return dx + _SQRT2_MINUS1 * dy
    return dy + _SQRT2_MINUS1 * dx


# Pre-compute neighbour offsets as a tuple of (dx, dy, cost, is_diagonal)
_NEIGHBOURS = (
    ( 1,  0, 1.0,         False),
    (-1,  0, 1.0,         False),
    ( 0,  1, 1.0,         False),
    ( 0, -1, 1.0,         False),
    ( 1,  1, _DIAG_COST,  True),
    ( 1, -1, _DIAG_COST,  True),
    (-1,  1, _DIAG_COST,  True),
    (-1, -1, _DIAG_COST,  True),
)


def _neighbors(state: PathfindingState, x: int, y: int):
    """Yield (nx, ny, cost) for all walkable neighbours with corner-cut blocking."""
    tile_map    = state.tile_map
    nowalk      = state.nowalk_tiles
    sink        = state.sink_tiles
    obj_map     = state.obj_map
    enemy_map   = state.enemy_map

    def _walk(tx, ty) -> bool:
        try:
            import Plugins.CheatFlags as CheatFlags
            if CheatFlags.flags.get("noclip", False):
                tt = tile_map.get((tx, ty))
                if tt is None or tt < 0:
                    return False
                return True
        except Exception:
            pass
        tt = tile_map.get((tx, ty))
        if tt is None or tt < 0 or tt in nowalk or tt in sink:
            return False
        if obj_map.get((tx, ty)):
            return False
        if enemy_map.get((tx, ty)):
            return False
        return True

    for dx, dy, cost, diag in _NEIGHBOURS:
        nx, ny = x + dx, y + dy
        if diag:
            # Both cardinal neighbours must be open to allow diagonal movement
            if not (_walk(x + dx, y) and _walk(x, y + dy)):
                continue
        if _walk(nx, ny):
            yield nx, ny, cost


def _rebuild(node: _Node) -> list:
    path = []
    cur  = node
    while cur is not None:
        path.append((cur.x, cur.y))
        cur = cur.parent
    path.reverse()
    return path


# ---------------------------------------------------------------------------
# Core A* (weighted / greedy optional)
# ---------------------------------------------------------------------------
def _astar(
    state:            PathfindingState,
    sx:               int,
    sy:               int,
    gx:               int,
    gy:               int,
    max_nodes:        int,
    heuristic_weight: float = 1.5,
) -> Tuple[Optional[list], bool]:
    """
    Weighted A* from (sx,sy) to (gx,gy).

    heuristic_weight > 1.0  →  faster but slightly suboptimal paths.
    Default 1.5 is a good trade-off for real-time replanning.

    Returns (path, reached_goal):
      path         – list of (ix,iy) from start to best node reached
      reached_goal – True only when (gx,gy) was actually expanded
    """
    if sx == gx and sy == gy:
        return [(sx, sy)], True

    h0    = _heuristic(sx, sy, gx, gy) * heuristic_weight
    start = _Node(sx, sy, g=0.0, h=h0)

    open_heap: list  = [(start.f, start)]
    best_g:   dict   = {(sx, sy): 0.0}
    closed:   set    = set()
    best_node         = start     # tracks closest node to goal (for partial paths)

    iters = 0
    while open_heap and iters < max_nodes:
        iters += 1
        _, current = heapq.heappop(open_heap)
        pos = (current.x, current.y)

        if pos in closed:
            continue
        closed.add(pos)

        # Track the node that got closest to the goal (smallest h)
        if current.h < best_node.h:
            best_node = current

        if pos == (gx, gy):
            return _rebuild(current), True

        for nx, ny, cost in _neighbors(state, current.x, current.y):
            npos = (nx, ny)
            if npos in closed:
                continue
            ng = current.g + cost
            if ng < best_g.get(npos, _INF):
                best_g[npos] = ng
                nh = _heuristic(nx, ny, gx, gy) * heuristic_weight
                nb = _Node(nx, ny, g=ng, h=nh, parent=current)
                heapq.heappush(open_heap, (nb.f, nb))

    # Exhausted budget or open list – return partial path if we made progress
    if best_node is start:
        return None, False
    return _rebuild(best_node), False


# ---------------------------------------------------------------------------
# Path utilities
# ---------------------------------------------------------------------------
def _path_to_worldpos(path: list) -> list:
    """Convert integer tile coords to WorldPosData (tile-centred)."""
    return [WorldPosData(tx + 0.5, ty + 0.5) for tx, ty in path[1:]]


def _set_committed_path(state: PathfindingState, path: list) -> None:
    """Store path and rebuild the O(1) overlap set atomically."""
    state.committed_path = path
    state.committed_set  = set(path[1:]) if len(path) > 1 else set()


def _overlaps_path(state: PathfindingState, coords) -> bool:
    """Return True if any coord in *coords* is on the remaining committed path."""
    return bool(state.committed_set & (coords if isinstance(coords, set) else set(coords)))


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------
def walk_to_goal(
    state:               PathfindingState,
    client,
    packet,
    goal:                Tuple[float, float],
    arrival_dist:        float = 3.0,
    max_astar_nodes:     int   = 20_000,
    retry_ticks:         int   = 20,
    min_tiles_before_plan: int = 50,
    heuristic_weight:    float = 1.5,
) -> bool:
    """
    Ingest one UPDATE packet and move the client toward *goal*.

    Returns True the tick the client is considered to have arrived.
    """
    goal_x, goal_y = goal
    needs_replan   = False

    # ------------------------------------------------------------------
    # 1. Ingest tile updates
    # ------------------------------------------------------------------
    nowalk   = state.nowalk_tiles
    sink     = state.sink_tiles
    tile_map = state.tile_map

    changed_tiles: set = set()
    for tile in getattr(packet, "tiles", ()):
        tx = getattr(tile, "x", None)
        ty = getattr(tile, "y", None)
        tt = getattr(tile, "type", None)
        if tx is None or ty is None or tt is None:
            continue

        key = (int(tx), int(ty))
        old = tile_map.get(key)
        if old == tt:
            continue
        tile_map[key] = tt

        # Track walkability changes for replan trigger
        old_walk = old is not None and old >= 0 and old not in nowalk and old not in sink
        new_walk = tt  >= 0 and tt  not in nowalk and tt  not in sink
        if old_walk != new_walk:
            changed_tiles.add(key)

    if changed_tiles and _overlaps_path(state, changed_tiles):
        needs_replan = True

    # ------------------------------------------------------------------
    # 2. Ingest new static blocking objects
    # ------------------------------------------------------------------
    new_obj_tiles: set = set()
    for obj in getattr(packet, "newObjs", ()):
        if obj.objectType not in state.blocked_types:
            continue
        key = (int(obj.status.pos.x), int(obj.status.pos.y))
        oid = obj.status.objectId
        state.obj_map.setdefault(key, set()).add(oid)
        state.blocked_oid_to_pos[oid] = key
        new_obj_tiles.add(key)

    if new_obj_tiles and _overlaps_path(state, new_obj_tiles):
        needs_replan = True

    # ------------------------------------------------------------------
    # 3. Remove despawned objects
    # ------------------------------------------------------------------
    for oid in getattr(packet, "drops", ()):
        key = state.blocked_oid_to_pos.pop(oid, None)
        if key is not None:
            _discard_from_map(state.obj_map, key, oid)

    # ------------------------------------------------------------------
    # 4. Update enemy positions; replan if an enemy occupies our path
    # ------------------------------------------------------------------
    update_enemy_positions(state, packet)

    if state.enemy_map and _overlaps_path(state, state.enemy_map):
        needs_replan = True

    # ------------------------------------------------------------------
    # 5. Early-out: client position unknown
    # ------------------------------------------------------------------
    pos = getattr(client, "pos", None)
    if pos is None:
        return False

    # ------------------------------------------------------------------
    # 6. Arrival check
    # ------------------------------------------------------------------
    dx = pos.x - goal_x
    dy = pos.y - goal_y
    if dx * dx + dy * dy < arrival_dist * arrival_dist:
        client.nextPos = []
        _set_committed_path(state, [])
        state.is_partial_path = False
        return True

    # ------------------------------------------------------------------
    # 7. Map still loading?
    # ------------------------------------------------------------------
    if len(tile_map) < min_tiles_before_plan:
        return False

    # ------------------------------------------------------------------
    # 8. Retry cooldown (after a failed plan)
    # ------------------------------------------------------------------
    if state.retry_countdown > 0:
        state.retry_countdown -= 1
        return False

    # ------------------------------------------------------------------
    # 9. Decide whether to (re)plan
    # ------------------------------------------------------------------
    queue_empty   = len(client.nextPos) == 0
    frontier_done = state.is_partial_path and queue_empty

    if not (needs_replan or queue_empty or frontier_done):
        return False

    # ------------------------------------------------------------------
    # 10. Run A*
    # ------------------------------------------------------------------
    cx, cy = int(pos.x), int(pos.y)
    gx, gy = int(goal_x), int(goal_y)

    path, reached = _astar(state, cx, cy, gx, gy, max_astar_nodes, heuristic_weight)

    if not path or len(path) < 2:
        client.nextPos = []
        _set_committed_path(state, [])
        state.is_partial_path = False
        state.retry_countdown = retry_ticks
        return False

    _set_committed_path(state, path)
    state.is_partial_path = not reached
    client.nextPos         = _path_to_worldpos(path)
    return False
