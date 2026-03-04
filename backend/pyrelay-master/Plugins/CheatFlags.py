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
}

def get(name, default=False):
    return flags.get(name, default)

def set_flag(name, value):
    if name in flags:
        flags[name] = bool(value)
