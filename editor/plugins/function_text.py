"""Lower a short definition into a normal project function, never executable Python."""
import ast
from hashlib import sha256
import re

from editor.core.functions import MIN_FUNCTION_ID, new_function, scoped_registry
from .graph_text import ALIAS_IDS, SCHEMA, key


def _port_type(annotation):
    if annotation is None:
        return 'float'
    if isinstance(annotation, ast.Name):
        return annotation.id
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        return annotation.value
    raise ValueError('Use a port type name or a quoted type')


class _Arguments(ast.NodeTransformer):
    """Use existing Function Input ports for each read of a parameter."""

    def __init__(self, names):
        self.names = names

    def visit_Name(self, node):
        if node.id not in self.names:
            return node
        if not isinstance(node.ctx, ast.Load):
            raise ValueError(f'Cannot reassign input {node.id}')
        return ast.Attribute(value=ast.Name(id='entry', ctx=ast.Load()), attr=node.id, ctx=ast.Load())

    def visit_Call(self, node):
        # A parameter called "scale" must not hide the graph operation scale().
        node.args = [self.visit(arg) for arg in node.args]
        node.keywords = [self.visit(kw) for kw in node.keywords]
        return node


def _body(fn, names):
    rewrite = _Arguments(names)
    lines = []
    actions = []
    for stmt in fn.body:
        if (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)):
            lines.append(ast.unparse(rewrite.visit(stmt)))
        elif isinstance(stmt, ast.Return) and stmt.value is not None and stmt is fn.body[-1]:
            if actions:
                raise ValueError('Keep value functions pure or use an action without return')
            lines.append("ref('return').Result = " + ast.unparse(rewrite.visit(stmt.value)))
            return lines, [dict(name='Result', type=_port_type(fn.returns))]
        elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            actions.append(ast.unparse(rewrite.visit(stmt.value)))
        else:
            raise ValueError('Use local expressions and a final return, or a sequence of action calls')
    if fn.returns is not None or not actions:
        raise ValueError('An action needs one or more calls and no return type')
    lines.append(' >> '.join(['entry', *actions, "ref('return')"]))
    return lines, []


def define_function(code, graph, registry):
    if not isinstance(code, str) or len(code) > SCHEMA['max_chars']:
        raise ValueError('Expected a short function definition')
    try:
        statements = ast.parse(code.strip()).body
    except SyntaxError as error:
        raise ValueError(error.msg) from error
    if len(statements) != 1 or not isinstance(statements[0], ast.FunctionDef):
        raise ValueError('Expected one def statement')
    fn = statements[0]
    args = fn.args
    if (fn.decorator_list or getattr(fn, 'type_params', ()) or args.posonlyargs
            or args.vararg or args.kwonlyargs or args.kwarg):
        raise ValueError('Use plain parameters, optional types and literal defaults')
    name = key(fn.name)
    if (not name or name in ALIAS_IDS or name in ('ref', 'sets', 'vars') or re.fullmatch(r'n[0-9]+', name)
            or any(key(spec.name) == name for spec in registry.nodes.values())):
        raise ValueError(f'Choose a distinct function name instead of {fn.name}')
    inputs = [dict(name=p.arg, type=_port_type(p.annotation)) for p in args.args]
    names = {p['name'] for p in inputs}
    if 'entry' in names or len({key(n) for n in names}) != len(inputs):
        raise ValueError('Use distinct parameter names other than entry')
    for port, default in zip(reversed(inputs), reversed(args.defaults)):
        port['default'] = ast.literal_eval(default)
    lines, outputs = _body(fn, names)
    existing = graph.get('functions', [])
    definition = new_function(fn.name, inputs, outputs, bool(outputs), existing, schema=registry.type_schema)
    # A replay, preview and apply of the same edit must resolve identical call IDs.
    digest = sha256(fn.name.encode('utf8')).digest()
    fid = MIN_FUNCTION_ID + int.from_bytes(digest[:4], 'big') % (2**31 - MIN_FUNCTION_ID)
    while fid in registry.nodes:
        fid = MIN_FUNCTION_ID if fid == 2147483647 else fid + 1
    definition['id'] = fid
    output = definition['graph']
    output['links'] = []
    output['nodes'][1]['position'] = [-500, 0]
    graph['functions'] = [*existing, definition]
    return scoped_registry(registry, graph['functions']), definition, '\n'.join(lines)
