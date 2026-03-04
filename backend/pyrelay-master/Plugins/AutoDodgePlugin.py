from PluginManager import plugin, hook
import math

from Data.WorldPosData import WorldPosData
from Helpers.Pathfinding import _is_walkable
from Helpers.ObjectData import PLAYER_RADIUS, BASE_PROJECTILE_RADIUS


# ── Tuning constants ──────────────────────────────────────────────────────────

# Fallback bullet speed used when we can't look up the actual value (tiles/sec).
DEFAULT_BULLET_SPEED = 10.0

# Fallback bullet lifetime when we can't look up the actual value (ms).
DEFAULT_LIFETIME_MS = 5000.0

# Fallback hit radius when projectile data is unavailable.
DEFAULT_HIT_RADIUS = BASE_PROJECTILE_RADIUS  # 0.15 tiles

# Extra buffer added on top of the geometric safe radius (tiles).
# A small margin compensates for network latency and movement imprecision.
SAFETY_MARGIN = 0.05

# Extra buffer beyond an AoE radius that still triggers a dodge (tiles).
AOE_MARGIN = 0.5

# How many ms ahead to project each bullet's position when evaluating danger.
LOOKAHEAD_MS = 150

# When the minimum clear distance isn't walkable/safe, keep stepping outward
# in increments of this size (tiles) up to this many extra steps.
DODGE_STEP_INC  = 0.5
DODGE_MAX_STEPS = 8


# ── Plugin ────────────────────────────────────────────────────────────────────

