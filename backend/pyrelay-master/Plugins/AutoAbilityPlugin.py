"""
Plugins/AutoAbilityPlugin.py

Automatically fires the player's ability (inventory slot 1) every tick while
enabled.  Mirrors the key logic from the obfuscated C# AutoAbility reference.

Toggle
------
  /aa           — toggle on/off (chat message is suppressed)

The plugin prints a confirmation notification via the game chat system when
toggled.

Trigger
-------
The C# reference fires via a fake-ping/pong loop at ~100 ms.  Here we use
the newTick hook instead (fires every ~200 ms), which is simpler and avoids
touching the ping/pong pipeline.

Conditions checked before firing (matching C# logic)
------------------------------------------------------
  • Not a safe map (Nexus, Vault, Guild Halls, etc.)
  • playerData available and pos known
  • Ability slot (inv[1]) is not empty (-1)
  • Player is not Stunned / Paused / Petrified
  • Player is not Quiet / Silenced  (ability is suppressed)
  • Current MP >= ability MP cost (looked up from objects.xml at startup)
  • At least 500 ms since the last successful use

Packet sent
-----------
  USEITEM { slotObject(objectId, slotId=1, objectType=inv[1]),
            time, pos, useType=1 }

onPlayerText hook (suppresses /aa from being sent to the server)
----------------------------------------------------------------
  /aa  — toggle

onUseItem hook
--------------
If the player manually fires the ability while AutoAbility is enabled,
the last-use timestamp is updated so the 500 ms cooldown is respected.
"""

import xml.etree.ElementTree as ET

from PluginManager import plugin, hook
from Networking.PacketHelper import createPacket
from Data.SlotObjectData import SlotObjectData
from Constants import StatusEffects

# ── Configuration ─────────────────────────────────────────────────────────────

# Minimum ms between auto-uses (matches C# 500 ms cooldown).
USE_COOLDOWN_MS = 500

# Path to objects.xml — used to look up ability MP costs at startup.
OBJECTS_PATH = "Resources/objects.xml"

# Maps where the plugin should never fire.
SAFE_MAPS = {
    "Nexus",
    "Vault",
    "Guild Hall",
    "Guild Hall 2",
    "Guild Hall 3",
    "Guild Hall 4",
    "Guild Hall 5",
    "Cloth Bazaar",
    "Nexus Explanation",
    "Vault Explanation",
    "Guild Explanation",
    "Daily Quest Room",
    "Daily Login Room",
    "Pet Yard",
    "Pet Yard 2",
    "Pet Yard 3",
    "Pet Yard 4",
    "Pet Yard 5",
}

# Conditions that block ability use (Quiet, Silenced).
_ABILITY_BLOCK = (StatusEffects.QUIET, StatusEffects.SILENCED)

# Conditions that block all actions (Stunned, Paused, Petrified).
_ACTION_BLOCK = (StatusEffects.STUNNED, StatusEffects.PAUSED, StatusEffects.PETRIFIED)


# ── MP cost lookup ─────────────────────────────────────────────────────────────

def _load_mp_costs(path: str = OBJECTS_PATH) -> dict[int, int]:
    """
    Returns {item_type_int: mp_cost_int} for every ability in objects.xml.
    Falls back to an empty dict if the file is missing or malformed.
    """
    costs: dict[int, int] = {}
    try:
        root = ET.parse(path).getroot()
    except Exception as exc:
        print(f"[AutoAbility] WARNING: could not parse {path}: {exc}")
        return costs

    for obj in root.findall("Object"):
        raw_type = obj.get("type")
        try:
            obj_type = int(raw_type, 16)
        except (ValueError, TypeError):
            continue

        mc = obj.findtext("MpCost")
        if mc is None:
            continue
        try:
            costs[obj_type] = int(mc)
        except ValueError:
            pass

    print(f"[AutoAbility] Loaded {len(costs)} MP cost entries from {path}")
    return costs


_MP_COSTS: dict[int, int] = _load_mp_costs()


