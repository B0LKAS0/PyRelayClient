from Networking.Packets.Packet import Packet
from Data.WorldPosData import *

class PlayerShootPacket(Packet):
    """Exalt PLAYERSHOOT: time, bulletId(byte), ownerId(int32), containerType(short), projectileId(byte),
       startingPos(x,y), angle, isBurst, patternIndex, attackType, pos(x,y). Server checks distance(startPos, pos) < threshold."""
    def __init__(self):
        self.type = "PLAYERSHOOT"
        self.time = 0
        self.bulletId = 0
        self.ownerId = 0
        self.containerType = 0
        self.projectileId = 0
        self.shotPos = WorldPosData()
        self.angle = 0
        self.isBurst = False
        self.patternIndex = -1
        self.attackType = 0
        self.pos = WorldPosData()

    def write(self, writer):
        writer.writeInt32(self.time)
        writer.writeByte(self.bulletId & 0xFF)
        writer.writeInt32(self.ownerId)
        writer.writeShort(self.containerType)
        writer.writeByte(self.projectileId & 0xFF)
        self.shotPos.write(writer)
        writer.writeFloat(self.angle)
        writer.writeBool(self.isBurst)
        writer.writeUnsignedByte(self.patternIndex & 0xFF)
        writer.writeByte(self.attackType & 0xFF)
        self.pos.write(writer)

    def read(self, reader):
        self.time = reader.readInt32()
        self.bulletId = reader.readByte()
        self.ownerId = reader.readInt32()
        self.containerType = reader.readShort()
        self.projectileId = reader.readByte()
        self.shotPos.read(reader)
        self.angle = reader.readFloat()
        self.isBurst = reader.readBool()
        self.patternIndex = reader.readByte()
        self.attackType = reader.readByte()
        self.pos.read(reader)
