"""Small deterministic foundations for the remaining engine pipelines.

These types are intentionally data first: the editor, preview and exported game
can validate the same JSON contracts before a renderer or platform backend is
selected.  The algorithms are also useful for headless gameplay tests.
"""
from array import array
from collections import deque
from dataclasses import dataclass, field
import heapq
import math
import time

from .data_types import variable


ATMOSPHERES = ("Dawn","Day","Sunset","Night","Fantasy","Dark fantasy","Mystic")

WEATHER_WIND = {
    "drizzle": (0.8, 0.0),
    "rain": (2.0, 0.0),
    "storm": (9.0, 2.0),
    "snow": (0.7, 0.0),
    "blizzard": (7.0, 2.0),
    "dust": (6.0, 1.0),
    "fog": (1.0, 0.0),
}

WEATHER_ZONE_KINDS = ("drizzle", "rain", "storm", "snow", "blizzard")
MAX_WEATHER_ZONES = 8
WEATHER_ZONE_LIMIT = 1_000_000

WEATHER_CONTROLS = {
    "intensity": ("Intensity", 0, 1, 1.0),
    "particles": ("Particle limit", 0, 32768, 8192),
    "wind_x": ("Wind X", -40, 40, None),
    "wind_z": ("Wind Z", -40, 40, None),
    "surface": ("Surface effect", 0, 1, 1.0),
    "friction_multiplier": ("Exposed friction multiplier", 0, 2, 1.0),
    "dry_seconds": ("Drying time (seconds)", 0, 86400, 0.0),
    "seed": ("Random seed", 0, 1000000, 42),
}

POST_CONTROLS = {
    'exposure': ('Exposure (EV)', -10, 10, 0),
    'bloom': ('Bloom strength', 0, 4, .2),
    'threshold': ('Bloom threshold', 0, 32, 1),
    'saturation': ('Saturation', 0, 2, 1),
    'contrast': ('Contrast', 0, 2, 1),
}


def _finite(value, label):
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        raise ValueError(f"{label} must be finite")
    return float(value)


def _text(value, label, limit=512):
    if not isinstance(value, str) or not value or len(value.encode('utf-8')) > limit or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError(f"{label} must be nonempty text")
    return value


def _relative_path(value, label):
    value = _text(value, label, 4096)
    parts = value.replace('\\', '/').split('/')
    if value.startswith('/') or ':' in parts[0] or '..' in parts or any(not part for part in parts):
        raise ValueError(f"{label} must stay inside the project")
    return value


def _finite_vector(value, size, label, minimum=None, maximum=None):
    if not isinstance(value, (list, tuple)) or len(value) != size:
        raise ValueError(f"{label} requires {size} numeric values")
    result = tuple(_finite(item, label) for item in value)
    if minimum is not None and any(item < minimum for item in result):
        raise ValueError(f"{label} contains a value below {minimum}")
    if maximum is not None and any(item > maximum for item in result):
        raise ValueError(f"{label} contains a value above {maximum}")
    return result


@dataclass
class TileMap:
    width: int
    height: int
    layers: dict = field(default_factory=dict)

    def __post_init__(self):
        if not 1 <= self.width <= 4096 or not 1 <= self.height <= 4096:
            raise ValueError("Tilemap dimensions must be between 1 and 4096")
        self.layers = {str(name): list(values) for name, values in self.layers.items()}
        for values in self.layers.values():
            if len(values) != self.width * self.height:
                raise ValueError("Tilemap layer size does not match dimensions")

    def _index(self, x, y):
        if not 0 <= x < self.width or not 0 <= y < self.height:
            raise IndexError("Tilemap cell is outside the map")
        return y * self.width + x

    def get(self, layer, x, y, default=-1):
        values = self.layers.get(layer)
        return default if values is None else values[self._index(x, y)]

    def set(self, layer, x, y, tile):
        if not isinstance(tile, int) or tile < -1:
            raise ValueError("Tile index must be -1 or a nonnegative integer")
        values = self.layers.setdefault(layer, [-1] * (self.width * self.height))
        values[self._index(x, y)] = tile

    def neighbors(self, x, y):
        return [(nx, ny) for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1))
                if 0 <= nx < self.width and 0 <= ny < self.height]


@dataclass
class SpriteStateMachine:
    states: dict
    current: str
    frame: int = 0
    elapsed: float = 0.0

    def __post_init__(self):
        if self.current not in self.states:
            raise ValueError("Sprite state does not exist")
        if not self.states or any(not isinstance(v, list) or not v for v in self.states.values()):
            raise ValueError("Sprite states require nonempty frame lists")

    def transition(self, state):
        if state not in self.states:
            raise ValueError(f"Unknown sprite state: {state}")
        if state != self.current:
            self.current, self.frame, self.elapsed = state, 0, 0.0

    def update(self, delta, fps=12.0):
        delta = _finite(delta, "Sprite delta")
        fps = _finite(fps, "Sprite fps")
        if delta < 0 or fps <= 0:
            raise ValueError("Sprite delta must be nonnegative and fps positive")
        self.elapsed += delta
        step = 1.0 / fps
        while self.elapsed >= step:
            self.elapsed -= step
            self.frame = (self.frame + 1) % len(self.states[self.current])
        return self.states[self.current][self.frame]


