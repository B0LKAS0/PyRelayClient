import Networking.PacketHelper as PacketHelper
from PluginManager import plugin, hook


@plugin(active=True)
class TeleportPlugin:
    """Teleport to a named player via private message.

    Controls (private message to the running character):
      - teleport <playername>   — teleport to that player
    """

    def __init__(self):
        # {client.guid: {playerName_lower: objectId}}
        self.player_ids: dict[str, dict[str, int]] = {}
        print("[TeleportPlugin] Loaded")

    # ------------------------------------------------------------------ helpers

    def _ids(self, client) -> dict[str, int]:
        if client.guid not in self.player_ids:
            self.player_ids[client.guid] = {}
        return self.player_ids[client.guid]

    # ------------------------------------------------------------------ hooks

    @hook("mapInfo")
    def onMapInfo(self, client, packet):
        self.player_ids[client.guid] = {}

    @hook("update")
    def onUpdate(self, client, packet):
        ids = self._ids(client)
        for obj in getattr(packet, "newObjs", []):
            if obj.status.objectId == client.objectId:
                continue
            name = self._extract_name(obj.status.stats)
            if name:
                ids[name.lower()] = obj.status.objectId

        for oid in getattr(packet, "drops", []):
            # Remove stale entries by objectId
            stale = [k for k, v in ids.items() if v == oid]
            for k in stale:
                del ids[k]

    @hook("text")
    def onText(self, client, packet):
        if packet.recipient != client.playerData.name:
            return

        msg = packet.text.strip()
        lower = msg.lower()

        if not lower.startswith("teleport "):
            return

        name = msg[9:].strip()
        if not name:
            return

        ids = self._ids(client)
        oid = ids.get(name.lower())
        if oid is None:
            print(f"[{client.alias}] TeleportPlugin: '{name}' not found in current map")
            return

        teleport_packet = PacketHelper.createPacket("TELEPORT")
        teleport_packet.objectId = oid
        teleport_packet.playerName = name
        client.send(teleport_packet)
        print(f"[{client.alias}] Teleporting to '{name}' (objectId={oid})")

    # ------------------------------------------------------------------ util

    @staticmethod
    def _extract_name(stats) -> str | None:
        """Return the player name from a stats list (statType 31), or None."""
        for stat in stats:
            if stat.statType == 31:  # NAME_STAT
                return getattr(stat, "statValue", None) or getattr(stat, "stringStatValue", None)
        return None
