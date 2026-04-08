"""
Shared cheat toggles for frontend. WebSocketServerPlugin sets these when it receives setCheat.
Plugins (AutoNexus, AutoAbility, etc.) read flags to enable/disable behavior.
"""
# name -> bool; frontend can toggle via WebSocket
flags = {
    "autonexus": False,
    "autoability": False,
    "autododge": False,
    "autoloot": False,
    "projectileNoclip": False,
    "follow": False,
    "ctrl_teleport": False,
    "noclip": False,  # ignore nowalk/sink/blocked tiles for movement and pathfinding
}

# Numeric settings (e.g. warp_safe_radius in tiles) — frontend can change via UI
values = {
    "warp_safe_radius": 1.8,  # max tiles per step for CTRL teleport; circle shows this radius
}

def get(name, default=False):
    return flags.get(name, default)

def set_flag(name, value):
    if name in flags:
        flags[name] = bool(value)

def get_value(name, default=None):
    return values.get(name, default)

def set_value(name, value):
    if name in values:
        try:
            values[name] = float(value)
        except (TypeError, ValueError):
            pass