@dataclass(frozen=True)
class SortingLayer:
    name: str
    order: int = 0


@dataclass(frozen=True)
class RuntimeTexture:
    path: str
    width: int = 0
    height: int = 0
    filter: str = "linear"
    loaded: bool = False

    def load(self, width, height):
        if not self.path or self.path.startswith("/") or ".." in self.path.split("/"):
            raise ValueError("Runtime texture path must stay inside the project")
        if not 1 <= width <= 16384 or not 1 <= height <= 16384:
            raise ValueError("Runtime texture dimensions are outside the supported range")
        if self.filter not in ("nearest", "linear", "anisotropic"):
            raise ValueError("Unsupported texture filter")
        return RuntimeTexture(self.path, width, height, self.filter, True)


@dataclass
class PBRMaterial:
    base_color: tuple = (1.0, 1.0, 1.0, 1.0)
    metallic: float = 0.0
    roughness: float = 0.5
    normal_map: str = ""
    emission: tuple = (0.0, 0.0, 0.0)

    def validate(self):
        if len(self.base_color) != 4 or len(self.emission) != 3:
            raise ValueError("PBR colors require 4 and 3 channels")
        for value in (*self.base_color, *self.emission):
            _finite(value, "PBR color")
        if not 0 <= self.metallic <= 1 or not 0 <= self.roughness <= 1:
            raise ValueError("PBR metallic and roughness must be in [0, 1]")
        return self


@dataclass
class Light:
    kind: str = "point"
    color: tuple = (1.0, 1.0, 1.0)
    intensity: float = 1.0
    range: float = 10.0
    casts_shadow: bool = True

    def validate(self):
        if self.kind not in ("point", "directional", "spot") or len(self.color) != 3:
            raise ValueError("Unsupported light definition")
        if any(_finite(v, "Light color") < 0 for v in self.color) or self.intensity < 0 or self.range <= 0:
            raise ValueError("Light intensity/range must be positive")
        return self


@dataclass
class ShaderGraph:
    nodes: list = field(default_factory=list)
    edges: list = field(default_factory=list)

    def validate(self):
        ids = {node.get("id") for node in self.nodes}
        if None in ids or len(ids) != len(self.nodes) or len(self.nodes) > 4096:
            raise ValueError("Shader graph node IDs must be unique")
        outgoing = {node_id: [] for node_id in ids}
        for edge in self.edges:
            if not isinstance(edge, (list, tuple)) or len(edge) != 2 or edge[0] not in ids or edge[1] not in ids:
                raise ValueError("Shader graph edge references an unknown node")
            outgoing[edge[0]].append(edge[1])
        visiting, visited = set(), set()
        def visit(node_id):
            if node_id in visiting:
                raise ValueError("Shader graph contains a cycle")
            if node_id in visited:
                return
            visiting.add(node_id)
            for target in outgoing[node_id]:
                visit(target)
            visiting.remove(node_id); visited.add(node_id)
        for node_id in ids:
            visit(node_id)
        return self


@dataclass
class AnimationStateMachine:
    states: dict
    current: str
    blend: float = 0.0
    notifies: list = field(default_factory=list)

    def transition(self, state, blend=0.0):
        if state not in self.states:
            raise ValueError(f"Unknown animation state: {state}")
        if not 0 <= blend <= 1:
            raise ValueError("Animation blend must be in [0, 1]")
        self.current, self.blend = state, float(blend)

    def notify(self, time_position):
        return [event for event in self.notifies if event.get("time") == time_position and event.get("state") == self.current]


def solve_two_bone_ik(root, target, upper_length, lower_length):
    """Return a planar elbow position using a bounded two-bone IK solve."""
    root = tuple(_finite(v, "IK root") for v in root)
    target = tuple(_finite(v, "IK target") for v in target)
    if len(root) != 2 or len(target) != 2 or upper_length <= 0 or lower_length <= 0:
        raise ValueError("Two-bone IK requires positive lengths and 2D points")
    dx, dy = target[0] - root[0], target[1] - root[1]
    distance = min(max(math.hypot(dx, dy), abs(upper_length - lower_length)), upper_length + lower_length)
    angle = math.atan2(dy, dx)
    elbow_angle = math.acos(max(-1.0, min(1.0, (upper_length * upper_length + distance * distance - lower_length * lower_length) / (2 * upper_length * distance))))
    return (root[0] + upper_length * math.cos(angle + elbow_angle), root[1] + upper_length * math.sin(angle + elbow_angle))


@dataclass
class CinematicCamera:
    keyframes: list

    def evaluate(self, position):
        if not self.keyframes:
            raise ValueError("Cinematic camera requires keyframes")
        frames = sorted(self.keyframes, key=lambda item: item["time"])
        if any(not isinstance(item, dict) or "time" not in item or "value" not in item for item in frames):
            raise ValueError("Cinematic camera keyframes require time and value")
        if any(frames[index]["time"] >= frames[index + 1]["time"] for index in range(len(frames) - 1)):
            raise ValueError("Cinematic camera keyframe times must increase")
        if position <= frames[0]["time"]:
            return tuple(frames[0]["value"])
        if position >= frames[-1]["time"]:
            return tuple(frames[-1]["value"])
        for left, right in zip(frames, frames[1:]):
            if left["time"] <= position <= right["time"]:
                factor = (position - left["time"]) / (right["time"] - left["time"])
                return tuple(a + (b - a) * factor for a, b in zip(left["value"], right["value"]))
        raise AssertionError("Unreachable camera interpolation")


