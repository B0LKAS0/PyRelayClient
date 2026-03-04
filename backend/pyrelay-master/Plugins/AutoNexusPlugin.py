"""
AutoNexusPlugin.py

Predictive auto-nexus: maintains its own running HP counter updated by every
damage and healing source so it can react before the server's newTick confirms
the damage.

Damage sources handled:
  playerHit    – projectile hit, damage calc applied
  aoe          – area-of-effect, damage calc applied
  groundDamage – tile damage
  notification – server-side heal (green +N floatie)
  newTick      – stat sync + regen simulation

Safe maps (Nexus, Vault, Guild Hall, etc.) disable the plugin entirely.
Ocean Trench halves the regen rate (breath mechanic).

Chat commands (suppressed from server):
  /an <5-100>   – set nexus threshold %
  /reset        – re-sync predictedHp from server HP
"""

import re
from dataclasses import dataclass

from Constants import GameIds, StatusEffects
from PluginManager import plugin, hook


# ── config ────────────────────────────────────────────────────────────────────
NEXUS_HP_THRESHOLD_PCT  = 33    # % of maxHp at which we nexus
RESUME_HP_THRESHOLD     = 1.00  # fraction of maxHp required to re-arm after nexus
NEXUS_COOLDOWN_TICKS    = 10    # ticks to wait for map transition before walking

HEAL_SPOT_X = 159.0
HEAL_SPOT_Y = 108.0
# ─────────────────────────────────────────────────────────────────────────────

SAFE_MAPS: frozenset = frozenset({
    "Nexus", "Vault",
    "Guild Hall", "Guild Hall 2", "Guild Hall 3", "Guild Hall 4", "Guild Hall 5",
    "Cloth Bazaar",
    "Nexus Explanation", "Vault Explanation", "Guild Explanation",
    "Daily Quest Room", "Daily Login Room",
    "Pet Yard", "Pet Yard 2", "Pet Yard 3", "Pet Yard 4", "Pet Yard 5",
})

# Minimum real damage (10 % of raw, floor before defense)
_MIN_DAMAGE_MULT = 0.10
# Flat damage added when player is Exposed
_EXPOSED_BONUS   = 20
# Armor multipliers
_ARMORED_DEF_MULT  = 1.5
_WEAK_DEF_MULT     = 0.9   # Armor Broken: defense treated as 0 (handled below)
# Regen base: 2 * (1 + 0.12 * VIT) HP/sec
_REGEN_BASE        = 2.0
_REGEN_VIT_SCALE   = 0.12
_BLEEDING_DRAIN    = 20.0  # HP/sec lost when bleeding
_HEALING_BONUS     = 20.0  # extra HP/sec when Healing buff active


@dataclass
class _Session:
    """Per-client mutable state."""
    predictedHp:    float = 0.0   # our shadow HP counter
    regenAccum:     float = 0.0   # fractional regen accumulator (carries sub-integer)
    nexusThreshPct: int   = NEXUS_HP_THRESHOLD_PCT

    # State machine
    nexusing:    bool = False
    cooldown:    int  = 0
    inCooldown:  bool = False     # True while waiting for full HP in nexus

    # Map context
    isSafeMap:      bool = False
    isOceanTrench:  bool = False

    # Track incoming heal from notification before newTick applies it
    pendingHeal: int = 0


def _calc_damage(raw: int, defense: int, armor_broken: bool,
                 armored: bool, exposed: bool) -> int:
    """Apply ROTMG damage formula."""
    eff_def = defense
    if armor_broken:
        eff_def = 0
    elif armored:
        eff_def = int(eff_def * _ARMORED_DEF_MULT)
    if exposed:
        raw += _EXPOSED_BONUS
    min_dmg = max(1, int(raw * _MIN_DAMAGE_MULT))
    dmg = max(min_dmg, raw - eff_def)
    return dmg


