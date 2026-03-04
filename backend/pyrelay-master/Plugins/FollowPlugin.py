from PluginManager import plugin, hook, packetHook
import math

from Helpers.Pathfinding import reset_pathfinding_state, _astar, _path_to_worldpos

# Set by DearPyGui "Set follow" button; consumed in newTick for current client
_follow_target_from_gui = None


def set_follow_target_from_gui(name):
    """Called by the GUI when user sets a follow target name."""
    global _follow_target_from_gui
    _follow_target_from_gui = (name.strip() or None) if name else None


@plugin(active=True)
class FollowPlugin:
    """Follow a named player using PlayerTrackerPlugin for position data.

    Controls (private message to the running character):
      - follow <playername>   -- start following that player
      - follow off            -- stop following
    """

    # Stop chasing when within this many tiles
    ARRIVAL_DIST = 1.0

    # Only replan if target moved more than this many tiles since last plan
    REPLAN_THRESHOLD = 1.0

    # Weighted A* heuristic multiplier. 2.5 = very greedy, finds path in ~10x
    # fewer nodes than standard A* with minor path quality loss in open terrain.
    HEURISTIC_WEIGHT = 2.5

    # Max A* nodes per replan. At weight=2.5, 3000 covers 40+ tile range easily.
    MAX_NODES = 3000

    def __init__(self):
        self.follow_target = {}   # {client.guid: str | None}
        self.last_goal = {}       # {client.guid: (goal_x, goal_y)}
        print("[FollowPlugin] Loaded")

    # ------------------------------------------------------------------ helpers

    def _target(self, client):
        return self.follow_target.get(client.guid)

    def _set_target(self, client, name):
        self.follow_target[client.guid] = name.lower() if name else None
        self.last_goal.pop(client.guid, None)

    def _get_tracker(self):
        for cls in packetHook._classes:
            if type(cls).__name__ == "PlayerTrackerPlugin":
                return cls
        return None

    def _get_target_pos(self, client):
        target_name = self._target(client)
        if target_name is None:
            return None
        tracker = self._get_tracker()
        if tracker is None:
            print("[FollowPlugin] WARNING: PlayerTrackerPlugin not found")
            return None
        for player in tracker.players.get(client.guid, []):
            if player.name.lower() == target_name:
                return (player.pos.x, player.pos.y) if player.pos else None
        return None

    # ------------------------------------------------------------------ hooks

    @hook("newTick")
    def onNewTick(self, client, packet):
        global _follow_target_from_gui
        if _follow_target_from_gui is not None:
            name = _follow_target_from_gui
            _follow_target_from_gui = None
            self._set_target(client, name)
            if name:
                print("[FollowPlugin] GUI set follow target: '{}'".format(name))

        return packet

    @hook("mapInfo")
    def onMapInfo(self, client, packet):
        reset_pathfinding_state(client.pf_state, client)
        self.last_goal.pop(client.guid, None)
        target = self._target(client)
        if target:
            print(f"[FollowPlugin] Map changed -- will follow '{target}' once located")

    @hook("update")
    def onUpdate(self, client, packet):
        # Always ingest tiles/objects so pf_state stays current
        self._ingest_map_data(client, packet)

        if self._target(client) is None or client.pos is None:
            return

        target_pos = self._get_target_pos(client)
        if target_pos is None:
            return

        goal_x, goal_y = target_pos
        px, py = client.pos.x, client.pos.y
        dist = math.hypot(px - goal_x, py - goal_y)

        if dist < self.ARRIVAL_DIST:
            client.nextPos = []
            client.pf_state.committed_path = []
            client.pf_state.is_partial_path = False
            self.last_goal[client.guid] = (goal_x, goal_y)
            return

        # Replan if: target moved, queue empty, or last plan was partial
        last = self.last_goal.get(client.guid)
        target_moved = math.hypot(goal_x - last[0], goal_y - last[1]) if last else float("inf")

        needs_replan = (
            target_moved >= self.REPLAN_THRESHOLD
            or len(client.nextPos) == 0
            or client.pf_state.is_partial_path
        )

        if not needs_replan:
            return

        cx, cy = int(px), int(py)
        gx, gy = int(goal_x), int(goal_y)

        path, reached = _astar(
            client.pf_state, cx, cy, gx, gy,
            max_nodes=self.MAX_NODES,
            heuristic_weight=self.HEURISTIC_WEIGHT,
        )

        if not path or len(path) < 2:
            client.nextPos = []
            client.pf_state.committed_path = []
            client.pf_state.is_partial_path = False
            return

        client.pf_state.committed_path = path
        client.pf_state.is_partial_path = not reached
        client.nextPos = _path_to_worldpos(path)
        self.last_goal[client.guid] = (goal_x, goal_y)

    @hook("text")
    def onText(self, client, packet):
        if packet.recipient != client.playerData.name:
            return

        msg = packet.text.strip()
        lower = msg.lower()

        if lower == "follow off":
            self._set_target(client, None)
            client.nextPos = []
            client.pf_state.committed_path = []
            client.pf_state.is_partial_path = False
            print(f"[{client.alias}] Follow disabled")

        elif lower.startswith("follow "):
            name = msg[7:].strip()
            if name:
                self._set_target(client, name)
                tracker = self._get_tracker()
                already_known = tracker and any(
                    p.name.lower() == name.lower()
                    for p in tracker.players.get(client.guid, [])
                )
                print(f"[{client.alias}] Now following '{name}'"
                      + (" (already located)" if already_known else " (searching...)"))

    def _ingest_map_data(self, client, packet):
        state = client.pf_state

        for tile in getattr(packet, "tiles", []):
            tx = getattr(tile, "x", None)
            ty = getattr(tile, "y", None)
            tt = getattr(tile, "type", None)
            if tx is not None and ty is not None and tt is not None:
                key = (int(tx), int(ty))
                if state.tile_map.get(key) != tt:
                    state.tile_map[key] = tt

        for obj in getattr(packet, "newObjs", []):
            if obj.objectType not in state.blocked_types:
                continue
            key = (int(obj.status.pos.x), int(obj.status.pos.y))
            oid = obj.status.objectId
            state.obj_map.setdefault(key, set()).add(oid)
            state.oid_to_pos[oid] = key

        for oid in getattr(packet, "drops", []):
            key = state.oid_to_pos.pop(oid, None)
            if key:
                oids = state.obj_map.get(key)
                if oids:
                    oids.discard(oid)
                    if not oids:
                        del state.obj_map[key]