class NavigationGrid:
    def __init__(self, width, height, blocked=()):
        if type(width) is not int or type(height) is not int or not 1 <= width <= 4096 or not 1 <= height <= 4096:
            raise ValueError("Navigation grid dimensions must be between 1 and 4096")
        self.width, self.height = width, height
        try:
            self.blocked = {tuple(cell) for cell in blocked}
        except (TypeError, ValueError):
            raise ValueError("Navigation blocked cells must be coordinate pairs") from None
        if any(not isinstance(cell, (tuple, list)) or len(cell) != 2 or
               type(cell[0]) is not int or type(cell[1]) is not int or
               not (0 <= cell[0] < width and 0 <= cell[1] < height) for cell in self.blocked):
            raise ValueError("Navigation blocked cells must be inside the grid")

    def path(self, start, goal):
        if (not isinstance(start, (tuple, list)) or not isinstance(goal, (tuple, list)) or
                len(start) != 2 or len(goal) != 2 or
                any(type(value) is not int for value in (*start, *goal)) or
                not (0 <= start[0] < self.width and 0 <= start[1] < self.height) or
                not (0 <= goal[0] < self.width and 0 <= goal[1] < self.height)):
            raise ValueError("Navigation path endpoints must be inside the grid")
        start, goal = tuple(start), tuple(goal)
        if start in self.blocked or goal in self.blocked:
            return []
        queue, previous = deque([start]), {start: None}
        while queue:
            cell = queue.popleft()
            if cell == goal:
                result = []
                while cell is not None:
                    result.append(cell); cell = previous[cell]
                return result[::-1]
            x, y = cell
            for neighbor in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if 0 <= neighbor[0] < self.width and 0 <= neighbor[1] < self.height and neighbor not in self.blocked and neighbor not in previous:
                    previous[neighbor] = cell; queue.append(neighbor)
        return []


@dataclass
class AIController:
    state: str = "idle"
    target: str = ""
    home: tuple = (0, 0)

    def set_state(self, state):
        if state not in ("idle", "patrol", "chase", "flee", "attack"):
            raise ValueError("Unknown AI state")
        self.state = state


class WorldStreamer:
    def __init__(self, radius=1):
        if type(radius) is not int or not 0 <= radius <= 64:
            raise ValueError("World streaming radius must be between 0 and 64")
        self.radius, self.loaded = radius, set()

    def update(self, center, available):
        desired = {(x, y) for x, y in available if abs(x - center[0]) <= self.radius and abs(y - center[1]) <= self.radius}
        self.loaded = desired
        return sorted(desired)


class Inventory:
    def __init__(self, capacity=32):
        if type(capacity) is not int or not 0 <= capacity <= 65536:
            raise ValueError("Inventory capacity must be between 0 and 65536")
        self.capacity, self.items = capacity, {}

    def add(self, item, count=1):
        if not isinstance(item, str) or not item or type(count) is not int or count <= 0:
            raise ValueError("Inventory item/count is invalid")
        if item not in self.items and len(self.items) >= self.capacity:
            return False
        self.items[item] = self.items.get(item, 0) + count
        return True

    def remove(self, item, count=1):
        if not isinstance(item, str) or not item or type(count) is not int or count <= 0:
            raise ValueError("Inventory item/count is invalid")
        if self.items.get(item, 0) < count:
            return False
        self.items[item] -= count
        if not self.items[item]:
            del self.items[item]
        return True


@dataclass
class Combatant:
    health: float = 100.0
    shield: float = 0.0
    alive: bool = True

    def damage(self, amount):
        amount = _finite(amount, "Damage")
        if amount < 0:
            raise ValueError("Damage cannot be negative")
        absorbed = min(self.shield, amount); self.shield -= absorbed
        self.health -= amount - absorbed
        self.alive = self.health > 0
        return absorbed


@dataclass
class Quest:
    quest_id: str
    objectives: dict
    active: bool = False
    completed: bool = False

    def start(self):
        self.active, self.completed = True, False

    def progress(self, objective, amount=1):
        if not self.active or objective not in self.objectives:
            return False
        self.objectives[objective] = max(0, self.objectives[objective] - amount)
        self.completed = all(value == 0 for value in self.objectives.values())
        return self.completed


class Autosave:
    def __init__(self, interval=30.0):
        if interval <= 0 or not math.isfinite(interval):
            raise ValueError("Autosave interval must be positive")
        self.interval, self.elapsed, self.revision = interval, 0.0, 0

    def update(self, delta):
        self.elapsed += _finite(delta, "Autosave delta")
        if self.elapsed >= self.interval:
            self.elapsed %= self.interval; self.revision += 1; return True
        return False


