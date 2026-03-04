"""
Helpers/ObjectData.py

Parses objects.xml at startup and provides two lookups:

  PROJECTILES  — {object_type_int: {projectile_id_int: ProjectileData}}
  OBJECT_NAMES — {object_type_int: id_string}   (for debugging)

Used by:
  - Client.__init__  to set client.projectile_data
  - AutoDodgePlugin  to look up real bullet speed/lifetime/radius per shot
  - Client.onUpdate  to build the oid->type map needed for the lookup chain
"""

import xml.etree.ElementTree as ET
from dataclasses import dataclass

OBJECTS_PATH = "Resources/objects.xml"

# Base projectile hit radius in tiles at Size=100.
# The game hardcodes 0.15 tiles as the collision radius for a standard-sized
# projectile. We scale this linearly by Size/100 to get per-projectile values.
BASE_PROJECTILE_RADIUS = 0.15

# Player character hit radius in tiles (hardcoded in the game client).
PLAYER_RADIUS = 0.35


@dataclass
class ProjectileData:
    # All speed values are in tiles/sec  (XML stores tiles/sec * 10)
    speed:       float   # initial speed (tiles/sec)
    lifetime_ms: float   # how long the bullet lives (ms)
    accel:       float   # acceleration (tiles/sec²), 0 if none
    accel_delay: float   # seconds before acceleration kicks in
    speed_clamp: float   # max speed after acceleration (0 = unclamped)
    boomerang:   bool    # reverses at lifetime/2
    hit_radius:  float   # collision radius in tiles, scaled from Size/100


def parse_objects(path: str = OBJECTS_PATH) -> dict[int, dict[int, ProjectileData]]:
    """
    Returns {object_type: {projectile_index: ProjectileData}}
    Only objects that have at least one <Projectile> child are included.
    """
    lookup: dict[int, dict[int, ProjectileData]] = {}

    try:
        tree = ET.parse(path)
    except FileNotFoundError:
        print(f"[ObjectData] WARNING: not found - {path}")
        return lookup
    except ET.ParseError as exc:
        print(f"[ObjectData] ERROR parsing {path}: {exc}")
        return lookup

    root = tree.getroot()

    for obj in root.findall('Object'):
        projs = obj.findall('Projectile')
        if not projs:
            continue

        raw_type = obj.get('type')
        try:
            obj_type = int(raw_type, 16)
        except (ValueError, TypeError):
            continue

        proj_map: dict[int, ProjectileData] = {}

        for p in projs:
            try:
                pid = int(p.get('id'))
            except (ValueError, TypeError):
                continue

            speed_raw    = p.findtext('Speed')
            lifetime_raw = p.findtext('LifetimeMS')
            accel_raw    = p.findtext('Acceleration')
            delay_raw    = p.findtext('AccelerationDelay')
            clamp_raw    = p.findtext('SpeedClamp')
            size_raw     = p.findtext('Size')

            # Size=0 or missing both fall back to 100 (standard scale).
            size = int(size_raw) if size_raw else 100
            if size <= 0:
                size = 100
            hit_radius = BASE_PROJECTILE_RADIUS * (size / 100.0)

            proj_map[pid] = ProjectileData(
                speed       = float(speed_raw)    / 10.0 if speed_raw    else 10.0,
                lifetime_ms = float(lifetime_raw)        if lifetime_raw  else 5000.0,
                accel       = float(accel_raw)    / 10.0 if accel_raw    else 0.0,
                accel_delay = float(delay_raw)    / 1000.0 if delay_raw  else 0.0,
                speed_clamp = float(clamp_raw)    / 10.0 if clamp_raw    else 0.0,
                boomerang   = p.find('Boomerang') is not None,
                hit_radius  = hit_radius,
            )

        if proj_map:
            lookup[obj_type] = proj_map

    print(f"[ObjectData] Loaded {len(lookup)} object types, "
          f"{sum(len(v) for v in lookup.values())} projectile definitions")
    return lookup