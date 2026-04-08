
class CharData:
    def __init__(self):
        self.charIds = []
        self.currentCharId = -1
        self.nextCharId = -1
        self.maxNumChars = -1
        # charId -> info dict (parsed from /char/list XML)
        # Example keys: classType, level, fame, exp, equipment (list[int])
        self.charInfoById = {}
        
