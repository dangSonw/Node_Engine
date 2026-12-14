"""Lower NodeSCP shorthand to ordinary editor operations without executing text."""
import ast
from bisect import bisect_right, insort
from collections import defaultdict
from graphlib import CycleError, TopologicalSorter
import re

from editor.core.data_types import literal_valid
from editor.core.script_library import OPERATIONS as MATH
from editor.core.switches import node_spec


# IDs are stable even when a project's function has the same display name.
ALIASES = {
    'get': 3004, 'set': 3005, 'label': 3060, 'time': 5002, 'dt': 5001,
    'wave': 4140, 'osc': 4141, 'damp': 4142, 'ease': 4143, 'phase': 4144,
    'tween': 18018, 'move': 9015, 'mix3': 4028,
    'v2': 4080, 'v3': 4020, 'v4': 4090, 'pos': 9002, 'rot': 9007, 'scale': 9005,
    'clip': 13002, 'blend': 13015, 'frame': 14104, 'sprite': 14111,
    'light': 14113, 'ripple': 14114, 'sound': 17001,
    'show': 18004, 'text': 18005, 'value': 18007, 'style': 18014,
    'place': 18015, 'size': 18016, 'state': 18017, 'click': 18101, 'change': 18102,
    'press': 10011,
    'loaded': 1019, 'mount': 18001, 'exists': 18003, 'enable': 18011,
    'castRay': 11031, 'castSphere': 11032, 'castBox': 11033, 'castCapsule': 11034,
    'impulse': 11015, 'force': 11014, 'torque': 11016, 'setLinvel': 11010,
    'setAngvel': 11012, 'lookAt': 15012, 'follow': 15013, 'fov': 15008,
    'tint': 14005, 'opacity': 14007, 'gain': 17013, 'volume': 17007,
    'reload': 7005, 'scene': 7004, 'select': 2100, 'save': 23006, 'load': 23007,
    'linvel': 11011, 'angvel': 11013, 'setGravityScale': 11017, 'setDamping': 11018,
    'wakeUp': 11019, 'sleep': 11020, 'setGravity': 11027, 'setMass': 11008,
    'moveKinematic': 11030, 'overlapSphere': 11029, 'overlapBox': 11035, 'overlapCapsule': 11036,
}
ALIAS_IDS = {name.casefold(): value for name, value in ALIASES.items()}
SCHEMA = dict(example="rise=wave(time(),2); update>>pos('player',[0,rise,0])",
              function="In a mixed edit: def bob(t,speed=2): return wave(t,speed)*.15\nupdate>>pos('player',[0,bob(time()),0])",
              edit="rise.amplitude=.5", aliases=ALIASES, max_chars=16384,
              syntax="operations string or graph operation. Call n<ID>(...) or a node name without spaces. "
                     "ID.port selects an output or assigns an input. Use ref('id-with-dashes') for existing IDs. "
                     "Use and/or/not for logic and (press('reset'),click('hud','reset'))>>sets(score=0,lives=3) "
                     "to share a chain of variable writes. var.score reuses a typed reader. "
                     "get and set accept type and scope keywords. Use vars(score=0) in scene edits. "
                     "In a mixed draft, hud.button('go','Play')>>sets(score=0) adds a click handler.")


def key(name):
    return ''.join(c for c in name.casefold() if c.isalnum())


def select_port(ports, name, label):
    matches = [p for p in ports if name is None or key(p.name) == key(name)]
    if len(matches) != 1:
        raise ValueError(f'{label}: choose one of {[p.name for p in ports]}')
    return matches[0]


