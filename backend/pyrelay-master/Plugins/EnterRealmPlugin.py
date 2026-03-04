"""
EnterRealmPlugin — stub. Auto sequence removed; use the frontend "Use portal" button
when standing on a portal. WebSocketServerPlugin handles usePortal commands and sends USEPORTAL.
MapViewerPlugin fills STATE.portals from UPDATE; no portal collection needed here.
"""

from PluginManager import plugin

PORTAL_USE_DIST = 0.25  # kept for reference; WebSocketServerPlugin uses same value


@plugin(active=True)
class EnterRealmPlugin:
    """Enter realm via the UI: stand on a portal and click 'Use portal' in the frontend."""

    def __init__(self):
        print("[EnterRealmPlugin] Loaded – use the frontend 'Use portal' button when on a portal")
