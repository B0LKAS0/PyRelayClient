"""
Plugins/AutoLootPlugin.py

Upgrade-based auto-loot with walk-to-bag and robust stat parsing.

Fix (vs previous version)
--------------------------
The previous version was DCing after sending INVSWAP. The root cause:

  1. Missing tickId — 2026 Exalt requires INVSWAP to carry the last received
     tickId. Without it the server rejects the packet and disconnects the client.
     Fixed by setting  p.tickId = client.lastTickId  (same as CLIControllerPlugin).

  2. Using client.sockMan.sendPacket() instead of client.send() — swapped to
     client.send() which is the validated path used by CLIControllerPlugin.

  3. SlotObjectData now built with the 3-arg constructor  SlotObjectData(oid, slot, type)
     instead of setting fields manually, matching CLIControllerPlugin exactly.

Upgrade logic
-------------
  Slot 0 - Weapon   inv[0]  (SlotTypes: 1,2,3,8,11,17,24,25,27)
  Slot 1 - Ability  inv[1]  (SlotTypes: 4,5,12,13,15,16,18-23,28-30)
  Slot 2 - Armor    inv[2]  (SlotTypes: 6,7,14)
  Slot 3 - Ring     inv[3]  (SlotType:  9)

An item is picked up when its tier strictly exceeds the equipped tier.
UTs beat everything (tier=999). Consumables (pots, stat-ups) go to the
first free backpack slot. All else is ignored.

Controls (private message to your character)
--------------------------------------------
  autoloot on / off / (no arg = toggle)
"""

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Optional

from PluginManager import plugin, hook
from Networking.PacketHelper import createPacket
from Data.SlotObjectData import SlotObjectData
from Data.WorldPosData import WorldPosData
from Constants.StatTypes import StatTypes

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

OBJECTS_PATH = "Resources/objects.xml"

BAG_TYPES: frozenset = frozenset({
    1280, 1281, 1283, 1286, 1287, 1288, 1289, 1291, 1292,
    1294, 1295, 1296, 1708, 1709, 1710, 1722, 1723, 1724,
    1725, 1726, 1727, 1728, 8239,
})

WEAPON_SLOT_TYPES: frozenset = frozenset({1, 2, 3, 8, 17, 24})
ABILITY_SLOT_TYPES: frozenset = frozenset({4, 5, 11, 12, 13, 15, 16, 18, 19, 20, 21, 22, 23, 25, 27, 28, 29, 30})
ARMOR_SLOT_TYPES:   frozenset = frozenset({6, 7, 14})
RING_SLOT_TYPES:    frozenset = frozenset({9})

SLOT_TYPE_TO_EQUIP_IDX: dict = {}
for _st in WEAPON_SLOT_TYPES:  SLOT_TYPE_TO_EQUIP_IDX[_st] = 0
for _st in ABILITY_SLOT_TYPES: SLOT_TYPE_TO_EQUIP_IDX[_st] = 1
for _st in ARMOR_SLOT_TYPES:   SLOT_TYPE_TO_EQUIP_IDX[_st] = 2
for _st in RING_SLOT_TYPES:    SLOT_TYPE_TO_EQUIP_IDX[_st] = 3

GEAR_SLOT_TYPES: frozenset = frozenset(SLOT_TYPE_TO_EQUIP_IDX.keys())

UT_TIER = 999

HP_POT_IDS:        frozenset = frozenset({2594, 2736})
MP_POT_IDS:        frozenset = frozenset({2595, 2781})
LIFE_MANA_POT_IDS: frozenset = frozenset({2793, 2794, 5471, 5472})
STAT_POT_IDS:      frozenset = frozenset({
    2591, 2592, 2593, 2612, 2613, 2636, 2793, 2794,
    5465, 5466, 5467, 5468, 5469, 5470, 5471, 5472,
})

MAX_PICKUP_RANGE   = 1.5    # tiles — must be within this to send INVSWAP
PICKUP_INTERVAL_MS = 200    # ms between successive INVSWAP packets

BAG_STAT_MIN = StatTypes.INVENTORY0STAT   # 8
BAG_STAT_MAX = StatTypes.INVENTORY7STAT   # 15


# ---------------------------------------------------------------------------
# Item database
# ---------------------------------------------------------------------------