class Replication:
    def __init__(self, authority="server"):
        if authority not in ("server", "owner", "client"):
            raise ValueError("Replication authority must be server, owner or client")
        self.authority, self.values, self.revision = authority, {}, 0

    def set(self, key, value, authority):
        if authority != self.authority:
            return False
        self.values[key] = value
        self.revision += 1
        return True

    def snapshot(self):
        return {"authority": self.authority, "revision": self.revision, "values": dict(self.values)}


class Profiler:
    def __init__(self):
        self.samples = {}
        self._active = {}

    def begin(self, name, now=None):
        if name in self._active:
            raise ValueError("Profile scope already active")
        self._active[name] = time.perf_counter() if now is None else now

    def end(self, name, now=None):
        if name not in self._active:
            raise ValueError("Profile scope is not active")
        stop = time.perf_counter() if now is None else now
        elapsed = stop - self._active.pop(name)
        self.samples[name] = self.samples.get(name, 0.0) + elapsed
        return elapsed


class PluginRegistry:
    def __init__(self):
        self.plugins = {}

    def register(self, name, version, nodes=()):
        if not isinstance(name, str) or not name or name in self.plugins:
            raise ValueError("Plugin name must be unique")
        if not isinstance(version, str) or not version:
            raise ValueError("Plugin version is required")
        self.plugins[name] = {"version": version, "nodes": list(nodes)}


class EditorDebugState:
    def __init__(self):
        self.breakpoints, self.watches, self.accessibility = set(), {}, {}

    def watch(self, name, value):
        self.watches[name] = value

    def breakpoint(self, node_id):
        self.breakpoints.add(_text(node_id, "Breakpoint node ID", 128))

    def clear_breakpoint(self, node_id):
        self.breakpoints.discard(node_id)

    def set_accessibility_label(self, node_id, label):
        if not label:
            raise ValueError("Accessibility label cannot be empty")
        self.accessibility[node_id] = label

    def delete_nodes(self, graph, selected):
        selected = set(selected)
        result = {**graph, "nodes": [node for node in graph.get("nodes", []) if node["id"] not in selected],
                  "links": [link for link in graph.get("links", []) if link["from"][0] not in selected and link["to"][0] not in selected]}
        return result

    def rename_node(self, graph, old_id, new_id):
        """Refactor a graph node ID and all endpoint references atomically."""
        _text(old_id, "Old node ID", 128); _text(new_id, "New node ID", 128)
        if old_id == new_id or new_id in {node.get("id") for node in graph.get("nodes", [])}:
            raise ValueError("New node ID must be unique")
        result = {**graph, "nodes": [], "links": []}
        for node in graph.get("nodes", []):
            copy = dict(node)
            if copy.get("id") == old_id:
                copy["id"] = new_id
            result["nodes"].append(copy)
        for link in graph.get("links", []):
            copy = dict(link)
            for endpoint in ("from", "to"):
                value = list(copy[endpoint])
                if value[0] == old_id:
                    value[0] = new_id
                copy[endpoint] = value
            result["links"].append(copy)
        if old_id in self.breakpoints:
            self.breakpoints.remove(old_id); self.breakpoints.add(new_id)
        if old_id in self.watches:
            self.watches[new_id] = self.watches.pop(old_id)
        return result


def weather_multiplier_valid(name, value):
    """Accept legacy numbers and typed numeric scene variables."""
    try:
        _text(name, "Weather intensity variable", 128)
        kind, _ = variable(value)
    except ValueError:
        return False
    return bool(name.strip()) and kind in ("float", "int")


def validate_weather_zones(zones):
    if not isinstance(zones, list) or len(zones) > MAX_WEATHER_ZONES:
        raise ValueError(f"Weather zones must be a list of up to {MAX_WEATHER_ZONES} rectangles")
    for index, zone in enumerate(zones, 1):
        label = f"Weather zone {index}"
        if not isinstance(zone, dict) or zone.keys() - {"min", "max", "dry_seconds", "surface"}:
            raise ValueError(f"{label} expects min, max, dry_seconds and optional surface")
        for key in ("min", "max"):
            point = zone.get(key)
            if not isinstance(point, list) or len(point) != 2 or not all(
                type(v) in (int, float) and -WEATHER_ZONE_LIMIT <= v <= WEATHER_ZONE_LIMIT for v in point
            ):
                raise ValueError(f"{label} {key} needs [X, Z] between {-WEATHER_ZONE_LIMIT} and {WEATHER_ZONE_LIMIT}")
        # The renderer and contact queries compare single-precision world coordinates.
        low, high = array("f", zone["min"]), array("f", zone["max"])
        if low[0] >= high[0] or low[1] >= high[1]:
            raise ValueError(f"{label} min must be below max on both axes at float32 precision")
        for key in ("dry_seconds", "surface"):
            if key == "surface" and key not in zone:
                continue
            value = zone.get(key)
            _, minimum, maximum, _ = WEATHER_CONTROLS[key]
            if type(value) not in (int, float) or not minimum <= value <= maximum:
                raise ValueError(f"{label} {key} must be between {minimum} and {maximum}")