@plugin(active=True)
class AutoNexusPlugin:
    """
    Predictive auto-nexus.  Tracks HP in real-time across all damage/heal
    sources and nexuses (optionally drinking pots first) before the server
    tick confirms the damage.
    """

    def __init__(self):
        self._sessions: dict[str, _Session] = {}
        print(f"[AutoNexus] Loaded  threshold={NEXUS_HP_THRESHOLD_PCT}%")

    # ── helpers ───────────────────────────────────────────────────────────────

    def _sess(self, client) -> _Session:
        if client.guid not in self._sessions:
            self._sessions[client.guid] = _Session()
        return self._sessions[client.guid]

    def _pd(self, client):
        """PlayerData or None; avoids repeated getattr."""
        return getattr(client, "playerData", None)

    def _nexus_threshold(self, client, sess: _Session) -> int:
        """Absolute HP value at which we nexus."""
        pd = self._pd(client)
        max_hp = getattr(pd, "maxHp", 0) or 1
        return max(1, int(sess.nexusThreshPct * 0.01 * max_hp))

    def _do_damage(self, client, sess: _Session, amount: int, source: str):
        """Subtract damage from predictedHp and check nexus/drink thresholds."""
        if sess.isSafeMap or sess.nexusing:
            return
        pd = self._pd(client)
        if not pd:
            return
        sess.predictedHp -= amount
        max_hp = max(getattr(pd, "maxHp", 0), 1)
        pct = int(sess.predictedHp * 100 / max_hp)
        print(f"[AutoNexus:{client.alias}] -{amount} from {source}  "
              f"predicted={int(sess.predictedHp)} ({pct}%)")
        if self._should_nexus(client, sess):
            self._do_nexus(client, sess)

    def _do_heal(self, client, sess: _Session, amount: int, source: str):
        """Add healing to predictedHp, capped at maxHp."""
        pd = self._pd(client)
        max_hp = float(getattr(pd, "maxHp", 0) or 1)
        sess.predictedHp = min(sess.predictedHp + amount, max_hp)

    def _should_nexus(self, client, sess: _Session) -> bool:
        if sess.isSafeMap or sess.nexusing:
            return False
        pd = self._pd(client)
        if not pd:
            return False
        thresh = self._nexus_threshold(client, sess)
        return (sess.predictedHp < thresh or getattr(pd, "hp", 0) < thresh)

    def _do_nexus(self, client, sess: _Session):
        pd = self._pd(client)
        max_hp = max(getattr(pd, "maxHp", 0), 1)
        thresh = self._nexus_threshold(client, sess)
        pct = int(sess.predictedHp * 100 / max_hp)
        print(f"[AutoNexus:{client.alias}] NEXUSING  predicted={int(sess.predictedHp)} "
              f"({pct}%)  threshold={thresh} ({sess.nexusThreshPct}%)")
        client.nexus()
        sess.nexusing   = True
        sess.cooldown   = NEXUS_COOLDOWN_TICKS
        sess.inCooldown = False

    def _player_defense(self, client) -> int:
        pd = client.playerData
        return getattr(pd, "defense", 0) + getattr(pd, "defenseBoost", 0)

    def _sync_predicted_hp(self, client, sess: _Session):
        """Pull actual server HP into predictedHp if server reports higher."""
        pd = self._pd(client)
        if not pd:
            return
        server_hp = getattr(pd, "hp", 0)
        if server_hp > sess.predictedHp:
            sess.predictedHp = float(server_hp)

    # ── hooks ─────────────────────────────────────────────────────────────────

    @hook("mapInfo")
    def onMapInfo(self, client, packet):
        sess = self._sess(client)
        sess.isSafeMap     = getattr(packet, "name", "") in SAFE_MAPS
        sess.isOceanTrench = (getattr(packet, "name", "") == "Ocean Trench")
        # Reset everything on any map change
        pd = self._pd(client)
        sess.predictedHp   = float(getattr(pd, "hp", 0)) if pd else 0.0
        sess.regenAccum    = 0.0
        sess.nexusing      = False
        sess.cooldown      = 0
        sess.inCooldown    = False
        sess.pendingHeal   = 0
        if sess.isSafeMap:
            print(f"[AutoNexus:{client.alias}] Safe map '{getattr(packet, 'name', '')}' — disarmed")

    @hook("newTick")
    def onNewTick(self, client, packet):
        sess = self._sess(client)

        # ── stat sync ────────────────────────────────────────────────────────
        # playerData.parseStats is called by Client.onNewTick before plugins
        # so playerData is already updated when we arrive here.
        self._sync_predicted_hp(client, sess)

        # Apply any pending notification heal
        if sess.pendingHeal:
            self._do_heal(client, sess, sess.pendingHeal, "Notif heal")
            sess.pendingHeal = 0

        # ── state machine ────────────────────────────────────────────────────
        if sess.nexusing:
            if sess.cooldown > 0:
                sess.cooldown -= 1
                return
            if client.gameId == GameIds.nexus:
                client.nextPos  = [WorldPosData(HEAL_SPOT_X, HEAL_SPOT_Y)]
                sess.nexusing   = False
                sess.inCooldown = True
                print(f"[AutoNexus:{client.alias}] Walking to heal spot")
            return

        if sess.inCooldown:
            pd = self._pd(client)
            if pd:
                max_hp = max(getattr(pd, "maxHp", 0), 1)
                hp = getattr(pd, "hp", 0)
                if hp >= max_hp * RESUME_HP_THRESHOLD:
                    sess.inCooldown  = False
                    sess.predictedHp = float(hp)
                    client.nextPos   = []
                    print(f"[AutoNexus:{client.alias}] Fully healed — watching again")
            return

        if sess.isSafeMap:
            return

        # ── regen simulation ─────────────────────────────────────────────────
        pd = self._pd(client)
        if not pd:
            return
        vit   = getattr(pd, "vit", 0) + getattr(pd, "vitBoost", 0)
        regen = _REGEN_BASE * (1.0 + _REGEN_VIT_SCALE * vit)

        # Ocean Trench halves regen (breath countdown)
        if sess.isOceanTrench:
            regen /= 2.0

        sick     = client.hasEffect(StatusEffects.SICK)
        bleeding = client.hasEffect(StatusEffects.BLEEDING)
        healing  = client.hasEffect(StatusEffects.HEALING)

        if sick:
            regen = 0.0
        elif bleeding:
            regen -= _BLEEDING_DRAIN
        else:
            if healing:
                regen += _HEALING_BONUS

        # newTick fires roughly once per 200 ms; accumulate fractional regen
        TICK_SEC = 0.2
        sess.regenAccum += regen * TICK_SEC
        whole = int(sess.regenAccum)
        if whole != 0:
            sess.regenAccum -= whole
            self._do_heal(client, sess, whole, "regen")

    @hook("playerHit")
    def onPlayerHit(self, client, packet):
        """Projectile hit — calculate real damage and subtract."""
        sess = self._sess(client)
        if sess.isSafeMap or sess.nexusing:
            return

        pd           = client.playerData
        armor_broken = client.hasEffect(StatusEffects.ARMORBROKEN)
        armored      = client.hasEffect(StatusEffects.ARMORED)
        exposed      = client.hasEffect(StatusEffects.EXPOSED)
        defense      = self._player_defense(client)

        # Resolve projectile damage via the oid->type->projectile chain.
        # client.oidToType maps objectId -> objectType (built in Client.onUpdate)
        # client.projectile_data maps objectType -> {proj_id -> ProjectileData}
        owner_id = packet.bulletOwnerId
        proj_id  = packet.bulletId
        dmg      = 0

        oid_map  = getattr(client, "oidToType", {})
        proj_map = getattr(client, "projectile_data", {})
        obj_type = oid_map.get(owner_id)

        if obj_type is not None and obj_type in proj_map:
            proj = proj_map[obj_type].get(proj_id)
            if proj is not None:
                # Use midpoint of min/max damage stored on ProjectileData.
                # ProjectileData stores min/maxDmg if available, else a single dmg.
                raw = getattr(proj, "maxDmg",
                      getattr(proj, "damage", 0))
                dmg = _calc_damage(raw, defense, armor_broken, armored, exposed)
                armor_pierce = getattr(proj, "armorPierce", False)
                if armor_pierce:
                    dmg = _calc_damage(raw, 0, True, False, exposed)
        else:
            print(f"[AutoNexus:{client.alias}] Unknown projectile "
                  f"owner={owner_id}  bid={proj_id} — damage unknown")
            return

        self._do_damage(client, sess, dmg, f"projectile owner={owner_id}")

    @hook("aoe")
    def onAoe(self, client, packet):
        """Area-of-effect damage."""
        sess = self._sess(client)
        if sess.isSafeMap or sess.nexusing:
            return

        armor_broken = client.hasEffect(StatusEffects.ARMORBROKEN)
        armored      = client.hasEffect(StatusEffects.ARMORED)
        exposed      = client.hasEffect(StatusEffects.EXPOSED)
        defense      = self._player_defense(client)

        raw = getattr(packet, "damage", 0)
        dmg = _calc_damage(raw, defense, armor_broken, armored, exposed)
        self._do_damage(client, sess, dmg, "AoE")

    @hook("groundDamage")
    def onGroundDamage(self, client, packet):
        """Ground/tile damage."""
        sess = self._sess(client)
        if sess.isSafeMap or sess.nexusing:
            return
        dmg = getattr(packet, "damage", 0)
        self._do_damage(client, sess, dmg, "ground")

    @hook("notification")
    def onNotification(self, client, packet):
        """
        Parse server-side heal notifications (green '+N' floaties).
        The notification message is JSON-ish: {"key":"server.plus_symbol","tokens":{"amount":"42"}}
        """
        sess = self._sess(client)
        if getattr(packet, "objectId", -1) != client.objectId:
            return
        # Green heals have colour 0x00FF00 (65280)
        if getattr(packet, "color", 0) != 0x00FF00:
            return
        msg = getattr(packet, "message", "") or ""
        m = re.search(r'"amount"\s*:\s*"(\d+)"', msg)
        if m:
            heal = int(m.group(1))
            # Defer to next newTick so it doesn't double-apply with regen
            sess.pendingHeal += heal

    @hook("death")
    def onDeath(self, client, packet):
        sess = self._sess(client)
        thresh = self._nexus_threshold(client, sess)
        pd = self._pd(client)
        server_hp = getattr(pd, "hp", 0) if pd else 0
        print(f"[AutoNexus:{client.alias}] DIED at predicted={int(sess.predictedHp)} "
              f"server_hp={server_hp}  "
              f"threshold was {thresh} ({sess.nexusThreshPct}%)")

    @hook("playerText")
    def onPlayerText(self, client, packet):
        """
        /an <N>  — set nexus threshold to N percent (clamped 5-100)
        /reset   — re-sync predictedHp from server HP
        """
        msg = getattr(packet, "text", "") or ""

        if msg.startswith("/an "):
            rest = msg[4:].strip()
            try:
                val = max(5, min(100, int(rest)))
            except ValueError:
                return
            sess = self._sess(client)
            sess.nexusThreshPct = val
            packet.send = False
            thresh = self._nexus_threshold(client, sess)
            print(f"[AutoNexus:{client.alias}] Threshold → {val}% ({thresh} HP)")

        elif msg == "/reset":
            sess = self._sess(client)
            pd = self._pd(client)
            server_hp = float(getattr(pd, "hp", 0)) if pd else 0.0
            sess.predictedHp = server_hp
            packet.send = False
            print(f"[AutoNexus:{client.alias}] predictedHp reset to {server_hp}")