@dataclass
class ItemInfo:
    item_id:   int
    name:      str
    slot_type: int
    tier:      Optional[int]
    soulbound: bool

    @property
    def effective_tier(self) -> Optional[int]:
        if self.tier == -1:
            return UT_TIER
        return self.tier


def _load_items(path: str = OBJECTS_PATH) -> dict:
    items = {}
    try:
        tree = ET.parse(path)
    except (FileNotFoundError, ET.ParseError) as exc:
        print(f"[AutoLoot] WARNING: could not parse {path}: {exc}")
        return items

    for obj in tree.getroot().findall("Object"):
        raw_type = obj.get("type", "0x0")
        try:
            item_id = int(raw_type, 16)
        except (ValueError, TypeError):
            continue

        st_raw = obj.findtext("SlotType")
        if st_raw is None:
            continue
        try:
            slot_type = int(st_raw)
        except ValueError:
            continue

        tier_raw = obj.findtext("Tier")
        if tier_raw == "UT":
            tier = -1
        elif tier_raw is not None and tier_raw.lstrip("-").isdigit():
            tier = int(tier_raw)
        else:
            tier = None

        items[item_id] = ItemInfo(
            item_id=item_id,
            name=obj.get("id", "?"),
            slot_type=slot_type,
            tier=tier,
            soulbound=obj.find("Soulbound") is not None,
        )

    print(f"[AutoLoot] Loaded {len(items)} item definitions")
    return items


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

@dataclass
class LootConfig:
    always_upgrade_ut:   bool = False
    loot_hp_pots:        bool = True
    loot_mp_pots:        bool = True
    loot_life_mana_pots: bool = True
    loot_stat_pots:      bool = True
    whitelist: set = field(default_factory=set)
    blacklist: set = field(default_factory=set)


# ---------------------------------------------------------------------------
# Bag state
# ---------------------------------------------------------------------------

BAG_SCAN_MAX       = 10   # give up on empty bag after this many newTick scans
BAG_SCAN_MIN_TICKS =  3   # don't start counting until bag has existed this many ticks

@dataclass
class BagState:
    object_id:   int
    object_type: int
    x:    float
    y:    float
    contents:     dict  = field(default_factory=dict)   # {slot_idx(0-7): item_id}
    scan_attempts: int  = 0   # newTick passes tried while contents still empty
    tick_age:      int  = 0   # total newTick passes since this bag was registered


# ---------------------------------------------------------------------------
# Pending pickup action
# ---------------------------------------------------------------------------

ARRIVAL_TICKS_REQUIRED = 3   # consecutive ticks within range before INVSWAP

@dataclass
class PickupAction:
    bag_oid:   int
    bag_slot:  int
    item_id:   int
    equip_idx: Optional[int]   # None=consumable (free inv slot), 0-3=equip slot
    old_item_id:  int = -1
    arrival_ticks: int = 0     # consecutive ticks confirmed within pickup range


# ---------------------------------------------------------------------------
# Plugin
# ---------------------------------------------------------------------------

