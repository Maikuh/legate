"""Button codes shared by the controller protocol, the rear mappings and the virtual gamepad."""

# Mapping targets in Legion Space's LRH_* numbering.
ACTIONS = dict(zip("Disabled L3 LS↑ LS↓ LS← LS→ R3 RS↑ RS↓ RS← RS→ Up Down Left Right A B X Y LB LT RB RT View Menu".split(),
                   [0,*range(3,17),*range(18,26),35,36]))
REAR = {"Y1":28,"Y2":29,"Y3":30,"M2":33,"M3":34}
SOURCES = {**ACTIONS,**REAR,"M1":32}
NAMES = {code:name for name,code in SOURCES.items()}
# Which half of the controller reports each source.
LEFT = {3,4,5,6,7,13,14,15,16,22,23,28,29,35,36}
RIGHT = {8,9,10,11,12,18,19,20,21,24,25,30,32,33,34}

# Linux evdev codes of the Xbox pad.
KEYS = dict(A=304,B=305,X=307,Y=308,LB=310,RB=311,View=314,Menu=315,Guide=316,L3=317,R3=318)
PAD_KEYS = {code:name for name,code in KEYS.items()}