def _validate_weather(weather, variables):
    if not isinstance(weather, dict):
        raise ValueError("features.3d.weather must be an object")
    kind = weather.get("kind")
    if not isinstance(kind, str) or kind not in WEATHER_WIND:
        raise ValueError("Unknown weather kind")
    if "zones" in weather:
        validate_weather_zones(weather["zones"])
        if weather["zones"] and kind not in WEATHER_ZONE_KINDS:
            raise ValueError("Weather zones require rain or snow")
    for key, (label, low, high, _) in WEATHER_CONTROLS.items():
        if key not in weather:
            continue
        value = weather[key]
        if key in ("particles", "seed") and type(value) is not int:
            raise ValueError(f"Weather {key} must be an integer")
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError(f"Weather {label.lower()} must be between {low} and {high}")
    lightning = weather.get("lightning", False)
    if type(lightning) is not bool or (lightning and kind != "storm"):
        raise ValueError("Weather lightning must be boolean and can only be enabled for storms")
    if "intensity_variable" in weather:
        name = _text(weather["intensity_variable"], "Weather intensity variable", 128)
        if not isinstance(variables, dict) or not weather_multiplier_valid(name, variables.get(name)):
            raise ValueError("Weather intensity variable must reference a numeric scene variable")


def validate_emitter_profile(effect):
    if "field" in effect:
        *_, radius, strength = _finite_vector(effect["field"], 5, "Particle field", -1_000_000, 1_000_000)
        if radius <= 0 or abs(strength) > 100:
            raise ValueError("Particle field requires a positive radius and strength within ±100")
    if "sheet" in effect:
        _text(effect["sheet"], "Particle sprite sheet ID", 48)
    if "fps" in effect and ("sheet" not in effect or not 0 < _finite(effect["fps"], "Particle fps") <= 240):
        raise ValueError("Particle fps requires a sheet and a rate above 0 up to 240")
    burst = effect.get("burst", 0)
    if type(burst) is not int or not 0 <= burst <= 512:
        raise ValueError("Particle burst must be an integer between 0 and 512")
    if "acceleration" in effect:
        _finite_vector(effect["acceleration"], 3, "Particle acceleration", -100, 100)
    for key, limit in (("size_curve", 10), ("opacity_curve", 1)):
        if key not in effect:
            continue
        samples = effect[key]
        if not isinstance(samples, list) or not 2 <= len(samples) <= 16:
            raise ValueError(f"Particle {key} requires 2 to 16 samples")
        _finite_vector(samples, len(samples), f"Particle {key}", 0, limit)
    if "floor_y" in effect and abs(_finite(effect["floor_y"], "Particle floor_y")) > 1_000_000:
        raise ValueError("Particle floor_y must be within ±1000000")
    if "bounce" in effect and ("floor_y" not in effect or not 0 <= _finite(effect["bounce"], "Particle bounce") <= 1):
        raise ValueError("Particle bounce requires floor_y and a value between 0 and 1")