# ── Plugin ─────────────────────────────────────────────────────────────────────

@plugin(active=True)
class AutoAbilityPlugin:
    """
    Fires the ability slot every newTick while enabled, respecting all
    conditions from the C# reference.
    """

    def __init__(self):
        self._enabled: bool    = False
        self._safe_map: bool   = True    # start conservative; set by mapInfo
        self._last_use_ms: int = 0       # time of last successful auto-use

    # ── helpers ──────────────────────────────────────────────────────────────

    def _notify(self, client, message: str) -> None:
        """Send an in-game chat notification attributed to 'AutoAbility'."""
        try:
            client.sendChatNotification("AutoAbility", message)
        except AttributeError:
            print(f"[AutoAbility] {message}")

    def _can_use_ability(self, client) -> bool:
        """
        Returns True if all preconditions are met for firing the ability.
        Mirrors the C# OnPong / _w523XOeezIrQZ8eMr8WGCIMyQ8N guard chain.
        """
        if self._safe_map:
            return False

        pd = client.playerData
        if pd is None or client.pos is None:
            return False

        # Ability slot must be occupied
        ability_item = pd.inv[1] if len(pd.inv) > 1 else -1
        if ability_item == -1:
            return False

        # Action-blocking conditions
        if client.hasEffect(*_ACTION_BLOCK):
            return False

        # Ability-blocking conditions
        if client.hasEffect(*_ABILITY_BLOCK):
            return False

        # MP check — skip if cost is unknown (let server decide)
        mp_cost = _MP_COSTS.get(ability_item)
        if mp_cost is not None:
            current_mp = getattr(pd, "mp", None)
            if current_mp is not None and current_mp < mp_cost:
                return False

        # 500 ms cooldown
        if client.getTime() - self._last_use_ms < USE_COOLDOWN_MS:
            return False

        return True

    def _fire_ability(self, client) -> None:
        """
        Builds and sends a USEITEM packet for ability slot 1.
        Matches C# _bgSVetCGPR3zNWnEkr4cuYlGGJg:
          slotId=1, objectId=player objectId, objectType=inv[1],
          time=now, pos=playerPos, useType=1
        """
        pd   = client.playerData
        now  = client.getTime()
        pos  = client.pos

        ability_item = pd.inv[1]

        p = createPacket("USEITEM")
        p.slotObject = SlotObjectData(client.objectId, 1, ability_item)
        p.time       = now
        p.pos        = pos.clone()
        p.useType    = 1

        client.send(p)
        self._last_use_ms = now

    # ── Packet hooks ──────────────────────────────────────────────────────────

    @hook("mapInfo")
    def on_map_info(self, client, packet):
        self._safe_map = packet.name in SAFE_MAPS
        self._last_use_ms = 0

    @hook("newTick")
    def on_new_tick(self, client, packet):
        if not self._enabled:
            return
        if self._can_use_ability(client):
            self._fire_ability(client)

    @hook("playerText")
    def on_player_text(self, client, packet):
        msg = (packet.text or "").strip().lower()
        if msg != "/aa":
            return

        # Suppress the message — don't send it to the server
        packet.send = False

        self._enabled = not self._enabled
        status = "Enabled" if self._enabled else "Disabled"
        self._notify(client, status)
        if self._enabled:
            print("AutoAbility Enabled")
        else:
            print(f"[AutoAbility:{client.alias}] {status}")

    @hook("useItem")
    def on_use_item(self, client, packet):
        """
        Track manual ability uses so the cooldown stays accurate.
        Also matches C# OnUseItem: if player manually fires while AA is on
        and within cooldown, suppress the duplicate (server would reject it
        anyway) and warn the player.
        """
        slot = getattr(packet.slotObject, "slotId", None)
        if slot != 1:
            return

        now = client.getTime()

        if self._enabled and (now - self._last_use_ms < USE_COOLDOWN_MS):
            packet.send = False
            self._notify(client, "Ability is on cooldown!")
            return

        # Update timestamp so AA respects the manual use cooldown
        self._last_use_ms = now