@plugin(active=True)
class AutoDodgePlugin:
    """
    Tracks enemy bullets (ENEMYSHOOT) and ground AoEs (AOE) and sets
    client.dodgePos to a safe position when a threat is detected.

    The dodge distance is not a fixed constant.  For each candidate direction
    the minimum step is the exact distance required for the player's hitbox
    to clear the bullet's travel path, derived from:

        min_step = safe_radius - lateral_clearance

    where safe_radius = PLAYER_RADIUS + bullet.hit_radius + SAFETY_MARGIN
    and lateral_clearance is how far the player already sits off the bullet
    trajectory laterally.  If that minimum spot isn't walkable or isn't safe
    from all threats, we step outward in DODGE_STEP_INC increments until we
    find a good position or exhaust DODGE_MAX_STEPS attempts.
    """

    def __init__(self):
        # (ownerId, bullet_index) -> bullet entry dict
        self._bullets: dict = {}
        # list of AoE entry dicts
        self._aoes: list = []

    # ── helpers ───────────────────────────────────────────────────────────────

    def _safe_radius(self, hit_radius: float) -> float:
        """Minimum centre-to-centre distance to avoid being hit."""
        return PLAYER_RADIUS + hit_radius + SAFETY_MARGIN

    def _point_to_segment_dist(self, px, py, ax, ay, bx, by) -> float:
        """Shortest distance from point (px,py) to segment (ax,ay)-(bx,by)."""
        dx, dy = bx - ax, by - ay
        seg_len_sq = dx * dx + dy * dy
        if seg_len_sq == 0.0:
            return math.hypot(px - ax, py - ay)
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_len_sq))
        cx = ax + t * dx
        cy = ay + t * dy
        return math.hypot(px - cx, py - cy)

    def _position_is_safe(self, px: float, py: float, now: int) -> bool:
        """Return True if (px,py) is clear of all live bullets and AoEs."""
        for data in self._bullets.values():
            age_s = (now - data["born"]) / 1000.0
            remaining_s = (data["lifetime"] - (now - data["born"])) / 1000.0
            if remaining_s <= 0:
                continue

            bx, by = self._project_bullet(data, age_s)
            ex, ey = self._project_bullet(data, age_s + remaining_s)

            safe_r = self._safe_radius(data["hit_radius"])
            if self._point_to_segment_dist(px, py, bx, by, ex, ey) < safe_r:
                return False

        for aoe in self._aoes:
            if aoe["expires"] <= now:
                continue
            dist = math.hypot(aoe["x"] - px, aoe["y"] - py)
            if dist < aoe["radius"] + AOE_MARGIN:
                return False

        return True

    # ── Bullet projection ─────────────────────────────────────────────────────

    def _project_bullet(self, data: dict, age_s: float) -> tuple[float, float]:
        """Return (x,y) of bullet at age_s seconds, plus LOOKAHEAD_MS extra."""
        sx, sy      = data["x"], data["y"]
        angle       = data["angle"]
        v0          = data["speed"]
        accel       = data["accel"]
        delay       = data["accel_delay"]
        clamp       = data["speed_clamp"]

        age_s = age_s + LOOKAHEAD_MS / 1000.0

        if accel == 0.0 or age_s <= 0:
            dist = v0 * age_s
        else:
            t1   = min(age_s, delay)
            dist = v0 * t1

            if age_s > delay:
                t2 = age_s - delay
                if clamp != 0.0 and accel != 0.0:
                    t_clamp = (clamp - v0) / accel
                    t_accel = min(t2, max(0.0, t_clamp))
                    t_post  = max(0.0, t2 - t_accel)
                    dist += v0 * t_accel + 0.5 * accel * t_accel ** 2
                    dist += clamp * t_post
                else:
                    dist += v0 * t2 + 0.5 * accel * t2 ** 2

        return sx + math.cos(angle) * dist, sy + math.sin(angle) * dist

    # ── Threat detection ──────────────────────────────────────────────────────

    def _nearest_bullet_threat(self, px: float, py: float, now: int) -> dict | None:
        best      = None
        best_dist = float("inf")

        for data in self._bullets.values():
            age_s = (now - data["born"]) / 1000.0
            bx, by = self._project_bullet(data, age_s)
            safe_r = self._safe_radius(data["hit_radius"])
            dist = math.hypot(bx - px, by - py)
            if dist < safe_r and dist < best_dist:
                best_dist = dist
                best = {
                    "x":          bx,
                    "y":          by,
                    "angle":      data["angle"],
                    "dist":       dist,
                    "type":       "bullet",
                    "hit_radius": data["hit_radius"],
                }
        return best

    def _nearest_aoe_threat(self, px: float, py: float) -> dict | None:
        best      = None
        best_dist = float("inf")

        for aoe in self._aoes:
            dist = math.hypot(aoe["x"] - px, aoe["y"] - py)
            if dist < aoe["radius"] + AOE_MARGIN and dist < best_dist:
                best_dist = dist
                best = {
                    "x":          aoe["x"],
                    "y":          aoe["y"],
                    "angle":      math.atan2(py - aoe["y"], px - aoe["x"]),
                    "dist":       dist,
                    "type":       "aoe",
                    "hit_radius": aoe["radius"],
                }
        return best

    # ── Dodge distance geometry ───────────────────────────────────────────────

    def _min_dodge_dist(self, px: float, py: float,
                        threat: dict, direction: float) -> float:
        """
        Compute the minimum distance to step in *direction* so the player's
        hitbox clears the threat.

        For a bullet threat the relevant geometry is perpendicular clearance
        from the bullet's travel line.  For an AoE it is radial clearance.

        Returns a distance in tiles (>= 0).
        """
        safe_r = self._safe_radius(threat["hit_radius"])

        if threat["type"] == "bullet":
            # Project player onto bullet travel direction, then measure
            # how far off the bullet axis we'd be at the candidate position.
            # The component of *direction* perpendicular to the bullet gives
            # lateral displacement per unit step; we need lateral >= safe_r.
            bullet_dir = threat["angle"]
            # Perpendicular component of our dodge direction relative to bullet
            perp = abs(math.sin(direction - bullet_dir))
            if perp > 1e-6:
                # How far we already sit laterally off the bullet axis
                dx = px - threat["x"]
                dy = py - threat["y"]
                current_lateral = abs(dx * math.sin(bullet_dir) - dy * math.cos(bullet_dir))
                needed = max(0.0, safe_r - current_lateral)
                return needed / perp
            else:
                # Moving parallel to the bullet — use direct distance fallback
                return max(0.0, safe_r - threat["dist"])

        else:  # AoE: radial clearance
            # We need dist(player_new, aoe_centre) >= safe_r
            # Along *direction* from player, the new distance is:
            #   sqrt((px + t*cos - ax)^2 + (py + t*sin - ay)^2) = safe_r
            # Solve the quadratic: t^2 + 2*b*t + (c - safe_r^2) = 0
            ax, ay = threat["x"], threat["y"]
            cx, cy = math.cos(direction), math.sin(direction)
            dx, dy = px - ax, py - ay
            b = dx * cx + dy * cy
            c = dx * dx + dy * dy
            disc = b * b - (c - safe_r * safe_r)
            if disc < 0:
                return 0.0  # already clear in this direction
            return max(0.0, -b + math.sqrt(disc))

    # ── Dodge position ────────────────────────────────────────────────────────

    def _compute_dodge(self, client, px: float, py: float,
                       threat: dict) -> WorldPosData | None:
        """
        Try escape directions in priority order:
          1. Strafe perpendicular to threat (left, then right)
          2. Run directly away
          3. Diagonal away-left / away-right

        For each direction the starting distance is the geometric minimum
        needed to clear the threat hitbox.  If that spot is unwalkable or
        still dangerous (other threats), step outward by DODGE_STEP_INC up to
        DODGE_MAX_STEPS times.

        Returns the first fully safe WorldPosData, or the best walkable
        fallback if no position is completely safe.
        """
        incoming = threat["angle"]
        now = client.getTime()

        candidates = [
            incoming + math.pi / 2,
            incoming - math.pi / 2,
            incoming + math.pi,
            incoming + math.pi * 3 / 4,
            incoming - math.pi * 3 / 4,
        ]

        state = client.pf_state
        best_fallback = None

        for direction in candidates:
            min_dist = self._min_dodge_dist(px, py, threat, direction)

            for step in range(DODGE_MAX_STEPS + 1):
                dist = min_dist + step * DODGE_STEP_INC
                tx = px + math.cos(direction) * dist
                ty = py + math.sin(direction) * dist

                if not _is_walkable(state, int(tx), int(ty)):
                    # Wall hit — no point stepping further in this direction
                    break

                if self._position_is_safe(tx, ty, now):
                    pos = WorldPosData()
                    pos.x = tx
                    pos.y = ty
                    return pos

                if best_fallback is None:
                    best_fallback = (tx, ty)

        if best_fallback:
            pos = WorldPosData()
            pos.x = best_fallback[0]
            pos.y = best_fallback[1]
            return pos

        return None

    def _evaluate_and_set_dodge(self, client):
        """
        Core logic: if current position is safe, clear dodgePos.
        If not, find and set a safe dodge position.
        Called immediately on ENEMYSHOOT/AOE and every newTick.
        """
        if client.pos is None:
            return

        now = client.getTime()
        px, py = client.pos.x, client.pos.y

        if self._position_is_safe(px, py, now):
            client.dodgePos = None
            return

        bullet_threat = self._nearest_bullet_threat(px, py, now)
        aoe_threat    = self._nearest_aoe_threat(px, py)

        if bullet_threat is None and aoe_threat is None:
            client.dodgePos = None
            return

        if bullet_threat is None:
            threat = aoe_threat
        elif aoe_threat is None:
            threat = bullet_threat
        else:
            threat = bullet_threat if bullet_threat["dist"] < aoe_threat["dist"] else aoe_threat

        client.dodgePos = self._compute_dodge(client, px, py, threat)

    # ── Packet hooks ──────────────────────────────────────────────────────────

    @hook("enemyShoot")
    def on_enemy_shoot(self, client, packet):
        now      = client.getTime()
        owner_id = packet.ownerId
        sx, sy   = packet.startingPos.x, packet.startingPos.y
        base_angle = packet.angle

        owner_type = client.object_types.get(owner_id)
        type_projs = client.projectile_data.get(owner_type, {}) if owner_type is not None else {}
        proj_data  = type_projs.get(packet.bulletType)

        if proj_data is not None and not proj_data.boomerang:
            speed       = proj_data.speed
            lifetime    = proj_data.lifetime_ms
            accel       = proj_data.accel
            accel_delay = proj_data.accel_delay
            speed_clamp = proj_data.speed_clamp
            hit_radius  = proj_data.hit_radius
        else:
            speed       = DEFAULT_BULLET_SPEED
            lifetime    = DEFAULT_LIFETIME_MS
            accel       = 0.0
            accel_delay = 0.0
            speed_clamp = 0.0
            hit_radius  = DEFAULT_HIT_RADIUS

        for i in range(max(1, packet.numShots)):
            angle = base_angle + i * packet.angleInc
            key   = (owner_id, (packet.bulletId + i) % 256)
            self._bullets[key] = {
                "x":           sx,
                "y":           sy,
                "angle":       angle,
                "born":        now,
                "speed":       speed,
                "lifetime":    lifetime,
                "accel":       accel,
                "accel_delay": accel_delay,
                "speed_clamp": speed_clamp,
                "hit_radius":  hit_radius,
            }

        self._evaluate_and_set_dodge(client)

    @hook("damage")
    def on_damage(self, client, packet):
        """Remove a bullet when it hits something — keeps the dict lean."""
        bid = packet.bulletId
        to_delete = next((k for k in self._bullets if k[1] == bid), None)
        if to_delete:
            del self._bullets[to_delete]

    @hook("aoe")
    def on_aoe(self, client, packet):
        now = client.getTime()
        self._aoes.append({
            "x":          packet.pos.x,
            "y":          packet.pos.y,
            "radius":     packet.radius,
            "expires":    now + int(packet.duration * 1000),
            "hit_radius": packet.radius,   # reused by _min_dodge_dist
        })
        self._evaluate_and_set_dodge(client)

    @hook("newTick")
    def on_new_tick(self, client, packet):
        """Expire stale entries and re-evaluate safety every tick."""
        now = client.getTime()

        self._bullets = {
            k: v for k, v in self._bullets.items()
            if now - v["born"] < v["lifetime"]
        }
        self._aoes = [a for a in self._aoes if a["expires"] > now]

        self._evaluate_and_set_dodge(client)
