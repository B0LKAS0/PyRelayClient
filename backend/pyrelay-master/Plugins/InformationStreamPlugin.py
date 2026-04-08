# InformationStreamPlugin.py
from PluginManager import plugin, hook
from Constants.StatTypes import StatTypes
from Models.PlayerData import PlayerData

# --- module-level public variables (other modules can import these) ---
current_player_data = None
current_guid = ""  # current client guid (for vault_by_guid lookup)
current_hp = 0
max_hp = 0
current_mp = 0
max_mp = 0
current_char_ids = []
current_char_id = -1
next_char_id = -1
max_num_chars = -1
current_char_info_by_id = {}

@plugin(active=True)
class InformationStreamPlugin:
    def __init__(self):
        # minimal: keep a container for per-object usage if you later want to expand
        self.players = {}  # Track players by objectId like famefarm

    @hook("newTick")   # preserve the exact case your PluginManager expects
    def onNewTick(self, client, packet):
        """
        Use client's own playerData like other plugins do
        """
        global current_player_data, current_guid, current_hp, max_hp, current_mp, max_mp
        global current_char_ids, current_char_id, next_char_id, max_num_chars
        global current_char_info_by_id
        
        try:
            cd = getattr(client, "charData", None)
            if cd is not None:
                current_char_ids = list(getattr(cd, "charIds", []) or [])
                current_char_id = int(getattr(cd, "currentCharId", -1))
                next_char_id = int(getattr(cd, "nextCharId", -1))
                max_num_chars = int(getattr(cd, "maxNumChars", -1))
                current_char_info_by_id = dict(getattr(cd, "charInfoById", {}) or {})
            if client.playerData:
                current_player_data = client.playerData
                new_guid = getattr(client, "guid", "") or ""
                if new_guid != current_guid:
                    cur_short = current_guid[:8] if current_guid else "None"
                    new_short = new_guid[:8] if new_guid else "None"
                    print(f"[InformationStreamPlugin] guid changed: {cur_short}... -> {new_short}...")
                current_guid = new_guid
                
                # Update global variables for other plugins to use
                current_hp = getattr(current_player_data, 'hp', 0)
                max_hp = getattr(current_player_data, 'maxHp', 0)
                current_mp = getattr(current_player_data, 'mp', 0)
                max_mp = getattr(current_player_data, 'maxMp', 0)
        except AttributeError as e:
            # playerData doesn't exist yet
            print(f"[InformationStreamPlugin] AttributeError: {e}")
            pass
        
        # Print stats to console if we have player data
        # if current_player_data:
        #     print(f"[InformationStreamPlugin] Stats - HP: {current_player_data.hp}/{current_player_data.maxHp}, MP: {current_player_data.mp}/{current_player_data.maxMp}, VIT: {current_player_data.vit}, DEF: {current_player_data.defense}, SPD: {current_player_data.spd}, ATK: {current_player_data.atk}, DEX: {current_player_data.dex}, WIS: {current_player_data.wis}, Name: {current_player_data.name}")
        # else:
        #     print("[InformationStreamPlugin] No player data available")