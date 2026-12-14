"""Node families for human and agent authoring. Serialized IDs select concrete signatures."""
from collections import defaultdict

# Group operations with a natural parameter choice. These identifiers are the
# built-in wire format. A project function named "Add" is never folded into math.
_GROUPS = {
    'Game Lifecycle': (1001, 1010),
    'Update Event': (1002, 1004, 1005),
    'Pause Event': (1017, 1018),
    'Scene Event': (1019, 1020),
    'Object Lifecycle': (1006, 1007, 1008, 1009),
    'Collision Event': (1011, 1012, 1013),
    'Trigger Event': (1014, 1015, 1016),
    'Switch': (2015, 2016),
    'Loop': (2003, 2004),
    'Loop Control': (2005, 2006),
    'Limit Runs': (2007, 2008),
    'Delay': (2012, 2014, 2013),
    'Constant': (3001, 3002, 3003, 3090),
    'Convert Number': (4035, 4036),
    'Edit String': (3052, 3055, 3056, 3057),
    'Range Mapping': (4007, 4008, 4048, 4049, 4050),
    'Vector Geometry': (4073, 4074, 4075, 4076, 4026),
    'Bounds Test': (4120, 4130),
    'Format Value': (3050, 3051, 3054, 3060),
    'Arithmetic': (4001, 4002, 4003, 4004, 4040, 4041, 4030, 4031, 4032, 4059, 4060),
    'Min / Max': (4005, 4006, 4062, 4063),
    'Trigonometry': (4009, 4010, 4046, 4047),
    'Compare': (4012, 4013, 4014, 4051, 4052, 4053, 4054, 4033, 4034, 4064, 4065, 4066),
    'Boolean Logic': (4015, 4016, 4017, 4055),
    'Bitwise Logic': (4056, 4057, 4058),
    'Round': (4043, 4044, 4045),
    'Vector Component': (4070, 4071, 4072),
    'Make Vector': (4020, 4080, 4090),
    'Vector Arithmetic': (4021, 4081, 4091, 4027, 4082, 4092, 4022, 4083, 4093, 4023, 4085, 4095, 4028),
    'Vector Measurement': (4024, 4084, 4094, 4025, 4086, 4096, 4029, 4087, 4097, 4131),
    'Wave Motion': (4140, 4141),
    'Absolute Value': (4011, 4061),
    'Quaternion': (4100, 4101, 4102, 4103, 4104, 4105, 4106),
    'Matrix': (4110, 4111, 4112, 4115),
    'Transform Vector': (4113, 4114),
    'Closest Point': (4121, 4122, 4129),
    'Ray Intersection': (4123, 4124, 4128),
    'Bounds Extent': (4126, 4127),
    'Random Value': (5022, 5023, 5024, 5025, 5026),
    'Delta Time': (5001, 5032, 5034),
    'Read Clock': (5002, 5003, 5033),
    'Timer Control': (5010, 5011, 5012, 5013),
    'Timer State': (5014, 5015, 5016),
    'Prefab Pool': (8041, 8042),
    'Create Entity': (8010, 8011, 8034),
    'Find Entities': (8014, 8018, 8021, 8027, 8033),
    'Read Entity Property': (8016, 8019, 8022, 8029, 8030, 8031),
    'Set Entity Property': (8017, 8020, 8023, 8028, 8032),
    'Change Tag': (8024, 8025),
    'Read Prefab': (8035, 8036, 8037, 8038),
    'Update Prefab': (8039, 8040),
    'World Playback': (7001, 7002),
    'Scene Names': (7006, 7007),
    'Load Scene': (7004, 7005),
    'Scene Load Status': (7008, 7009),
    'Get Transform': (9001, 9006, 9008, 9010),
    'Set Transform': (9002, 9005, 9007),
    'Relative Transform': (9003, 9004),
    'Motion Playback': (9011, 9013, 9015, 9016, 9017),
    'Pointer State': (10013, 10014, 10015),
    'Cursor Control': (10016, 10017),
    'Button Event': (10010, 10020),
    'Input Axis': (10007, 10019),
    'Key State': (10001, 10002, 10003),
    'Action State': (10004, 10005, 10006),
    'Key Event': (10008, 10009),
    'Action Event': (10011, 10012),
    'Configure Body': (11006, 11008, 11017, 11018, 11022, 11024, 11025),
    'Body State': (11005, 11007, 11009, 11021, 11023),
    'Create Rigid Body': (11001, 11002, 11003),
    'Physics Cast': (11028, 11031, 11032, 11033, 11034),
    'Physics Overlap': (11029, 11035, 11036),
    'Body Velocity': (11010, 11012),
    'Read Body Velocity': (11011, 11013),
    'Body Force': (11014, 11015, 11016),
    'Body Activation': (11019, 11020),
    'Play Clip': (13002, 13015),
    'Animation Playback': (13003, 13004, 13005),
    'Animation Event': (13014, 13016),
    'Character Settings': (12006, 12007),
    'Character Lifecycle': (12001, 12002),
    'Character Motion': (12004, 12005),
    'Set Animation Parameter': (13006, 13007, 13008),
    'Read Animation State': (13009, 13010, 13011, 13012, 13013),
    'Set Material Parameter': (14005, 14007, 14010, 14012, 14014),
    'Material Binding': (14001, 14003),
    'Sprite Binding': (14101, 14103),
    'Sprite Appearance': (14104, 14107, 14111, 14113, 14114),
    'Get Material Parameter': (14004, 14006, 14009, 14011, 14013),
    'Read Sprite State': (14105, 14106, 14108, 14109, 14112),
    'Camera Rig': (15017, 15018, 15019),
    'Track Target': (15012, 15013),
    'Camera Projection': (15005, 15006),
    'Read Lens': (15007, 15009),
    'Set Lens': (15008, 15010, 15011),
    'Coordinate Conversion': (15014, 15015),
    'Sound Playback': (17002, 17003, 17004),
    'Set Volume': (17007, 17013),
    'Read Sound State': (17005, 17006, 17008, 17009, 17010, 17011, 17014),
    'Set Widget Property': (18005, 18007, 18009, 18011),
    'Get Widget Property': (18006, 18008, 18010, 18012),
    'Widget Lifecycle': (18001, 18002),
    'Widget Layout': (18014, 18015, 18016),
    'Widget Event': (18101, 18102, 18103),
    'Navigation Goal': (19007, 19008),
    'Navigation Agent': (19006, 19009),
    'Read AI State': (19003, 19004),
    'Read Health': (20002, 20003),
    'Read Inventory': (21003, 21004),
    'Quest Progress': (21005, 21006),
    'Inventory Change': (21001, 21002),
    'Quest State': (21007, 21008),
    'Read Replication': (22002, 22004, 22005),
    'Write Replication': (22001, 22003),
    'Save Data': (23006, 23008, 23010),
    'Load Data': (23007, 23009, 23011),
    'Save Event': (23101, 23102),
    'Load Event': (23103, 23104),
    'Save Slot': (23002, 23003),
    'Read Save Slots': (23004, 23005),
    'Game Persistence': (23016, 23017),
    'Progress Persistence': (23021, 23022),
    'Storage Status': (23014, 23015),
    'Save Version': (23012, 23023),
    'Checkpoint': (23019, 23020),
    'Profile Sample': (27003, 27004),
}
_GROUP_BY_ID = {type_id: title for title, ids in _GROUPS.items() for type_id in ids}