@plugin(active=True)
class AutoLootPlugin:

    def __init__(self):
        self._items  = _load_items()
        self.config  = LootConfig()
        self._enabled: dict = {}

        self._bags:         dict = {}   # {oid: BagState}
        self._action_queue: list = []   # [PickupAction]
        self._last_send_ms: int  = 0
        self._debug_bags:   set  = set()

        print("[AutoLoot] Loaded (tickId fix applied)")

    # -----------------------------------------------------------------------
    # Enabled toggle
    # -----------------------------------------------------------------------

    def _is_enabled(self, client) -> bool:
        return self._enabled.get(client.guid, True)

    def _set_enabled(self, client, val: bool):
        self._enabled[client.guid] = val

    # -----------------------------------------------------------------------
    # Stat parsing
    # -----------------------------------------------------------------------

    @staticmethod
    def _parse_bag_stats(stats) -> dict:
        contents = {}
        for stat in stats:
            st = stat.statType
            if BAG_STAT_MIN <= st <= BAG_STAT_MAX:
                val = stat.statValue
                if val not in (-1, 0):
                    contents[st - BAG_STAT_MIN] = val
        return contents

    @staticmethod
    def _dump_bag_stats(oid: int, obj_type: int, stats):
        print(f"[AutoLoot][DEBUG] Bag oid={oid} type=0x{obj_type:04X} "
              f"stats ({len(stats)} total):")
        if not stats:
            print("  (no stats)")
            return
        for stat in stats:
            sv = getattr(stat, "strStatValue", "")
            print(f"  statType={stat.statType:3d}  statValue={stat.statValue}  strValue={sv!r}")

    # -----------------------------------------------------------------------
    # Tier helpers
    # -----------------------------------------------------------------------

    def _equipped_tier(self, client, equip_idx: int):
        item_id = client.playerData.inv[equip_idx]
        if item_id == -1:
            return None
        info = self._items.get(item_id)
        return info.effective_tier if info else None

    def _is_upgrade(self, client, info: ItemInfo) -> bool:
        equip_idx = SLOT_TYPE_TO_EQUIP_IDX.get(info.slot_type)
        if equip_idx is None:
            return False
        new_tier = info.effective_tier
        if new_tier is None:
            return False

        # Slot-type compatibility: if something is equipped, the candidate must
        # match its slot_type exactly (e.g. staff-only for Wizard, sword-only for
        # Knight).  If the slot is empty we have no reference and allow anything
        # in that equip category (fallback to original behaviour).
        equipped_id = client.playerData.inv[equip_idx]
        if equipped_id not in (-1, 0):
            equipped_info = self._items.get(equipped_id)
            if equipped_info is not None and equipped_info.slot_type != info.slot_type:
                return False

        equipped_tier = self._equipped_tier(client, equip_idx)
        if equipped_tier is None:
            return True
        if equipped_tier == UT_TIER and new_tier == UT_TIER:
            return self.config.always_upgrade_ut
        return new_tier > equipped_tier

    def _is_consumable_wanted(self, item_id: int) -> bool:
        cfg = self.config
        if item_id in HP_POT_IDS:        return cfg.loot_hp_pots
        if item_id in MP_POT_IDS:        return cfg.loot_mp_pots
        if item_id in LIFE_MANA_POT_IDS: return cfg.loot_life_mana_pots
        if item_id in STAT_POT_IDS:      return cfg.loot_stat_pots
        return False

    # -----------------------------------------------------------------------
    # Inventory helpers
    # -----------------------------------------------------------------------

    def _first_free_inv_slot(self, client):
        inv = client.playerData.inv
        for i in range(4, 12):
            if inv[i] == -1:
                return i
        if client.playerData.hasBackpack:
            for i in range(12, 20):
                if inv[i] == -1:
                    return i
        return None

    def _item_label(self, item_id: int) -> str:
        if item_id == -1:
            return "empty"
        info = self._items.get(item_id)
        if info is None:
            return f"0x{item_id:04X}"
        tier_str = "UT" if info.tier == -1 else (f"T{info.tier}" if info.tier is not None else "")
        return f"{info.name} {tier_str}".strip()

    # -----------------------------------------------------------------------
    # INVSWAP helper — matches CLIControllerPlugin exactly
    # -----------------------------------------------------------------------

    def _send_invswap(self, client, src_oid, src_slot, src_type,
                      dst_oid, dst_slot, dst_type):
        """
        Build and send an INVSWAP packet.

        Key requirements (from CLIControllerPlugin):
          - p.time    = client.getTime()
          - p.tickId  = client.lastTickId   <-- this was the DC bug
          - p.pos     = client.pos (never None; falls back to WorldPosData())
          - SlotObjectData built with 3-arg constructor (oid, slot, itemType)
          - sent via client.send(), not client.sockMan.sendPacket()
        """
        p = createPacket("INVSWAP")
        p.time   = client.getTime()
        p.tickId = getattr(client, "lastTickId", 0)

        pos = getattr(client, "pos", None)
        p.pos = pos if pos is not None else WorldPosData()

        p.slotObject1 = SlotObjectData(src_oid, src_slot, src_type)
        p.slotObject2 = SlotObjectData(dst_oid, dst_slot, dst_type)

        client.send(p)

    # -----------------------------------------------------------------------
    # Queue management
    # -----------------------------------------------------------------------

    def _enqueue_bag(self, client, bag: BagState) -> None:
        if not bag.contents:
            return

        # Build a set of (bag_oid, bag_slot, item_id) already queued so we
        # never add the same pickup twice even across multiple tick retries.
        already_queued = {
            (a.bag_oid, a.bag_slot, a.item_id) for a in self._action_queue
        }

        for slot_idx, item_id in bag.contents.items():
            if item_id in self.config.blacklist:
                continue
            if (bag.object_id, slot_idx, item_id) in already_queued:
                continue

            info = self._items.get(item_id)

            if item_id in self.config.whitelist:
                self._action_queue.append(PickupAction(
                    bag_oid=bag.object_id, bag_slot=slot_idx,
                    item_id=item_id, equip_idx=None))
                print(f"[AutoLoot] Queued (whitelist) {self._item_label(item_id)}")
                continue

            if self._is_consumable_wanted(item_id):
                self._action_queue.append(PickupAction(
                    bag_oid=bag.object_id, bag_slot=slot_idx,
                    item_id=item_id, equip_idx=None))
                print(f"[AutoLoot] Queued (consumable) {self._item_label(item_id)}")
                continue

            if info is not None and info.slot_type in GEAR_SLOT_TYPES:
                if self._is_upgrade(client, info):
                    equip_idx = SLOT_TYPE_TO_EQUIP_IDX[info.slot_type]
                    old_item  = client.playerData.inv[equip_idx]
                    self._action_queue.append(PickupAction(
                        bag_oid=bag.object_id, bag_slot=slot_idx,
                        item_id=item_id, equip_idx=equip_idx,
                        old_item_id=old_item))
                    print(f"[AutoLoot] Queued {self._item_label(item_id)} "
                          f"-> equip[{equip_idx}] (replacing {self._item_label(old_item)}) "
                          f"at ({bag.x:.1f},{bag.y:.1f})")

    def _nearest_queued_bag(self, client):
        if client.pos is None:
            return None
        best_dist = float("inf")
        best_bag  = None
        for action in self._action_queue:
            bag = self._bags.get(action.bag_oid)
            if bag is None:
                continue
            dist = math.hypot(bag.x - client.pos.x, bag.y - client.pos.y)
            if dist < best_dist:
                best_dist = dist
                best_bag  = bag
        return best_bag

    def _walk_if_needed(self, client) -> bool:
        bag = self._nearest_queued_bag(client)
        if bag is None or client.pos is None:
            return False

        dist = math.hypot(bag.x - client.pos.x, bag.y - client.pos.y)
        if dist <= MAX_PICKUP_RANGE:
            return False

        target = WorldPosData(bag.x, bag.y)
        if not client.nextPos or math.hypot(
                client.nextPos[-1].x - bag.x,
                client.nextPos[-1].y - bag.y) > 0.5:
            client.nextPos = [target]
            print(f"[AutoLoot] Walking to bag #{bag.object_id} "
                  f"at ({bag.x:.1f},{bag.y:.1f}) dist={dist:.1f}")
        return True

    # -----------------------------------------------------------------------
    # Queue drain — single INVSWAP: bag slot directly to equip/inv slot
    # -----------------------------------------------------------------------

    def _drain_queue(self, client) -> None:
        now = client.getTime()
        if now - self._last_send_ms < PICKUP_INTERVAL_MS:
            return
        if not self._action_queue:
            return

        action = self._action_queue[0]

        bag = self._bags.get(action.bag_oid)
        if bag is None:
            self._action_queue.pop(0)
            return

        if bag.contents.get(action.bag_slot) != action.item_id:
            self._action_queue.pop(0)
            return

        if client.pos is None:
            return

        dist = math.hypot(bag.x - client.pos.x, bag.y - client.pos.y)
        if dist > MAX_PICKUP_RANGE:
            action.arrival_ticks = 0
            return

        # Require N consecutive ticks within range before sending
        action.arrival_ticks += 1
        if action.arrival_ticks < ARRIVAL_TICKS_REQUIRED:
            print(f"[AutoLoot] At bag #{action.bag_oid} "
                  f"(dist={dist:.2f}) arrival tick "
                  f"{action.arrival_ticks}/{ARRIVAL_TICKS_REQUIRED}")
            return

        # Verify we are actually at this specific bag's position before sending
        if math.hypot(bag.x - client.pos.x, bag.y - client.pos.y) > MAX_PICKUP_RANGE:
            # We walked to the wrong spot or the bag moved — reset and re-walk
            action.arrival_ticks = 0
            return

        # Determine destination slot
        if action.equip_idx is not None:
            # Re-validate upgrade in case gear changed while walking
            info = self._items.get(action.item_id)
            if info is None or not self._is_upgrade(client, info):
                self._action_queue.pop(0)
                return
            action.old_item_id = client.playerData.inv[action.equip_idx]
            dst_slot  = action.equip_idx
            dst_type  = action.old_item_id
        else:
            # Consumable — pick into first free inventory slot
            dst_slot = self._first_free_inv_slot(client)
            if dst_slot is None:
                print("[AutoLoot] Inventory full — skipping")
                self._action_queue.pop(0)
                return
            dst_type = client.playerData.inv[dst_slot]  # should be -1

        self._send_invswap(
            client,
            src_oid=bag.object_id,  src_slot=action.bag_slot, src_type=action.item_id,
            dst_oid=client.objectId, dst_slot=dst_slot,        dst_type=dst_type,
        )

        bag.contents[action.bag_slot]      = -1
        client.playerData.inv[dst_slot]    = action.item_id
        self._last_send_ms                 = now

        label = (f"-> equip[{dst_slot}] (replaced {self._item_label(action.old_item_id)})"
                 if action.equip_idx is not None else f"-> inv[{dst_slot}]")
        print(f"[AutoLoot] PICKUP {self._item_label(action.item_id)} {label}")
        self._action_queue.pop(0)

    # -----------------------------------------------------------------------
    # Packet hooks
    # -----------------------------------------------------------------------

    @hook("update")
    def on_update(self, client, packet):
        if not self._is_enabled(client):
            return

        for obj in packet.newObjs:
            if obj.objectType not in BAG_TYPES:
                continue

            oid = obj.status.objectId

            if oid not in self._debug_bags:
                self._debug_bags.add(oid)
                self._dump_bag_stats(oid, obj.objectType, obj.status.stats)

            contents = self._parse_bag_stats(obj.status.stats)

            bag = BagState(
                object_id=oid,
                object_type=obj.objectType,
                x=obj.status.pos.x,
                y=obj.status.pos.y,
                contents=contents,
            )
            self._bags[oid] = bag

            if contents:
                self._enqueue_bag(client, bag)
            else:
                print(f"[AutoLoot] Bag #{oid} type=0x{obj.objectType:04X} — no contents yet, will retry")

        for oid in packet.drops:
            self._bags.pop(oid, None)
            self._debug_bags.discard(oid)
            self._action_queue = [
                a for a in self._action_queue
                if a.bag_oid != oid
            ]

    @hook("newTick")
    def on_new_tick(self, client, packet):
        if not self._is_enabled(client):
            return

        # Refresh bag positions and late-arriving contents
        for status in packet.statuses:
            bag = self._bags.get(status.objectId)
            if bag is None:
                continue
            bag.x = status.pos.x
            bag.y = status.pos.y
            new_contents = self._parse_bag_stats(status.stats)
            if new_contents:
                bag.contents.update(new_contents)
                bag.scan_attempts = 0   # contents arrived — stop counting against budget

        # Re-scan bags every tick. Give empty bags time to receive contents before
        # counting against their scan budget (server sometimes sends contents late).
        for bag in self._bags.values():
            bag.tick_age += 1
            if not bag.contents:
                if bag.tick_age >= BAG_SCAN_MIN_TICKS:
                    bag.scan_attempts += 1
                if bag.scan_attempts >= BAG_SCAN_MAX:
                    continue   # gave up — bag never had contents
            self._enqueue_bag(client, bag)

        if not self._walk_if_needed(client):
            self._drain_queue(client)

    @hook("mapInfo")
    def on_map_info(self, client, packet):
        self._bags.clear()
        self._action_queue.clear()
        self._debug_bags.clear()

    @hook("text")
    def on_text(self, client, packet):
        if packet.recipient != client.playerData.name:
            return
        msg = packet.text.strip().lower()
        if msg == "autoloot on":
            self._set_enabled(client, True)
            print(f"[AutoLoot:{client.alias}] Enabled")
        elif msg == "autoloot off":
            self._set_enabled(client, False)
            print(f"[AutoLoot:{client.alias}] Disabled")
        elif msg == "autoloot":
            new_state = not self._is_enabled(client)
            self._set_enabled(client, new_state)
            print(f"[AutoLoot:{client.alias}] {'Enabled' if new_state else 'Disabled'}")
