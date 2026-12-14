from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from copy import deepcopy
import yaml

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Port:
    name: str
    type: str
    default: object = None


@dataclass(frozen=True)
class NodeSpec:
    id: int
    name: str
    category: int
    kind: str
    inputs: tuple[Port, ...]
    outputs: tuple[Port, ...]
    function: str = ""
    context: bool = False
    event: str = ""
    variable_type: str = ""
    variable_access: str = ""
    function_id: int = 0
    event_id: int = 0
    component_id: int = 0
    component_operation: str = ''
    component_field: int = 0
    variable_scope: str = ''
    user_type: str = ''
    workflow: str = 'shared'
    collection_type: str = ''
    collection_operation: str = ''

    @property
    def data_inputs(self):
        return tuple(p for p in self.inputs if p.type != "exec")

    @property
    def constant_inputs(self):
        return self.event in ('timer', 'custom', 'persistence', 'scene_failure', 'physics', 'animation_finished', 'animation_notify', 'entity_lifecycle', 'input') or self.event.startswith('ui_')


@lru_cache(maxsize=1)
def _registry_document(source):
    # Cache by contents so edits to project registries take effect on the next load.
    return yaml.load(source, Loader=getattr(yaml, 'CSafeLoader', yaml.SafeLoader))


class Registry:
    def __init__(self, path=None):
        source = Path(path or ROOT / "nodes/registry.yaml").read_text("utf-8")
        base = _compiler_registry(source)
        self.categories = base.categories.copy()
        self.families = base.families.copy()
        self.nodes = base.nodes.copy()
        # Frozen descriptors can be shared except for editable list/dict defaults.
        for node_id in base.mutable_defaults:
            node = self.nodes[node_id]
            self.nodes[node_id] = replace(node, inputs=_copy_defaults(node.inputs),
                                         outputs=_copy_defaults(node.outputs))
        self.event_definitions = []
        self.component_definitions = []

    def _load(self, source):
        data = _registry_document(source)
        self.categories = deepcopy(data["categories"])
        self.nodes = {}
        self.families = {}
        self.mutable_defaults = []
        self.event_definitions = []
        self.component_definitions = []
        definitions = list(data["nodes"])
        for family in data.get('families', []):
            for type_name in family['types']:
                variant = dict(data['type_variants'][type_name], type=type_name)
                def expand(value):
                    if isinstance(value, dict):
                        return {k: expand(v) for k, v in value.items()}
                    if isinstance(value, list):
                        return [expand(v) for v in value]
                    if value == '$default':
                        return deepcopy(variant['default'])
                    return value.format_map(variant) if isinstance(value, str) else value
                for template in family['nodes']:
                    definition = expand(template)
                    definition['id'] = template['id'] + variant['offset']
                    self.families[definition['id']] = template['name'].replace('{label}', '').replace('  ', ' ').strip()
                    definitions.append(definition)
        for n in definitions:
            n = dict(n)
            for side in ("inputs", "outputs"):
                n[side] = tuple(Port(**deepcopy(p)) for p in n.get(side, []))
            spec = NodeSpec(**n)
            if spec.workflow not in ('shared', '2d', '3d'):
                raise ValueError(f'Unknown node workflow: {spec.workflow}')
            if spec.id in self.nodes:
                raise ValueError(f"Duplicate stable node type ID {spec.id}")
            self.nodes[spec.id] = spec
            if any(isinstance(p.default, (list, dict)) for p in spec.inputs + spec.outputs):
                self.mutable_defaults.append(spec.id)

    def __getitem__(self, key):
        return self.nodes[int(key)]

    def by_name(self, name):
        return next(n for n in self.nodes.values() if n.name == name)


def _copy_defaults(ports):
    return tuple(replace(port, default=deepcopy(port.default))
                 if isinstance(port.default, (list, dict)) else port for port in ports)


@lru_cache(maxsize=1)
def _compiler_registry(source):
    """Compiler-only read-only registry. Editor registries stay independent."""
    registry = Registry.__new__(Registry)
    registry._load(source)
    return registry


def compiler_registry():
    return _compiler_registry((ROOT / 'nodes/registry.yaml').read_text('utf-8'))
