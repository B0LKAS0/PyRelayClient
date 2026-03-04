"""
VaultStatePlugin — store VAULTINFO for the GUI.
Exposes vault_by_guid so the frontend can display vault storage per account.

Behaviour:
- While the player is in the Vault map, vault data is updated on every VAULTINFO
  so the UI is always current.
- When leaving the Vault (joining any non-vault map), we take the latest live
  vault data and freeze it into vault_by_guid for the rest of the session.
- Outside the Vault, vault_by_guid is not modified again (session snapshot).
"""
from PluginManager import plugin, hook
import Constants.GameIds as GameIds

# Per-account vault data exposed to the GUI (session snapshot).
# guid -> { vault, materials, gift, potions, spoils }
vault_by_guid = {}

# Internal live vault data while in vault, updated on every VAULTINFO.
_live_vault_by_guid = {}

# Track whether a given guid is currently in the vault map.
_in_vault_by_guid = {}


@plugin(active=True)
class VaultStatePlugin:
    def __init__(self):
        print("[VaultStatePlugin] Loaded")
        pass

    @hook("mapInfo")
    def on_map_info(self, client, packet):
        """
        Track when a client enters or leaves the Vault map.
        We consider a client to be "in vault" when client.gameId == GameIds.vault.
        When transitioning from vault -> non-vault, freeze latest live data into
        vault_by_guid so it can be used for the rest of the session.
        """
        global vault_by_guid, _in_vault_by_guid
        guid = getattr(client, "guid", "") or ""
        prev_in_vault = _in_vault_by_guid.get(guid, False)
        now_in_vault = (getattr(client, "gameId", None) == GameIds.vault)
        _in_vault_by_guid[guid] = now_in_vault

        # Leaving vault: take latest live snapshot once.
        if prev_in_vault and not now_in_vault:
            live = _live_vault_by_guid.get(guid)
            if live:
                # Shallow copy is fine; values are ints.
                vault_by_guid[guid] = dict(live)
                print(f"[VaultStatePlugin] Leaving Vault; snapshot stored for guid={guid[:8]}... slots={len(live.get('vault', []))}")

        return packet

    @hook("vaultInfo")
    def on_vault_info(self, client, packet):
        """Update live vault contents by account guid; snapshot depends on map state."""
        global vault_by_guid, _live_vault_by_guid
        guid = getattr(client, "guid", "") or ""
        vault_content = list(getattr(packet, "vaultContent", []) or [])
        potions_content = list(getattr(packet, "potionContent", []) or [])
        gift_content = list(getattr(packet, "giftContent", []) or [])
        live = {
            "vault": vault_content,
            "materials": list(getattr(packet, "materialContent", []) or []),
            "gift": gift_content,
            "potions": potions_content,
            "spoils": list(getattr(packet, "spoilsContent", []) or []),
        }
        _live_vault_by_guid[guid] = live

        in_vault = _in_vault_by_guid.get(guid, False)
        print(f"[VaultStatePlugin] VAULTINFO received for guid={guid[:8]}... in_vault={in_vault} vault_slots={len(vault_content)} potions={len(potions_content)} gift={len(gift_content)}")

        # While in vault, keep GUI snapshot in sync with live data.
        if in_vault:
            vault_by_guid[guid] = dict(live)
