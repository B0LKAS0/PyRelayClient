"""
Plugins/AutoShootPlugin.py

Auto-shoot plugin using PLAYERSHOOT packet fields from the updated protocol:

  shotId   — running counter per volley (we use patternIdx), sent as short
  burstId  — index of projectile within the volley (0 .. numProjectiles-1), byte
  bulletId — from weapon/character, byte (-1 if no bullet type)
  containerType — equipped weapon id

Counter patternIdx wraps at 256. Controls (private message to the character):
  autoshoot on / off / (no arg = toggle)
"""

from dataclasses import dataclass
import math
import struct

from Constants import ClassIds
from Constants.StatTypes import StatTypes
from PluginManager import hook, plugin
import Networking.PacketHelper as PacketHelper
from Networking.Writer import Writer


@dataclass
class EnemyState:
    objectId: int
    x: float
    y: float
    hp: int = -1


@plugin(active=True)
class AutoShootPlugin:

    def __init__(self):
        self.enabledByGuid  = {}
        self.enemiesByGuid  = {}
        # Per-client running counter for shotId (wraps at 256)
        self._patternIdx   = {}   # guid -> int

    # -----------------------------------------------------------------------

    def _isEnabled(self, client):
        return self.enabledByGuid.get(client.guid, False)

    def _setEnabled(self, client, enabled):
        self.enabledByGuid[client.guid] = enabled

    def _enemyMap(self, client):
        if client.guid not in self.enemiesByGuid:
            self.enemiesByGuid[client.guid] = {}
        return self.enemiesByGuid[client.guid]

    def _extractHp(self, stats):
        for stat in stats:
            if stat.statType == StatTypes.HPSTAT:
                return stat.statValue
        return -1

    # -----------------------------------------------------------------------
    # Counter helpers
    # -----------------------------------------------------------------------

    def _getPatternIdx(self, client):
        return self._patternIdx.get(client.guid, 0)

    def _advanceCounters(self, client):
        """Increment shotId (patternIdx) by 1 after each volley."""
        self._patternIdx[client.guid] = (self._getPatternIdx(client) + 1) % 256

    # -----------------------------------------------------------------------
    # Shoot
    # -----------------------------------------------------------------------

    def _sendShootPacket(self, client, angle):
        weapons = getattr(client.clientManager, 'weapons', None)
        if weapons is None:
            return False

        weapon_id = client.playerData.inv[0]
        if weapon_id not in weapons:
            return False

        weapon = weapons[weapon_id]

        # Rate-of-fire gate
        time         = client.getTime()
        attackPeriod = 1.0 / client.attackFreq() * (1.0 / 1.0)
        if time < client.lastAttackTime + attackPeriod:
            return False
        client.lastAttackTime = time

        # Read counter BEFORE advancing so first shot uses the current value
        patternIdx = self._getPatternIdx(client)

        # Arc spread
        arcRads  = weapon.arcGap * math.pi / 180.0
        totalArc = arcRads * (weapon.numProjectiles - 1)
        if totalArc < 0:
            totalArc = 0
        startAngle = angle - totalArc / 2.0

        for i in range(weapon.numProjectiles):
            shotAngle = startAngle + arcRads * i

            pkt = PacketHelper.createPacket("PLAYERSHOOT")
            pkt.time          = time
            pkt.bulletId      = client.getBulletId()
            pkt.shotId        = patternIdx
            pkt.containerType = weapon_id
            pkt.unknownByte   = 0
            pkt.burstId       = i
            pkt.unknownShort  = -256
            pkt.shotPos       = client.pos.clone()
            pkt.shotPos.x    += math.cos(shotAngle) * 0.3
            pkt.shotPos.y    += math.sin(shotAngle) * 0.3
            pkt.angle         = shotAngle
            pkt.pos           = client.pos.clone()

            client.send(pkt)

        # Advance counters once per volley (not once per projectile)
        self._advanceCounters(client)

        return True

    # -----------------------------------------------------------------------
    # Hooks
    # -----------------------------------------------------------------------

    @hook("mapInfo")
    def onMapInfo(self, client, packet):
        self.enemiesByGuid[client.guid] = {}

    @hook("update")
    def onUpdate(self, client, packet):
        enemies = self._enemyMap(client)

        for droppedId in packet.drops:
            enemies.pop(droppedId, None)

        for obj in packet.newObjs:
            if obj.status.objectId == client.objectId:
                continue
            if obj.objectType in ClassIds.ALL:
                continue

            hp = self._extractHp(obj.status.stats)
            if hp == 0:
                continue

            enemies[obj.status.objectId] = EnemyState(
                objectId=obj.status.objectId,
                x=obj.status.pos.x,
                y=obj.status.pos.y,
                hp=hp,
            )

    @hook("newTick")
    def onNewTick(self, client, packet):
        enemies = self._enemyMap(client)

        for status in packet.statuses:
            enemy = enemies.get(status.objectId)
            if enemy is None:
                continue

            enemy.x = status.pos.x
            enemy.y = status.pos.y

            hp = self._extractHp(status.stats)
            if hp != -1:
                enemy.hp = hp
                if hp <= 0:
                    enemies.pop(status.objectId, None)

        if not self._isEnabled(client):
            return
        if client.pos is None or not enemies:
            return

        target = min(
            enemies.values(),
            key=lambda e: (client.pos.x - e.x) ** 2 + (client.pos.y - e.y) ** 2,
        )

        angle = math.atan2(target.y - client.pos.y, target.x - client.pos.x)
        self._sendShootPacket(client, angle)

    @hook("text")
    def onText(self, client, packet):
        if packet.recipient != client.playerData.name:
            return

        msg = packet.text.strip().lower()
        if msg == "autoshoot on":
            self._setEnabled(client, True)
            print(f"[{client.alias}] autoshoot enabled")
        elif msg == "autoshoot off":
            self._setEnabled(client, False)
            print(f"[{client.alias}] autoshoot disabled")
        elif msg == "autoshoot":
            newState = not self._isEnabled(client)
            self._setEnabled(client, newState)
            print(f"[{client.alias}] autoshoot {'enabled' if newState else 'disabled'}")
