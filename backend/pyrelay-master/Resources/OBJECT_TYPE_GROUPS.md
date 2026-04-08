# Object Type Groups from objects.xml

This document maps all object types in `objects.xml` into logical groups, with extra detail for objects that have behavior-defining tags.

---

## Primary Grouping: Class

The main grouping is the `<Class>` element. Objects can also have child tags that refine behavior.

| Class | Count | Notable child tags |
|-------|-------|--------------------|
| Equipment | 10,710 | Item, Projectile |
| GameObject | 8,277 | Enemy, EnemyOccupySquare, FullOccupy, OccupySquare, Projectile |
| Character | 5,791 | Enemy, EnemyOccupySquare, OccupySquare, Projectile |
| Projectile | 4,065 | — |
| Skin | 1,372 | — |
| Dye | 782 | Item |
| Wall | 689 | Enemy, EnemyOccupySquare, FullOccupy, OccupySquare |
| PetSkin | 683 | — |
| Pet | 682 | Pet |
| Emote | 268 | Item |
| Title | 229 | — |
| **Portal** | **192** | DungeonPortal, IntergamePortal, NexusPortal |
| Summon | 173 | Projectile |
| Gravestone | 132 | Gravestone |
| (no Class) | 66 | Projectile |
| ConnectedWall | 51 | EnemyOccupySquare, FullOccupy, OccupySquare |
| Entrance | 38 | Entrance, Item |
| Undead | 34 | Projectile |
| Container | 32 | Container, Equipment |
| CaveWall | 27 | EnemyOccupySquare, FullOccupy, OccupySquare |
| Player | 18 | Equipment, Player |
| Beacon | 18 | — |
| DoubleWall | 13 | EnemyOccupySquare, FullOccupy, OccupySquare |
| InteractiveInfoObject | 12 | Enemy, EnemyOccupySquare, FullOccupy, OccupySquare |
| PetBehavior | 9 | — |
| PetAbility | 9 | — |
| Enchanter | 6 | — |
| YardUpgrader | 5 | OccupySquare |
| SpiderWeb | 3 | — |
| Merchant | 3 | — |
| GuildMerchant | 3 | OccupySquare |
| Enemy | 3 | Enemy |
| Sign | 2 | — |
| Stalagmite | 2 | EnemyOccupySquare, OccupySquare |
| NameChanger | 2 | — |
| ReskinVendor | 2 | — |
| PetUpgrader | 2 | EnemyOccupySquare, OccupySquare |
| MysteryBoxGround | 2 | — |
| DailyLoginRewards | 2 | — |
| QuestRewards | 2 | — |
| Blacksmith | 2 | — |
| + 20 more classes | 1 each | various |

---

## Portal Group (Class=Portal)

192 objects. Portals use child tags to define behavior:

| Tag | Count | Description | Examples |
|-----|-------|-------------|----------|
| **IntergamePortal** | 167 | Teleports between game instances (realm ↔ nexus, etc.) | Portal of Cowardice, Realm Portal, Glowing Portal |
| **DungeonPortal** | 129 | Enters a dungeon | Pirate Cave, Snake Pit, Spider Den, Forest Maze |
| **NexusPortal** | 2 | Goes to Nexus | Portal to Nexus, Nexus Portal |
| **SafeZonePortal** | 9 | Safe zones (nexus, vault, arena, guild hall) | Nexus Portal, Vault Portal, Arena Portal, Guild Hall Portal |
| **LockedPortal** | 2 | Requires key or condition | Locked Wine Cellar Portal, LH Cult Portal Locked |
| **TeleportingPortal** | 25 | In-dungeon teleport rooms | Oryxmas Teleport Room, SpecPen Return TP, etc. |
| **GuildHallPortal** | 1 | Guild Hall entrance | Guild Hall Portal |
| **ArenaPortal** | 1 | Arena entrance | Arena Portal |

Objects can have multiple tags (e.g. Nexus Portal is both NexusPortal and SafeZonePortal).

---

## Blocking Group (Collision)

Objects that block movement use these tags:

