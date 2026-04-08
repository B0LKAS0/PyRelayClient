import time
import math
import requests
import re
import xml.etree.ElementTree as ET

from Helpers.Random import Random
from Networking.SocketManager import SocketManager
from Models.PlayerData import PlayerData
from Models.CharData import CharData
import Helpers.Servers as ServersHelper
import Data.MoveRecord as MoveRecord
import Models.ConditionEffect as ConditionEffect
import Networking.PacketHelper as PacketHelper
import Constants.GameIds as GameId
import Constants.Servers as Servers
import Constants.ApiPoints as ApiPoints
import Constants.ClassIds as Classes
from PluginManager import callHooks, hook, client
from Helpers.Pathfinding import create_pathfinding_state

from threading import Timer, Lock

class RepeatTimer(Timer):
    def run(self):
        while not self.finished.wait(self.interval):
            self.function(*self.args, **self.kwargs)

MINSPEED = 0.004
MAXSPEED = 0.0096

MINFREQ = 0.0015
MAXFREQ = 0.008

@client()
class Client:
    def __init__(self):
        self.guid = ""
        self.password = ""
        self.secret = ""
        self.alias = ""
        self.server = ""
        self.proxy = {}
        self.proxies = {}
        self.internalServer = {"host": "", "name": ""}
        self.nexusServer = {"host": "", "name": ""}
        self.pos = None
        self.display_pos = None  # smooth position for rendering; lerps toward pos at 60fps
        self.sockMan = None
        self.clientManager = None
        self.nextPos = []
        # Continuous movement state - updated every frame for smooth WASD
        self.move_dir = {"x": 0.0, "y": 0.0}  # normalized movement direction from keys
        # Server correction target - for smoothing out GOTO snaps
        self.goto_target = None
        self.noclip = False  # synced from CheatFlags each tick
        self.objectId = -1
        self.connectedTime = -1
        self.random = Random()
        self.frameTimeUpdater = None
        self.active = True
        self.isReady = False
        self.key = []
        self.keyTime = -1
        self.connectionGuid = ""
        self.gameId = GameId.nexus
        self.buildVersion = open("gameVersion.txt").read()
        self.clientToken = ""
        self.accessToken = ""
        self.playerData = PlayerData()
        self.charData = CharData()
        self.needsNewChar = False
        self.bulletId = 0
        self.lastAttackTime = 0
        self.records = []
        self.recordsLock = Lock()
        self.connectCooldown = 0
        self.lastPacketTime = 0

        # Shared pathfinding state — tile_map, obj_map, nowalk/sink sets etc.
        # Used by FollowPlugin, AutoDodgePlugin, etc.
        self.pf_state = create_pathfinding_state()

        # object_types: objectId -> objectType (built from UPDATE newObjs/drops). Used by AutoDodgePlugin.
        self.object_types = {}
        # projectile_data: objectType -> {projectile_id -> ProjectileData} from objects.xml. Used by AutoDodgePlugin, AutoNexusPlugin.
        try:
            from Helpers.ObjectData import parse_objects
            self.projectile_data = parse_objects()
        except Exception:
            self.projectile_data = {}

    def getToken(self, accInfo):
        self.guid = accInfo["guid"]
        self.password = accInfo["password"]
        self.secret = accInfo["secret"]
        self.alias = accInfo["alias"]
        self.proxy = accInfo.get("proxy", {})

        print("Getting token...")
        #Get access token
        pwd_key = "password" if self.password != "" else "secret"
        pwd_val = self.password if self.password != "" else self.secret
        r = requests.post(ApiPoints.VERIFY, data={"guid": self.guid,
                                                  pwd_key: pwd_val,
                                                  "clientToken": self.clientToken,
                                                  "game_net": "Unity", "play_platform": "Unity", "game_net_user_id": ""}, headers=ApiPoints.launcherHeaders, proxies=self.proxies)
        pattern = r"AccessToken>(.+)</AccessToken>"
        try:
            self.accessToken = re.findall(pattern, r.text)[0]
        except IndexError:#Token not working
            print("GETTING TOKEN ERROR:", r.text)
            self.active = False
            return
        #Verify token
        r = requests.post(ApiPoints.VERIFYTOKEN, data={"clientToken": self.clientToken,
                                                       "accessToken": self.accessToken,
                                                       "game_net": "Unity", "play_platform": "Unity", "game_net_user_id": ""}, headers=ApiPoints.launcherHeaders, proxies=self.proxies)
        if not "Success" in r.text:
            print("VERIFYING TOKEN ERROR:", r.text)
            self.active = False
            return

    def checkInfo(self, accInfo, updateServers=False):
        if not self.active:
            return

        self.guid = accInfo["guid"]
        self.password = accInfo["password"]
        self.secret = accInfo["secret"]
        self.alias = accInfo["alias"]
        self.proxy = accInfo.get("proxy", {})

        #Get char data
        r = requests.post(ApiPoints.CHAR, data={"do_login": "true",
                                                "accessToken": self.accessToken,
                                                "game_net": "Unity", "play_platform": "Unity", "game_net_user_id": ""}, headers=ApiPoints.launcherHeaders, proxies=self.proxies)
        while "Account in use" in r.text:
            print(self.guid, "has account in use")
            try:
                time.sleep(int(re.findall(r"(\d+)", r.text)[0]))
            except IndexError:
                time.sleep(600)
            r = requests.post(ApiPoints.CHAR, data={"do_login": "true",
                                                    "accessToken": self.accessToken,
                                                    "game_net": "Unity", "play_platform": "Unity", "game_net_user_id": ""}, headers=ApiPoints.launcherHeaders, proxies=self.proxies)
        if "Account credentials not valid" in r.text:
            print(self.guid, "got invalid credentials")
            self.active = False
            return
        # Parse /char/list XML for character IDs + details (class, level, etc.)
        try:
            root = ET.fromstring(r.text)
            chars_node = root if root.tag == "Chars" else root.find(".//Chars")
            if chars_node is None:
                raise ValueError("Missing <Chars> in /char/list response")

            try:
                self.charData.nextCharId = int(chars_node.attrib.get("nextCharId", "-1"))
                self.charData.maxNumChars = int(chars_node.attrib.get("maxNumChars", "-1"))
            except Exception:
                pass

            infos = {}
            ids = []

            def _int_text(node, tag, default=0):
                t = node.findtext(tag)
                try:
                    return int(t) if t is not None else default
                except Exception:
                    return default

            for ch in chars_node.findall("Char"):
                try:
                    cid = int(ch.attrib.get("id", "-1"))
                except Exception:
                    continue
                if cid < 0:
                    continue
                ids.append(cid)

                info = {}
                info["classType"] = _int_text(ch, "ObjectType", 0)
                info["level"] = _int_text(ch, "Level", 0)
                info["fame"] = _int_text(ch, "CurrentFame", _int_text(ch, "Fame", 0))
                info["exp"] = _int_text(ch, "Exp", 0)

                eq = (ch.findtext("Equipment") or "").strip()
                if eq:
                    try:
                        info["equipment"] = [int(x) for x in eq.split(",") if x.strip() != ""]
                    except Exception:
                        info["equipment"] = []

                infos[cid] = info

            self.charData.charIds = ids
            self.charData.charInfoById = infos

            if ids:
                self.charData.currentCharId = int(ids[0])
            else:
                # No chars on account: preserve old behavior (create one)
                if self.charData.nextCharId >= 0:
                    self.charData.charIds = [self.charData.nextCharId]
                    self.charData.currentCharId = self.charData.nextCharId
                    self.charData.nextCharId += 1
                self.needsNewChar = True

        except Exception:
            # Fallback to old regex-only parsing
            try:
                charInfo = re.findall(r'<Chars nextCharId="(\d+)" maxNumChars="(\d+)">', r.text)[0]
                chars = re.findall(r'<Char id="(\d+)">', r.text)
            except IndexError:
                print(r.text)
                self.active = False
                return

            self.charData.nextCharId = int(charInfo[0])
            self.charData.maxNumChars = int(charInfo[1])
            if len(chars) > 0:
                self.charData.charIds = [int(i) for i in chars]
                self.charData.currentCharId = int(chars[0])
            else:
                self.charData.charIds = [self.charData.nextCharId]
                self.charData.currentCharId = self.charData.nextCharId
                self.charData.nextCharId += 1
                self.needsNewChar = True
        
        if not "TDone" in r.text:
            self.gameId = GameId.tutorial
            
        self.isReady = True

        try:
            if updateServers:
                ServersHelper.update(self.accessToken, self.proxies)
                print("Updated servers")
        except AttributeError as e:
            print("Failed to update servers")
            print(e)
            self.active = False
            self.isReady = False

    def setup(self, accInfo):
        self.server = accInfo["server"]
        self.connectedTime = int(time.time()*1000)
        
        self.internalServer = {"host": Servers.nameToIp[self.server],
                               "name": self.server}
        self.nexusServer = {"host": Servers.nameToIp[self.server],
                            "name": self.server}
        
        self.sockMan = SocketManager()
        self.sockMan.clientHook = self.onPacket
    
    def isConnected(self):
        return self.sockMan.connected

    def connect(self):
        if not self.active:
            return
        if self.connectCooldown > self.getTime():
            return
        if self.sockMan.connected:
            self.sockMan.disconnect()
        if not self.frameTimeUpdater is None:
            self.frameTimeUpdater.cancel()
        self.sockMan.connect(self.internalServer["host"], self.proxy)
        self.sendHelloPacket()

    def changeServer(self, server):
        if not server in Servers.nameToIp.keys():
            print(server, "is not a valid server")
            return
        self.server = server
        self.internalServer = {"host": Servers.nameToIp[self.server],
                               "name": self.server}
        self.nexusServer = {"host": Servers.nameToIp[self.server],
                            "name": self.server}
        self.connect()

    def getSpeed(self, time):
        if self.hasEffect(ConditionEffect.SLOWED):
            return MINSPEED
        speed = MINSPEED + (self.playerData.spd+self.playerData.spdBoost)/75 * (MAXSPEED-MINSPEED)
        if self.hasEffect(ConditionEffect.SPEEDY, ConditionEffect.NINJASPEEDY):
            speed *= 1.5
        return speed * time
    
    def nexus(self):
        packet = PacketHelper.createPacket("ESCAPE")
        self.send(packet)
        self.gameId = GameId.nexus
        self.key = []
        self.keyTime = -1

    def sendHelloPacket(self):
        hello_packet = PacketHelper.createPacket("HELLO")
        hello_packet.buildVersion = self.buildVersion
        hello_packet.gameId = self.gameId
        hello_packet.accessToken = self.accessToken
        hello_packet.keyTime = self.keyTime
        hello_packet.key = self.key
        hello_packet.userPlatform = "rotmg"
        hello_packet.playPlatform = "rotmg"
        hello_packet.userToken = self.clientToken
        self.send(hello_packet)

    def send(self, packet):
        if self.isConnected():
            self.sockMan.sendPacket(packet)

    def getTime(self):
        return int(time.time()*1000) - self.connectedTime

    def disconnect(self):
        if self.sockMan.connected:
            self.sockMan.disconnect()
        if not self.frameTimeUpdater is None:
            self.frameTimeUpdater.cancel()
        #Wait half a sec to have less chance of getting a failure packet
        self.connectCooldown = self.getTime() + 500

    def stop(self):
        self.active = False
        if self.sockMan.connected:
            self.sockMan.disconnect()
        self.sockMan.active = False
        if not self.frameTimeUpdater is None:
            self.frameTimeUpdater.cancel()

    def updateFrameTime(self):
        if self.pos is None:
            return
        # When noclip is on, never interpolate toward server correction
        if self.noclip:
            self.goto_target = None
        time = self.getTime()
        diff = max(0, time - self.lastFrameTime)
        
        # Read key state every frame so we start/stop on key press/release immediately
        try:
            import Plugins.WasdPlugin as _wasd
            w, a, s, d = _wasd._key_state["w"], _wasd._key_state["a"], _wasd._key_state["s"], _wasd._key_state["d"]
            dx = (1.0 if d else 0.0) - (1.0 if a else 0.0)
            dy = (1.0 if s else 0.0) - (1.0 if w else 0.0)
            length = math.hypot(dx, dy)
            if length > 0.001:
                self.move_dir["x"] = dx / length
                self.move_dir["y"] = dy / length
            else:
                self.move_dir["x"] = 0.0
                self.move_dir["y"] = 0.0
        except Exception:
            pass
        
        # Priority 1: Server correction (GOTO) - smooth toward target, don't snap
        if self.goto_target is not None:
            # Smoothly interpolate toward server correction target
            blend = 0.3  # 30% per frame toward target
            dx = self.goto_target.x - self.pos.x
            dy = self.goto_target.y - self.pos.y
            dist = math.hypot(dx, dy)
            if dist < 0.05:  # Close enough - snap and clear
                self.pos.x = self.goto_target.x
                self.pos.y = self.goto_target.y
                self.goto_target = None
            else:
                self.pos.x += dx * blend
                self.pos.y += dy * blend
        # Priority 2: Plugin pathfinding (nextPos) - for follow, auto-dodge, etc.
        elif len(self.nextPos) > 0:
            self.moveTo(self.nextPos[0], min(diff, 50))
        # Priority 3: Continuous WASD movement every frame for smoothness
        elif abs(self.move_dir["x"]) > 0.001 or abs(self.move_dir["y"]) > 0.001:
            self._do_continuous_move(diff)
            
        self.lastFrameTime = time
        # Record position with CLIENT time for server validation (like FameFarm1)
        with self.recordsLock:
            self.records.append(MoveRecord.MoveRecord(time, self.pos.x, self.pos.y))
        # Light smoothing on display_pos to filter micro-jitters while keeping
        # responsive feel. This only affects the visual dot, not logical pos.
        if self.display_pos is None:
            self.display_pos = self.pos.clone()
        else:
            # 70% blend toward target - eliminates sub-pixel jitter but keeps
            # movement feeling immediate (less than 1 frame of latency at 120fps)
            blend = 0.7
            self.display_pos.x += (self.pos.x - self.display_pos.x) * blend
            self.display_pos.y += (self.pos.y - self.display_pos.y) * blend
        try:
            import Plugins.MapViewerPlugin as _mvp
            with _mvp.STATE.lock:
                _mvp.STATE.my_pos = {"x": float(self.display_pos.x), "y": float(self.display_pos.y)}
        except Exception:
            pass

    def _do_continuous_move(self, time_diff):
        """Move continuously in move_dir at max speed, checking collision every frame."""
        speed = self.getSpeed(time_diff)
        dx = self.move_dir["x"] * speed
        dy = self.move_dir["y"] * speed
        target_x = self.pos.x + dx
        target_y = self.pos.y + dy

        if self.noclip:
            self.pos.x = target_x
            self.pos.y = target_y
            return

        # Try full movement first
        if self._can_move_to(target_x, target_y):
            self.pos.x = target_x
            self.pos.y = target_y
        else:
            # Try sliding: X-only movement
            if abs(dx) > 0.001 and self._can_move_to(target_x, self.pos.y):
                self.pos.x = target_x
            # Try sliding: Y-only movement
            if abs(dy) > 0.001 and self._can_move_to(self.pos.x, target_y):
                self.pos.y = target_y
                
    def _can_move_to(self, x, y):
        """Check if position (x,y) is walkable based on tile collision."""
        try:
            import Plugins.CheatFlags as CheatFlags
            if CheatFlags.flags.get("noclip", False):
                return True
            pf = self.pf_state
            tx, ty = int(x), int(y)
            tile_type = pf.tile_map.get((tx, ty))
            # Unknown tiles (not yet received) are treated as walkable
            if tile_type is None:
                return True
            if tile_type < 0:
                return False
            if tile_type in pf.nowalk_tiles or tile_type in pf.sink_tiles:
                return False
            if pf.obj_map.get((tx, ty)):
                return False
            return True
        except Exception:
            return True  # Allow movement if collision check fails

    def moveTo(self, target, time):
        speed = self.getSpeed(time)
        if self.noclip:
            if self.pos.dist(target) > speed:
                angle = math.atan2(target.y - self.pos.y, target.x - self.pos.x)
                self.pos.x = self.pos.x + math.cos(angle) * speed
                self.pos.y = self.pos.y + math.sin(angle) * speed
            else:
                self.pos.x = target.x
                self.pos.y = target.y
                self.nextPos.pop(0)
            return
        if self.pos.dist(target) > speed:
            angle = math.atan2(target.y-self.pos.y, target.x-self.pos.x)
            self.walkTo(self.pos + (math.cos(angle) * speed, math.sin(angle) * speed))
        else:
            self.walkTo(target)
            self.nextPos.pop(0)

    def walkTo(self, target):
        if self.hasEffect(ConditionEffect.PARALYZED, ConditionEffect.PAUSED, ConditionEffect.PETRIFIED):
            return
        self.pos = target.clone()

    def attackFreq(self):
        if self.hasEffect(ConditionEffect.DAZED):
            return MINFREQ
        freq = MINFREQ + (self.playerData.dex+self.playerData.dexBoost)/75 * (MAXFREQ - MINFREQ)
        if self.hasEffect(ConditionEffect.BERSERK):
            freq *= 1.5
        return freq

    def getBulletId(self):
        bulletId = self.bulletId
        self.bulletId = (self.bulletId + 1) % 128
        return bulletId

    def shoot(self, angle):
        if self.clientManager.weapons is None:
            print("Weapons not loaded")
            return False
        if self.hasEffect(ConditionEffect.STUNNED, ConditionEffect.PAUSED, ConditionEffect.PETRIFIED):
            return False
        if not self.playerData.inv[0] in self.clientManager.weapons.keys():
            return False
        time = self.getTime()
        attackPeriod = 1 / self.attackFreq() * (1/1)#TODO
        if time < self.lastAttackTime + attackPeriod:
            return False
        self.lastAttackTime = time

        shootPacket = PacketHelper.createPacket("PLAYERSHOOT")
        shootPacket.time = time
        shootPacket.containerType = self.playerData.inv[0]
        shootPacket.shotId = 0
        # Server verifies distance(shotPos, pos) < threshold — both must be player position
        shootPacket.shotPos.x = self.pos.x
        shootPacket.shotPos.y = self.pos.y
        shootPacket.pos.x = self.pos.x
        shootPacket.pos.y = self.pos.y

        weapon = self.clientManager.weapons[shootPacket.containerType]
        arcRads = weapon.arcGap * math.pi / 180
        totalArc = arcRads * (weapon.numProjectiles - 1)
        if totalArc < 0:
            totalArc = 0
        angle -= totalArc / 2

        for i in range(weapon.numProjectiles):
            shootPacket.bulletId = self.getBulletId()
            shootPacket.burstId = i
            shootPacket.angle = angle
            if arcRads > 0:
                angle += arcRads
            self.send(shootPacket)
            
        return True

    def hasEffect(self, *effects):
        return ConditionEffect.hasEffect(self.playerData.condition, *effects)
    
    @hook("createSuccess")
    def onCreateSuccess(self, packet):
        self.objectId = packet.objectId
        self.lastAttackTime = 0
        self.lastFrameTime = self.getTime()
        self.frameTimeUpdater = RepeatTimer(1/60, self.updateFrameTime)
        self.frameTimeUpdater.daemon = True
        self.frameTimeUpdater.start()
        self.records = []

        show_packet = PacketHelper.createPacket("SHOWALLYSHOOT")
        show_packet.toggle = 1
        self.send(show_packet)
    
    @hook("goto")
    def onGoto(self, packet):
        gotoAck_packet = PacketHelper.createPacket("GOTOACK")
        gotoAck_packet.time = self.lastFrameTime
        self.send(gotoAck_packet)
        if packet.objectId == self.objectId:
            # When noclip is on, ignore server corrections so we stay where we want.
            if self.noclip:
                return
            # Instead of snapping (which causes jumps), set a correction target
            # that we'll smoothly interpolate toward in updateFrameTime
            from Data.WorldPosData import WorldPosData
            self.goto_target = WorldPosData(packet.pos.x, packet.pos.y)
            self.nextPos.clear()

    @hook("mapInfo")
    def onMapInfo(self, packet):
        print("Connected to", self.nexusServer["name"], packet.name)
        # Clear stale position so the server tells us our new position via UPDATE.
        # If we keep the old pos, mapviewer shows us at the portal in the previous map
        # while tiles render in the new map's coordinate space.
        self.pos = None
        self.display_pos = None
        self.nextPos = []
        self.records = []
        if self.needsNewChar:
            print("Creating new char")
            create_packet = PacketHelper.createPacket("CREATE")
            params = getattr(self, "createCharParams", None) or {}
            try:
                create_packet.classType = int(params.get("classType", Classes.WIZARD))
            except Exception:
                create_packet.classType = Classes.WIZARD
            try:
                create_packet.skinType = int(params.get("skinType", 0))
            except Exception:
                create_packet.skinType = 0
            try:
                create_packet.isChallenger = bool(params.get("isChallenger", False))
            except Exception:
                create_packet.isChallenger = False
            try:
                create_packet.isSeasonal = bool(params.get("isSeasonal", False))
            except Exception:
                create_packet.isSeasonal = False
            try:
                create_packet.isBonus = bool(params.get("isBonus", False))
            except Exception:
                create_packet.isBonus = False
            self.send(create_packet)
            self.needsNewChar = False
            try:
                self.createCharParams = {}
            except Exception:
                pass
        else:
            load_packet = PacketHelper.createPacket("LOAD")
            load_packet.charId = self.charData.currentCharId
            self.send(load_packet)
        self.random.setSeed(packet.seed)
        
    @hook("queueInformation")
    def onQueueInformation(self, packet):
        print("Client", self.alias, f"in queue at position: {packet.curPos}/{packet.maxPos}")
        self.connectCooldown = self.getTime() + 10*1000

    @hook("failure")
    def onFailure(self, packet):
        if packet.errorId == 15:
            self.disconnect()
            return
        print("Error:", packet.errorId)
        print(packet.errorDescription)
        self.keyTime = -1
        self.key = []
        self.gameId = GameId.nexus
        if packet.errorDescription == "s.update_client":
            self.stop()
        elif packet.errorDescription == "Account credentials not valid":
            self.stop()
        elif packet.errorDescription == "Bad message received":
            self.disconnect()
        
    @hook("ping")
    def onPing(self, packet):
        pong_packet = PacketHelper.createPacket("PONG")
        pong_packet.serial = packet.serial
        pong_packet.time = self.getTime()
        self.send(pong_packet)

    @hook("newTick")
    def onNewTick(self, packet):
        try:
            import Plugins.CheatFlags as _cf
            self.noclip = _cf.flags.get("noclip", False)
        except Exception:
            self.noclip = False
        # Send accumulated position records (path) like FameFarm1.
        # Records use CLIENT time; packet.time uses server time.
        move_packet = PacketHelper.createPacket("MOVE")
        move_packet.tickId = packet.tickId
        move_packet.time = packet.serverRealTimeMS
        with self.recordsLock:
            move_packet.records = self.records.copy()
            if len(move_packet.records) == 0:  # causes DC otherwise
                move_packet.records = [MoveRecord.MoveRecord(self.lastFrameTime, self.pos.x, self.pos.y)]
            self.records = []
        self.send(move_packet)
        for status in packet.statuses:
            if status.objectId == self.objectId:
                self.playerData.parseStats(status.stats)

    @hook("update")
    def onUpdate(self, packet):
        if self.pos is None:
            self.pos = packet.pos
            self.display_pos = packet.pos.clone()
        updateAck_packet = PacketHelper.createPacket("UPDATEACK")
        self.send(updateAck_packet)
        for obj in (packet.newObjs or []):
            self.object_types[obj.status.objectId] = obj.objectType
            if obj.status.objectId == self.objectId:
                # Parse stats etc., but don't overwrite pos — server position in UPDATE
                # is often one tick behind and causes "ground moving" / pull-back. We
                # only accept position correction via GOTO.
                self.playerData.parse(obj)
        for oid in (packet.drops or []):
            self.object_types.pop(oid, None)

    @hook("serverPlayerShoot")
    def onServerPlayerShoot(self, packet):
        if packet.ownerId == self.objectId:
            shootAck = PacketHelper.createPacket("SHOOTACK")
            shootAck.time = self.lastFrameTime
            self.send(shootAck)

    @hook("enemyShoot")
    def onEnemyShoot(self, packet):
        enemyShootAck = PacketHelper.createPacket("ENEMYSHOOTACK")
        enemyShootAck.time = self.lastFrameTime
        self.send(enemyShootAck)

    @hook("aoe")
    def onAoe(self, packet):
        aoeAck = PacketHelper.createPacket("AOEACK")
        aoeAck.time = self.lastFrameTime
        self.send(aoeAck)

    @hook("reconnect")
    def onReconnect(self, packet):
        if packet.host != "":
            self.internalServer["host"] = packet.host
        if packet.name != "":
            self.internalServer["name"] = packet.name
        self.gameId = packet.gameId
        self.key = packet.key
        self.keyTime = packet.keyTime
        #self.disconnect()
        self.connect()

    def onPacket(self, packet):
        self.lastPacketTime = self.getTime()
        ptype = getattr(packet, "type", "")
        if ptype in ("VAULTINFO", "vaultInfo"):
            guid = getattr(self, "guid", "") or ""
            vcontent = getattr(packet, "vaultContent", [])
            print(f"[Client] {ptype} received for guid={guid[:8]}... vault_slots={len(vcontent)}")
        callHooks(self, packet)