# Typed collection signatures already have a shared operation name in the
# registry. Group compatible tasks across arrays, maps and sets before display.
_COLLECTIONS = {
    'For Each': ('For Each', 'For Each Map', 'For Each Set'),
    'Create Collection': ('Create Array', 'Create Map', 'Create Set'),
    'Get Item': ('Get Item', 'Get Map Item'),
    'Set Item': ('Set Item', 'Set Map Item'),
    'Add Item': ('Append Item', 'Insert Item', 'Add Set Item'),
    'Remove Item': ('Remove Item At', 'Remove Map Item', 'Remove Set Item'),
    'Collection Size': ('Array Length', 'Map Size', 'Set Length'),
    'Contains': ('Array Contains', 'Map Has Key', 'Set Contains'),
    'Clear Collection': ('Clear Array', 'Clear Map', 'Clear Set'),
    'Read Map': ('Map Keys', 'Map Values'),
    'Order Array': ('Reverse Array', 'Sort Array'),
    'Transform Array': ('Filter Array', 'Map Array'),
    'Random Item': ('Random Item', 'Random Weighted Item'),
}
_COLLECTION_GROUP = {op: title for title, ops in _COLLECTIONS.items() for op in ops}


def family_title(registry, spec):
    if spec.variable_type and spec.variable_access in ('read', 'write') and spec.category == 3 and not spec.user_type:
        return 'Get Variable' if spec.variable_access == 'read' else 'Set Variable'
    if spec.kind == 'select' and spec.category == 2:
        return 'Select'
    operation = registry.families.get(spec.id)
    if operation:
        return _COLLECTION_GROUP.get(operation, operation)
    return _GROUP_BY_ID.get(spec.id)


def modes(registry, spec, specs):
    title = family_title(registry, spec)
    if not title or spec.kind == 'switch':
        return []
    return [s for s in specs if s.category == spec.category and family_title(registry, s) == title]


def catalog(registry, specs):
    """Each family appears once. Filter by graph scope before grouping."""
    groups = defaultdict(list)
    for spec in specs:
        family = family_title(registry, spec)
        key = (spec.category, family or spec.name, None if family else spec.id)
        groups[key].append(spec)
    for (category, name, _), variants in groups.items():
        yield category, name if len(variants) > 1 else variants[0].name, variants