class GraphText:
    def __init__(self, graph, registry, removed, limit, variables=None):
        self.registry = registry
        self.limit = limit
        self.removed = removed
        self.operations = []
        self.created = {}
        self.nodes = {str(n['id']): n for n in graph['nodes']}
        self.sources = {tuple(w['to']): w['from'] for w in graph['links']}
        self.names = None
        self.serial = defaultdict(int)
        self.variables = variables or {}
        self.readers = {}
        self.accessors = None

    def emit(self, op, **fields):
        if len(self.operations) >= self.limit:
            raise ValueError('Split the batch into at most 512 expanded operations')
        self.operations.append(dict(op=op, **fields))

    def resolve(self, name):
        name = key(name)
        if re.fullmatch(r'n[0-9]+', name):
            return self.registry[int(name[1:])]
        if name in ALIAS_IDS:
            return self.registry[ALIAS_IDS[name]]
        if self.names is None:
            self.names = defaultdict(list)
            for spec in self.registry.nodes.values():
                self.names[key(spec.name)].append(spec)
        matches = self.names[name]
        if len(matches) != 1:
            raise ValueError(f'Unknown or ambiguous node {name}. Use nodes.search and n<ID>(...)')
        return matches[0]

    def reference(self, expr):
        if isinstance(expr, ast.Name):
            nid = expr.id
        elif (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id == 'ref'
              and len(expr.args) == 1 and not expr.keywords and isinstance(expr.args[0], ast.Constant)
              and isinstance(expr.args[0].value, str)):
            nid = expr.args[0].value
        else:
            raise ValueError("Expected a node ID or ref('id')")
        if nid not in self.nodes:
            raise ValueError(f'Unknown node ID {nid}')
        return nid

    def endpoint(self, expr, *, target=False, data=False, assign=None):
        selector = None
        if (data and isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name)
                and expr.value.id == 'var' and 'var' not in self.nodes):
            # Multiple uses of a variable share a reader. The compiler emits
            # a read at each use, including after writes in an action chain.
            if expr.attr not in self.readers:
                self.readers[expr.attr] = self.add('get', [ast.Constant(expr.attr)], [], None)
            return [self.readers[expr.attr], 'Value']
        if isinstance(expr, ast.Attribute):
            selector, expr = expr.attr, expr.value
        nid = self.expression(expr, assign)
        spec = node_spec(self.registry, self.nodes[nid])
        ports = spec.inputs if target else spec.outputs
        candidates = [p for p in ports if (p.type != 'exec') == data]
        if target and not selector and any(p.name == 'In' for p in candidates):
            selector = 'In'
        return [nid, select_port(candidates, selector, nid).name]

    def data(self, expr, port):
        if (port.type == 'bool' and isinstance(expr, ast.Name) and expr.id in ('true', 'false')
                and expr.id not in self.nodes):
            return expr.id == 'true', None
        # A vector of literals stays inline. Only dynamic components need a node.
        try:
            literal = ast.literal_eval(expr)
        except (ValueError, TypeError):
            if isinstance(expr, ast.List) and port.type in ('vec2', 'vec3', 'vec4'):
                if len(expr.elts) != int(port.type[-1]):
                    raise ValueError(f'{port.name} expects {port.type}')
                nid = self.add('v' + port.type[-1], expr.elts, [], None)
                return None, [nid, 'Value']
            return None, self.endpoint(expr, data=True)
        if not literal_valid(literal, port.type, getattr(self.registry, 'type_schema', None)):
            raise ValueError(f'{port.name} expects {port.type}')
        return literal, None

    def variable_spec(self, name, args, keywords):
        options = {}
        forwarded = []
        for arg in keywords:
            if arg.arg in ('type', 'scope'):
                if arg.arg in options or not isinstance(arg.value, ast.Constant) or not isinstance(arg.value.value, str):
                    raise ValueError('Use one literal string per variable type or scope')
                options[arg.arg] = arg.value.value
            else:
                forwarded.append(arg)
        access = 'read' if name == 'get' else 'write'
        scope = options.get('scope', '')
        literal = args[0] if args else next((a.value for a in forwarded if a.arg == 'name'), None)
        declaration = None
        if scope in ('', 'scene') and isinstance(literal, ast.Constant) and isinstance(literal.value, str):
            declaration = self.variables.get(literal.value)
        default_type = declaration['type'] if isinstance(declaration, dict) and 'type' in declaration else 'float'
        value_type = options.get('type', default_type)
        if scope == '' and value_type == 'float':
            return self.registry[ALIAS_IDS[name]], forwarded
        if self.accessors is None:
            self.accessors = {(s.variable_access, s.variable_type, s.variable_scope): s
                              for s in self.registry.nodes.values() if s.category == 3 and s.variable_access}
        spec = self.accessors.get((access, value_type, scope))
        if spec is None:
            raise ValueError(f'No {name} operation for type {value_type} in scope {scope!r}')
        return spec, forwarded

    def add(self, name, args, keywords, nid):
        if key(name) in ('get', 'set'):
            spec, keywords = self.variable_spec(key(name), args, keywords)
        else:
            spec = self.resolve(name)
        ports = spec.data_inputs
        if len(args) > len(ports):
            raise ValueError(f'{spec.name} accepts {len(ports)} data inputs')
        assigned = list(zip(ports, args))
        for arg in keywords:
            if arg.arg is None:
                raise ValueError('Use named inputs instead of **kwargs')
            assigned.append((select_port(ports, arg.arg, spec.name), arg.value))
        if len({port.name for port, _ in assigned}) != len(assigned):
            raise ValueError(f'Duplicate input on {spec.name}')
        values, sources = {}, {}
        for port, expr in assigned:
            value, source = self.data(expr, port)
            if source:
                sources[port.name] = source
            else:
                values[port.name] = value
        if nid is None:
            i = self.serial[spec.id] + 1
            while f'n{spec.id}_{i}' in self.nodes or f'n{spec.id}_{i}' in self.removed:
                i += 1
            self.serial[spec.id] = i
            nid = f'n{spec.id}_{i}'
        if nid in self.nodes or nid in self.removed:
            raise ValueError(f'Use a fresh node ID instead of {nid}')
        self.emit('node.add', id=nid, type=spec.id, values=values)
        self.nodes[nid] = self.operations[-1]
        self.created[nid] = spec.name
        for port, source in sources.items():
            self.connect(source, [nid, port])
        return nid

    def connect(self, source, target):
        self.emit('wire.connect', **{'from': source, 'to': target})
        self.sources[tuple(target)] = source

    def flow(self, expr, nid):
        sources = expr.left.elts if isinstance(expr.left, ast.Tuple) else [expr.left]
        if not sources:
            raise ValueError('Expected at least one execution source')
        outgoing = [self.endpoint(source) for source in sources]
        target = expr.right
        if (isinstance(target, ast.Call) and isinstance(target.func, ast.Name)
                and target.func.id == 'sets'):
            names = {arg.arg for arg in target.keywords}
            if target.args or not names or None in names or len(names) != len(target.keywords):
                raise ValueError('Expected distinct variable names in sets(score=0,lives=3)')
            # Each write remains a normal, independently debuggable Set Variable.
            for i, arg in enumerate(target.keywords):
                last = i == len(target.keywords) - 1
                node = self.add('set', [ast.Constant(arg.arg), arg.value], [], nid if last else None)
                for source in outgoing:
                    self.connect(source, [node, 'In'])
                outgoing = [[node, 'Out']]
            return node
        endpoint = self.endpoint(target, target=True, assign=nid)
        for source in outgoing:
            self.connect(source, endpoint)
        return endpoint[0]

    def expression(self, expr, nid=None):
        if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id != 'ref':
            return self.add(expr.func.id, expr.args, expr.keywords, nid)
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.RShift):
            return self.flow(expr, nid)
        if isinstance(expr, ast.BoolOp):
            operation = 'n4015' if isinstance(expr.op, ast.And) else 'n4016'
            left = expr.values[0]
            for right in expr.values[1:-1]:
                left = ast.Name(id=self.add(operation, [left, right], [], None))
            return self.add(operation, [left, expr.values[-1]], [], nid)
        if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
            return self.add('n4017', [expr.operand], [], nid)
        if isinstance(expr, ast.BinOp) and type(expr.op) in MATH:
            return self.add(MATH[type(expr.op)], [expr.left, expr.right], [], nid)
        if isinstance(expr, ast.Compare) and len(expr.ops) == 1 and type(expr.ops[0]) in MATH:
            return self.add(MATH[type(expr.ops[0])], [expr.left, expr.comparators[0]], [], nid)
        if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.USub):
            return self.add('Multiply', [expr.operand, ast.Constant(-1)], [], nid)
        if nid is not None:
            raise ValueError('Assign a new node call or arithmetic expression to a fresh ID')
        return self.reference(expr)

    def statement(self, stmt):
        if isinstance(stmt, ast.Expr):
            self.expression(stmt.value)
            return
        if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
            raise ValueError('Expected a graph expression or assignment')
        target = stmt.targets[0]
        if isinstance(target, ast.Name):
            self.expression(stmt.value, target.id)
            return
        if not isinstance(target, ast.Attribute):
            raise ValueError('Use id.input = value to edit a node')
        nid = self.reference(target.value)
        port = select_port(node_spec(self.registry, self.nodes[nid]).data_inputs, target.attr, nid)
        value, source = self.data(stmt.value, port)
        previous = self.sources.pop((nid, port.name), None)
        if previous:
            self.emit('wire.disconnect', **{'from': previous, 'to': [nid, port.name]})
        if source:
            self.connect(source, [nid, port.name])
        else:
            self.emit('node.set', id=nid, values={port.name: value})

    def position_nodes(self):
        """Place new consumers to the right of their inputs, preserving earlier edits."""
        positions = {nid: node['position'] for nid, node in self.nodes.items() if node.get('position')}
        columns = defaultdict(list)
        for x, y in positions.values():
            columns[x].append(y)
        for column in columns.values():
            column.sort()
        for nid in self.created:
            node = self.nodes[nid]
            parents = []
            for port in self.registry[node['type']].inputs:
                source = self.sources.get((nid, port.name))
                if source and source[0] in positions:
                    parents.append(positions[source[0]])
            x = max((p[0] + 320 for p in parents), default=0)
            y = parents[0][1] if parents else 0
            nearby = [col for px, col in columns.items() if abs(px - x) < 300]
            if nearby:
                occupied = nearby[0] if len(nearby) == 1 else sorted(v for col in nearby for v in col)
                i = bisect_right(occupied, y - 260)
                while i < len(occupied) and occupied[i] < y + 260:
                    y = occupied[i] + 260
                    i += 1
            insort(columns[x], y)
            positions[nid] = node['position'] = [x, y]

    def expand(self, code):
        if not isinstance(code, str) or len(code) > SCHEMA['max_chars']:
            raise ValueError('Expected up to 16384 characters of graph text')
        try:
            tree = ast.parse(code.strip())
            for stmt in tree.body:
                try:
                    self.statement(stmt)
                except (ValueError, KeyError) as exc:
                    raise ValueError(f'Line {stmt.lineno}: {exc}') from exc
        except SyntaxError as exc:
            raise ValueError(f'Line {exc.lineno}: {exc.msg}') from exc
        except (RecursionError, OverflowError) as exc:
            raise ValueError('Graph expression too complex') from exc
        if not self.operations:
            raise ValueError('Expected at least one graph change')
        self.position_nodes()
        return self.operations


def check_expansion(graph, registry):
    """Bound repeated expansion of shared expressions before lowering to IR."""
    # A short chain of x+x with both ports wired to the preceding node can
    # produce an exponential expression tree. Count each use, including repeats.
    dependencies = defaultdict(list)
    pure = {n['id'] for n in graph['nodes'] if registry[n['type']].kind in
            ('pure', 'pure_call', 'select', 'struct_make', 'struct_break', 'collection_callback')}
    for link in graph['links']:
        source = link['from'][0]
        if source in pure:
            dependencies[link['to'][0]].append(source)
    costs = {}
    try:
        for node in TopologicalSorter(dependencies).static_order():
            costs[node] = 1 + sum(costs[source] for source in dependencies[node])
            if costs[node] > 65536:
                raise ValueError(f'{node}: graph expression too large, use variables or helper functions')
    except CycleError:
        # The project compiler reports cycles with node IDs.
        return
