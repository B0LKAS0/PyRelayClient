"""
Item tooltip data: parse objects.xml and equip.xml from backend Resources.
Exposes get_item_tooltip_lines(item_id) for the GUI. Call init(resources_root) before use.
"""

import os
import xml.etree.ElementTree as ET

_CACHE = {}  # item_id (int) -> dict with name, tier, slot_type, soulbound, and optional weapon fields
_INITIALIZED = False
_RESOURCES_ROOT = ""


def init(resources_root: str) -> None:
    """Load item data from Resources/objects.xml and Resources/equip.xml. Safe to call multiple times."""
    global _CACHE, _INITIALIZED, _RESOURCES_ROOT
    if _INITIALIZED and resources_root == _RESOURCES_ROOT:
        return
    _RESOURCES_ROOT = resources_root
    _CACHE = {}
    _load_objects()
    _load_equip()
    _INITIALIZED = True


def _load_objects() -> None:
    path = os.path.join(_RESOURCES_ROOT, "Resources", "objects.xml")
    if not os.path.isfile(path):
        return
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return
    for obj in root.findall(".//Object"):
        raw_type = obj.get("type")
        if not raw_type:
            continue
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
        _CACHE.setdefault(item_id, {})
        _CACHE[item_id]["name"] = (obj.get("id") or obj.findtext("DisplayId") or "?").strip()
        _CACHE[item_id]["slot_type"] = slot_type
        _CACHE[item_id]["tier"] = tier
        _CACHE[item_id]["soulbound"] = obj.find("Soulbound") is not None
        # Abilities: MP cost and cooldown (from objects.xml)
        mc = obj.findtext("MpCost")
        if mc is not None:
            try:
                _CACHE[item_id]["mp_cost"] = int(mc)
            except ValueError:
                pass
        cd = obj.findtext("CooldownMs") or obj.findtext("Cooldown")
        if cd is not None:
            try:
                _CACHE[item_id]["cooldown_ms"] = int(cd)
            except ValueError:
                pass
        # Armor: defense
        def_el = obj.findtext("Defense")
        if def_el is not None:
            try:
                _CACHE[item_id]["defense"] = int(def_el)
            except ValueError:
                pass


# Weapon slot types from Equip.py (filter equip.xml to weapons only)
_WEAPON_SLOT_TYPES = {1, 2, 3, 8, 17, 24, 25, 27}


def _load_equip() -> None:
    path = os.path.join(_RESOURCES_ROOT, "Resources", "equip.xml")
    if not os.path.isfile(path):
        return
    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except (FileNotFoundError, ET.ParseError):
        return
    for obj in list(root):
        slot_el = obj.find("SlotType")
        if slot_el is None:
            continue
        try:
            st = int(slot_el.text)
        except (ValueError, TypeError):
            continue
        if st not in _WEAPON_SLOT_TYPES:
            continue
        raw_type = obj.get("type")
        if not raw_type:
            continue
        try:
            item_id = int(raw_type, 16)
        except (ValueError, TypeError):
            continue
        _CACHE.setdefault(item_id, {})
        if "name" not in _CACHE[item_id]:
            _CACHE[item_id]["name"] = obj.get("id", "?")
        rof = obj.find("RateOfFire")
        _CACHE[item_id]["rate_of_fire"] = float(rof.text) if rof is not None and rof.text else 1.0
        num_proj = obj.find("NumProjectiles")
        _CACHE[item_id]["num_projectiles"] = int(num_proj.text) if num_proj is not None and num_proj.text else 1
        arc_gap = obj.find("ArcGap")
        _CACHE[item_id]["arc_gap"] = float(arc_gap.text) if arc_gap is not None and arc_gap.text else 11.25
        proj = obj.find("Projectile")
        if proj is not None:
            dmg = proj.find("Damage")
            if dmg is not None and dmg.text:
                try:
                    d = int(dmg.text)
                    _CACHE[item_id]["damage_min"] = _CACHE[item_id]["damage_max"] = d
                except ValueError:
                    pass
            else:
                min_d = proj.find("MinDamage")
                max_d = proj.find("MaxDamage")
                _CACHE[item_id]["damage_min"] = int(min_d.text) if min_d is not None and min_d.text else 0
                _CACHE[item_id]["damage_max"] = int(max_d.text) if max_d is not None and max_d.text else 0
            speed = proj.find("Speed")
            _CACHE[item_id]["speed"] = float(speed.text) if speed is not None and speed.text else 100.0
            lifetime = proj.find("LifetimeMS")
            _CACHE[item_id]["lifetime_ms"] = float(lifetime.text) if lifetime is not None and lifetime.text else 1000.0


def get_item_tooltip_lines(item_id: int) -> list:
    """Return a list of strings for the item tooltip. Fallback to ['Item #<id>'] if unknown."""
    if not _INITIALIZED:
        return ["Item #{}".format(item_id)]
    info = _CACHE.get(item_id)
    if not info:
        return ["Item #{}".format(item_id)]
    lines = []
    name = info.get("name", "?")
    tier = info.get("tier")
    if tier is not None:
        if tier == -1:
            lines.append("{} (UT)".format(name))
        else:
            lines.append("{} (T{})".format(name, tier))
    else:
        lines.append(name)
    if info.get("soulbound"):
        lines.append("Soulbound")
    if "mp_cost" in info:
        lines.append("MP cost: {}".format(info["mp_cost"]))
    if "cooldown_ms" in info:
        lines.append("Cooldown: {} ms".format(info["cooldown_ms"]))
    if "defense" in info:
        lines.append("Defense: {}".format(info["defense"]))
    if "damage_min" in info and "damage_max" in info:
        dmin, dmax = info["damage_min"], info["damage_max"]
        if dmin == dmax:
            lines.append("Damage: {}".format(dmin))
        else:
            lines.append("Damage: {}-{}".format(dmin, dmax))
    if "rate_of_fire" in info:
        lines.append("Fire rate: {:.1f}".format(info["rate_of_fire"]))
    if "num_projectiles" in info and info["num_projectiles"] != 1:
        lines.append("Projectiles: {}".format(info["num_projectiles"]))
    if "arc_gap" in info and info["arc_gap"] != 11.25:
        lines.append("Arc gap: {:.1f}".format(info["arc_gap"]))
    if "speed" in info:
        lines.append("Speed: {:.0f}".format(info["speed"]))
    if "lifetime_ms" in info:
        lines.append("Lifetime: {:.0f} ms".format(info["lifetime_ms"]))
    return lines