| Tag | Count | Meaning |
|-----|-------|---------|
| **OccupySquare** only | 1,094 | Occupies tile(s) |
| **FullOccupy** only | 1,922 | Full tile occupation |
| **Both** | 1,920 | Has both tags |
| **EnemyOccupySquare** | 2,236 | Enemy-specific blocking |

Classes that commonly block: Wall, CaveWall, ConnectedWall, DoubleWall, GameObject, Character, InteractiveInfoObject, Stalagmite, PetUpgrader, GuildMerchant, YardUpgrader, GuildRegister, GuildChronicle, GuildBoard.

---

## Container Group (Class=Container)

32 objects. Containers hold items and use the `<Container>` tag. Examples:

- **Loot bags**: Loot Bag 0/1/2, Soulbound Loot Bag, Material Soulbound Bag
- **Chests**: Treasure Chest, Kitchen Loot Chest
- **Special**: Gravestone (0x0502), Tutorial Loot Bag, Guill Potion Bag
- **Droppers**: MV Basic Fishing Rod Dropper, Kitchen Captain Loot, etc.

Other container-like classes: VaultContainer, VaultGiftContainer, TemporaryGiftContainer, OneWayContainer, PremiumVaultContainer, VaultForgeContainer (1 each).

---

## Projectile Group

- **Class=Projectile**: 4,065 objects (pure projectiles)
- **`<Projectile>` tag**: 4,938 objects (includes equipment/characters that shoot)
- Classes with projectiles: Equipment, GameObject, Character, Summon, Undead, (no Class)

---

## Entrance Group (Class=Entrance)

38 objects with `<Entrance>` tag. Used for dungeon/area entrances.

---

## Gravestone Group (Class=Gravestone)

132 objects with `<Gravestone>` tag. Death markers.

---

## Pet Group

- **Class=Pet**: 682 objects with `<Pet>` tag
- **Class=PetSkin**: 683 objects
- **Class=PetBehavior**: 9 objects
- **Class=PetAbility**: 9 objects

---

## Player / Equipment Group

- **Class=Player**: 18 objects with `<Player>` and `<Equipment>` tags
- **Class=Equipment**: 10,710 objects (weapons, armor, consumables, etc.)

---

## Enemy Group

- **Class=Enemy**: 3 objects with `<Enemy>` tag
- **`<Enemy>` tag**: Used across GameObject, Character, Wall, InteractiveInfoObject, Stalagmite, PetUpgrader
- **EnemyOccupySquare**: 2,236 objects (enemies that block)

---

## Beacon Group (Class=Beacon)

18 objects. Map markers / objectives.

---

## NPC / Vendor Group

- Merchant (3)
- GuildMerchant (3)
- Blacksmith (2)
- NameChanger (2)
- ReskinVendor (2)
- Enchanter (6)
- MoneyChanger, BloodRitualSwitcher, SeasonalitySwitcher, CrucibleSwitcher (1 each)

---

## Wall / Obstacle Group

| Class | Count | Blocking |
|-------|-------|----------|
| Wall | 689 | Yes |
| CaveWall | 27 | Yes |
| ConnectedWall | 51 | Yes |
| DoubleWall | 13 | Yes |
| SpiderWeb | 3 | — |
| Stalagmite | 2 | Yes |

---

## Summary: Tags That Add Behavior

| Tag | Purpose |
|-----|---------|
| IntergamePortal | Cross-instance teleport |
| DungeonPortal | Dungeon entrance |
| NexusPortal | Nexus teleport |
| SafeZonePortal | Safe zone (nexus/vault/arena/guild) |
| LockedPortal | Requires unlock |
| TeleportingPortal | In-dungeon teleport |
| OccupySquare / FullOccupy | Blocks movement |
| EnemyOccupySquare | Enemy blocks |
| Projectile | Shoots projectiles |
| Container | Holds items |
| Equipment | Equippable |
| Item | Pickup item |
| Player | Player character |
| Enemy | Enemy entity |
| Entrance | Area entrance |
| Gravestone | Death marker |
| Pet | Pet entity |