def validate_feature_document(document):
    """Validate optional scene feature sections without changing old projects.

    These contracts deliberately remain JSON-first so the editor, headless
    runtime and exported game reject the same malformed authored metadata.
    """
    if not isinstance(document, dict):
        raise ValueError("Feature document must be an object")
    sections = document.get("features", {})
    if not isinstance(sections, dict):
        raise ValueError("features must be an object")
    allowed = {"2d", "3d", "gameplay", "editor"}
    if set(sections) - allowed:
        raise ValueError("Unknown feature section")
    for name, value in sections.items():
        if not isinstance(value, dict):
            raise ValueError(f"features.{name} must be an object")
    two_d = sections.get("2d", {})
    if "tilemap" in two_d:
        tilemap = two_d["tilemap"]
        if not isinstance(tilemap, dict):
            raise ValueError("features.2d.tilemap must be an object")
        width, height = tilemap.get("width"), tilemap.get("height")
        if type(width) is not int or type(height) is not int or not 1 <= width <= 4096 or not 1 <= height <= 4096:
            raise ValueError("features.2d.tilemap dimensions are invalid")
        layers = tilemap.get("layers", {})
        if not isinstance(layers, dict):
            raise ValueError("features.2d.tilemap.layers must be an object")
        for layer, values in layers.items():
            _text(layer, "Tilemap layer name", 128)
            if not isinstance(values, list) or len(values) != width * height or any(type(tile) is not int or tile < -1 for tile in values):
                raise ValueError(f"Tilemap layer {layer} must contain width*height tile indices")
        textures = tilemap.get("runtime_textures", [])
        if not isinstance(textures, list) or len(textures) > 1024:
            raise ValueError("features.2d.tilemap.runtime_textures must be an array")
        for path in textures:
            _relative_path(path, "Runtime texture path")
        sorting = tilemap.get("sorting_layers", [])
        if not isinstance(sorting, list) or len(sorting) > 256:
            raise ValueError("features.2d.tilemap.sorting_layers must be an array")
        names = set()
        for layer in sorting:
            if not isinstance(layer, dict) or set(layer) - {"name", "order"} or "name" not in layer or type(layer.get("order", 0)) is not int:
                raise ValueError("Invalid tilemap sorting layer")
            _text(layer["name"], "Sorting layer name", 48)
            if layer["name"] in names or not -1000000 <= layer["order"] <= 1000000:
                raise ValueError("Duplicate or out of range sorting layer")
            names.add(layer["name"])
    if "runtime_textures" in two_d:
        for path in two_d["runtime_textures"]:
            _relative_path(path, "Runtime texture path")

    three_d = sections.get("3d", {})
    if "weather" in three_d:
        _validate_weather(three_d["weather"], document.get("variables", {}))
    if "lod" in three_d:
        lod=three_d["lod"]
        if not isinstance(lod,dict) or not isinstance(lod.get("models"),dict) or not 0<=_finite(lod.get("radius",25),"Model LOD radius")<=10000:
            raise ValueError("Invalid distance-based model detail")
        pixels=lod.get("screen_pixels",{})
        if (not isinstance(pixels,dict) or not pixels.keys()<=lod["models"].keys() or
                any(not 0<_finite(n,"LOD pixel threshold")<=16384 for n in pixels.values()) or
                not .25<=_finite(lod.get("pixel_bias",1),"LOD threshold multiplier")<=3 or
                not 0<=_finite(lod.get("hysteresis",.08),"LOD hysteresis")<=.4 or
                type(lod.get("front_to_back",False)) is not bool or type(lod.get("enhance_near",False)) is not bool):
            raise ValueError("Invalid screen-space model detail")
        for near,far in lod["models"].items():
            _relative_path(near,"High-detail model")
            _relative_path(far,"Low-detail model")
    if "atmosphere" in three_d:
        air=three_d["atmosphere"]
        if not isinstance(air,dict) or air.get("preset","Dawn") not in ATMOSPHERES:
            raise ValueError("Unknown sky preset")
        if not 0 <= _finite(air.get("fog",1),"Fog density") <= 8:
            raise ValueError("Fog density must be between 0 and 8")
        cycle=_finite(air.get("cycle_seconds",0),"Day length")
        if cycle and not 1 <= cycle <= 86400:
            raise ValueError("Day length must be zero or between 1 and 86400 seconds")
    if "presentation" in three_d:
        opts=three_d["presentation"]
        if (not isinstance(opts,dict) or type(opts.get("fps",60)) is not int or not 1<=opts.get("fps",60)<=240
                or type(opts.get("vsync",True)) is not bool or type(opts.get("play_settings",False)) is not bool):
            raise ValueError("Invalid game presentation settings")
    if "wind" in three_d:
        wind = three_d["wind"]
        if not isinstance(wind, dict):
            raise ValueError("Wind requires a tag, strength and speed")
        _text(wind.get("tag", "wind"), "Wind entity tag", 128)
        for key, default, limit in (("strength", .08, 2), ("speed", 2.4, 100)):
            if not 0 <= _finite(wind.get(key, default), key) <= limit:
                raise ValueError(f"Wind {key} must be between 0 and {limit}")
    if "post_process" in three_d:
        post = three_d["post_process"]
        if not isinstance(post, dict):
            raise ValueError("Post processing must be an object")
        for key in ("enabled", "fxaa", "taa"):
            if key in post and type(post[key]) is not bool:
                raise ValueError(f"Post processing {key} must be boolean")
        for key, (label, low, high, default) in POST_CONTROLS.items():
            if not low <= _finite(post.get(key, default), label) <= high:
                raise ValueError(f"{label} must be between {low} and {high}")
    if "environment" in three_d:
        environment=three_d["environment"]
        if not isinstance(environment,dict):
            raise ValueError("Sky environment must be an object")
        _relative_path(environment.get("atlas"),"Reflection probe atlas")
        _finite_vector(environment.get("position"),3,"Reflection probe position")
        for key in ("scale","intensity"):
            if _finite(environment.get(key),key)<0: raise ValueError("Negative lighting intensity")
        if type(environment.get("visible")) is not bool: raise ValueError("Sky visibility must be boolean")
    pbr = three_d.get("pbr")
    if pbr is not None:
        if not isinstance(pbr, dict):
            raise ValueError("features.3d.pbr must be an object")
        _finite_vector(pbr.get("base_color", [1, 1, 1, 1]), 4, "PBR base_color", 0, 1)
        _finite_vector(pbr.get("emission", [0, 0, 0]), 3, "PBR emission", 0)
        for key in ("metallic", "roughness"):
            value = _finite(pbr.get(key, 0.0 if key == "metallic" else 0.5), f"PBR {key}")
            if not 0 <= value <= 1:
                raise ValueError(f"PBR {key} must be between 0 and 1")
        if pbr.get("normal_map"):
            _relative_path(pbr["normal_map"], "PBR normal map")
    effects=three_d.get("effects",[])
    if not isinstance(effects,list) or len(effects)>32:
        raise ValueError("A scene supports up to 32 effects")
    effect_ids=set()
    sheet_ids = None
    for effect in effects:
        if not isinstance(effect,dict) or effect.get("kind") not in ("emitter","trail","decal","fog"):
            raise ValueError("Invalid scene effect")
        name=_text(effect.get("id"),"Effect ID")
        if name in effect_ids: raise ValueError("Duplicate effect ID")
        effect_ids.add(name)
        _text(effect.get("entity"),"Effect anchor")
        if type(effect.get("seed", 42)) is not int or not 0 <= effect.get("seed", 42) <= 1_000_000:
            raise ValueError("Effect seed must be an integer between 0 and 1000000")
        _finite_vector(effect.get("color",[1,.48,.12]),3,"Effect RGB",0,10)
        validate_emitter_profile(effect)
        if "sheet" in effect:
            if sheet_ids is None:
                from . import sprites
                sheet_ids = {sprite["id"] for sprite in sprites.scene_assets(document)}
            if effect["sheet"] not in sheet_ids:
                raise ValueError(f"Unknown particle sprite sheet: {effect['sheet']}")
        for key,lo,hi,default in (("radius",.01,100,.3),("opacity",0,1,.75),("rate",0,256,24),("lifetime",.05,20,1.5),
                                  ("speed",0,100,2),("gravity",-100,100,1),("softness",0,10,.3),("density",0,10,1)):
            if not lo<=_finite(effect.get(key,default),key)<=hi:
                raise ValueError(f"Effect {name}: invalid {key}")
    if "reflections" in three_d:
        reflection=three_d["reflections"]
        if (not isinstance(reflection,dict) or reflection.get("mirror_divisor",2) not in (1,2,4)
                or type(reflection.get("water_fresnel",False)) is not bool
                or type(reflection.get("refresh_hz",0)) is not int or not 0<=reflection.get("refresh_hz",0)<=240):
            raise ValueError("Invalid reflection quality")
        if not isinstance(reflection,dict):
            raise ValueError("Reflection settings must be an object")
        _text(reflection.get("entity"),"Reflective entity")
        for key in ("planar","ssr"):
            if type(reflection.get(key,True)) is not bool:
                raise ValueError(f"Reflection {key} must be boolean")
        for key,lo,hi,default in (("strength",0,1,.85),("temporal",0,.95,.75),("thickness",.005,.5,.08)):
            if not lo<=_finite(reflection.get(key,default),key)<=hi:
                raise ValueError(f"Invalid reflection {key}")
    if "water" in three_d:
        water=three_d["water"]
        if not isinstance(water,dict) or water.get("mode") not in ("Gerstner","FFT"):
            raise ValueError("Invalid water wave model")
        _text(water.get("entity"),"Water surface entity")
        if not 0<=_finite(water.get("bed_depth_range",0),"Baked water depth range")<=1000:
            raise ValueError("Invalid baked water depth range")
        for key,minimum,maximum in (("period",.3,100),("extent",.5,250),("amplitude",0,10),("speed",0,8),("foam",0,2),("draft",.01,5)):
            if not minimum <= _finite(water.get(key),key) <= maximum:
                raise ValueError(f"Water {key} outside its supported range")
        if type(water.get("seed")) is not int or not 0 <= water["seed"] <= 1000000:
            raise ValueError("Invalid water spectrum seed")
        if not isinstance(water.get("bodies"),list) or not all(isinstance(i,str) for i in water["bodies"]):
            raise ValueError("Invalid floating body IDs")
    if "shadows" in three_d:
        settings = three_d["shadows"]
        if not isinstance(settings,dict) or type(settings.get("debug",0)) is not int or settings.get("debug",0) not in range(3):
            raise ValueError("Invalid shadow debugger mode")
        if (settings.get("resolution",512) not in (256,512,1024) or type(settings.get("soft_filter",False)) is not bool
                or type(settings.get("refresh_hz",0)) is not int or not 0<=settings.get("refresh_hz",0)<=240):
            raise ValueError("Invalid cascade quality")
        if not .5 <= _finite(settings.get("distance",40),"Shadow distance") <= 2000 or not 0 <= _finite(settings.get("bias",.0006),"Shadow bias") <= .1:
            raise ValueError("Shadow distance or bias out of range")
    light_budget = three_d.get("light_budget", 4)
    if type(light_budget) is not int or not 1 <= light_budget <= 32:
        raise ValueError("Active light budget must be an integer from 1 to 32")
    lights = three_d.get("lights", [])
    if not isinstance(lights, list) or len(lights) > 1024:
        raise ValueError("features.3d.lights must be an array")
    for light in lights:
        if not isinstance(light, dict) or light.get("kind", "point") not in ("point", "directional", "spot"):
            raise ValueError("Unsupported light definition")
        _finite_vector(light.get("color", [1, 1, 1]), 3, "Light color", 0)
        if _finite(light.get("intensity", 1), "Light intensity") < 0 or _finite(light.get("range", 10), "Light range") <= 0:
            raise ValueError("Light intensity/range must be positive")
        for key in ("position", "direction"):
            if key in light:
                _finite_vector(light[key], 3, f"Light {key}")
        if light.get("kind")=="spot" and not 1 <= _finite(light.get("angle",30),"Spot half-angle") <= 89:
            raise ValueError("Spot half-angle must be between 1 and 89 degrees")
        if "casts_shadow" in light and type(light["casts_shadow"]) is not bool:
            raise ValueError("Light casts_shadow must be boolean")
    shader = three_d.get("shader_graph")
    if shader is not None:
        if not isinstance(shader, dict):
            raise ValueError("features.3d.shader_graph must be an object")
        if shader.get("version") == 1:
            from .surface_graph import compile_surface, validate_surface_bindings
            compile_surface(shader)
            validate_surface_bindings(shader, document)
        ShaderGraph(shader.get("nodes", []), shader.get("edges", [])).validate()
    animation = three_d.get("animation")
    if animation is not None:
        if not isinstance(animation, dict):
            raise ValueError("features.3d.animation must be an object")
        notifies = animation.get("notifies", [])
        if not isinstance(notifies, list) or len(notifies) > 4096:
            raise ValueError("features.3d.animation.notifies must be an array")
        for notify in notifies:
            if not isinstance(notify, dict) or set(notify) - {"clip", "name", "time"} or not all(key in notify for key in ("clip", "name", "time")):
                raise ValueError("Animation notify requires clip, name and time")
            _text(notify["clip"], "Animation notify clip")
            _text(notify["name"], "Animation notify name")
            if _finite(notify["time"], "Animation notify time") < 0:
                raise ValueError("Animation notify time must be nonnegative")
        states = animation.get("states")
        if states is not None:
            if not isinstance(states, dict) or not states:
                raise ValueError("features.3d.animation.states must be a nonempty object")
            for state, definition in states.items():
                _text(state, "Animation state", 128)
                if isinstance(definition, str):
                    _text(definition, "Animation state clip")
                elif isinstance(definition, dict):
                    if set(definition) - {"clip", "loop", "speed"} or "clip" not in definition:
                        raise ValueError("Animation state requires clip, loop and speed fields")
                    _text(definition["clip"], "Animation state clip")
                    if type(definition.get("loop", True)) is not bool:
                        raise ValueError("Animation state loop must be boolean")
                    _finite(definition.get("speed", 1.0), "Animation state speed")
                else:
                    raise ValueError("Animation state must be a clip string or object")
    if "cinematic_camera" in three_d:
        camera = three_d["cinematic_camera"]
        if not isinstance(camera, list) or any(not isinstance(key, dict) or "time" not in key or "value" not in key for key in camera):
            raise ValueError("Invalid cinematic camera keyframes")
        for key in camera:
            _finite(key["time"], "Camera keyframe time")
            _finite_vector(key["value"], 3, "Camera keyframe value")

    gameplay = sections.get("gameplay", {})
    if "navigation" in gameplay:
        nav = gameplay["navigation"]
        if not isinstance(nav, dict) or not isinstance(nav.get("grid"), list) or len(nav["grid"]) != 2:
            raise ValueError("Gameplay navigation requires a two dimensional grid")
        NavigationGrid(nav["grid"][0], nav["grid"][1], nav.get("blocked", ()))
    if "ai" in gameplay:
        ai = gameplay["ai"]
        if not isinstance(ai, dict) or ai.get("state", "idle") not in ("idle", "patrol", "chase", "flee", "attack"):
            raise ValueError("Unknown AI state")
    if "world_streaming" in gameplay:
        stream = gameplay["world_streaming"]
        if not isinstance(stream, dict):
            raise ValueError("Gameplay world_streaming must be an object")
        WorldStreamer(stream.get("radius", 1))
        for field in ("cache_mib", "prefetch_mib", "upload_mib_per_frame"):
            budget = stream.get(field, 0)
            if type(budget) is not int or not 0 <= budget <= 512:
                raise ValueError(f"World streaming {field} must be an integer from 0 to 512")
        def valid_cell(cell):
            return isinstance(cell, list) and len(cell) == 2 and all(type(v) is int for v in cell)
        chunks = stream.get("chunks", [])
        if not isinstance(chunks, list) or len(chunks) > 65536 or not all(map(valid_cell, chunks)):
            raise ValueError("World streaming chunks require integer cell pairs")
        assignments = stream.get("entity_cells", {})
        if not isinstance(assignments, dict) or len(assignments) > 65536:
            raise ValueError("World streaming entity_cells must map entity IDs to cells")
        if assignments:
            available = set(map(tuple, chunks))
            entities = {e.get("id") for e in document.get("entities", []) if isinstance(e, dict)}
            for entity, cell in assignments.items():
                if entity not in entities or not valid_cell(cell) or tuple(cell) not in available:
                    raise ValueError("World streaming requires an existing entity and a declared chunk")
    if "inventory" in gameplay:
        inventory = gameplay["inventory"]
        if not isinstance(inventory, dict):
            raise ValueError("Gameplay inventory must be an object")
        Inventory(inventory.get("capacity", 32))
    if "autosave" in gameplay:
        autosave = gameplay["autosave"]
        if not isinstance(autosave, dict):
            raise ValueError("Gameplay autosave must be an object")
        Autosave(autosave.get("interval", 30.0))
    if "replication" in gameplay:
        replication = gameplay["replication"]
        if not isinstance(replication, dict):
            raise ValueError("Gameplay replication must be an object")
        Replication(replication.get("authority", "server"))
    if "profiling" in gameplay and type(gameplay["profiling"]) is not bool:
        raise ValueError("Gameplay profiling must be boolean")
    editor = sections.get("editor", {})
    for key in ("ime", "debugger", "profiler", "accessibility"):
        if key in editor and type(editor[key]) is not bool and not isinstance(editor[key], dict):
            raise ValueError(f"features.editor.{key} must be boolean or an object")
    return document
