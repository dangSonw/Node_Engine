"""Import scalar game formulas as editable functions. Never execute the source."""
import ast
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re

from .functions import new_function, signatures
from .registry import Registry


@dataclass
class Formula:
    name: str
    arguments: list[str]
    locals: list[tuple[str, ast.expr]]
    result: ast.expr


def numeric_constant(value):
    if isinstance(value, ast.UnaryOp) and isinstance(value.op, (ast.UAdd, ast.USub)):
        number = numeric_constant(value.operand).value
        return ast.Constant(-number if isinstance(value.op, ast.USub) else number)
    if isinstance(value, ast.Constant) and type(value.value) in (float, int) and math.isfinite(value.value):
        return value
    raise ValueError('Expected a finite numeric constant')


def parse_python(source):
    try:
        module = ast.parse(source)
    except SyntaxError as exc:
        raise ValueError(f'Line {exc.lineno}: {exc.msg}') from exc
    formulas = []
    constants = {}
    for node in module.body:
        if isinstance(node, ast.Import) and all(a.name == 'math' and not a.asname for a in node.names):
            continue
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            continue
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            key = node.targets[0].id
            if key in constants:
                raise ValueError(f'Line {node.lineno}: expected a unique numeric constant')
            constants[key] = numeric_constant(node.value)
            continue
        if not isinstance(node, ast.FunctionDef) or node.decorator_list or getattr(node, 'type_params', []):
            raise ValueError(f'Line {node.lineno}: expected a plain function or import math')
        args = node.args
        if args.defaults or args.vararg or args.kwarg or args.kwonlyargs or args.posonlyargs:
            raise ValueError(f'{node.name}: use simple numeric parameters')
        for arg in args.args:
            if arg.annotation and not (isinstance(arg.annotation, ast.Name) and arg.annotation.id == 'float'):
                raise ValueError(f'{node.name}: only float parameters are supported')
        local = []
        for stmt in node.body[:-1]:
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                continue
            if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name):
                raise ValueError(f'Line {stmt.lineno}: expected a local assignment')
            local.append((stmt.targets[0].id, stmt.value))
        last = node.body[-1]
        if not isinstance(last, ast.Return) or last.value is None:
            raise ValueError(f'{node.name}: expected a final return expression')
        formulas.append(Formula(node.name, [arg.arg for arg in args.args], local, last.value))
    return formulas, constants


JS_OPERATORS = {
    '+': ast.Add, '-': ast.Sub, '*': ast.Mult, '/': ast.Div, '**': ast.Pow, '%': ast.Mod,
    '<': ast.Lt, '>': ast.Gt, '<=': ast.LtE, '>=': ast.GtE, '===': ast.Eq, '!==': ast.NotEq,
    '==': ast.Eq, '!=': ast.NotEq,
}


def js_expression(node):
    """Normalize just the supported ESTree expressions into the shared math AST."""
    kind = node.type
    if kind == 'Literal':
        return ast.Constant(node.value)
    if kind == 'Identifier':
        return ast.Name(id=node.name)
    if kind == 'MemberExpression' and not node.computed and node.object.type == 'Identifier':
        return ast.Attribute(value=js_expression(node.object), attr=node.property.name)
    if kind == 'BinaryExpression' and node.operator in JS_OPERATORS:
        op = JS_OPERATORS[node.operator]()
        left, right = js_expression(node.left), js_expression(node.right)
        if isinstance(op, ast.cmpop):
            return ast.Compare(left=left, ops=[op], comparators=[right])
        return ast.BinOp(left=left, op=op, right=right)
    if kind == 'UnaryExpression' and node.operator in ('+', '-', '!'):
        op = {'+': ast.UAdd, '-': ast.USub, '!': ast.Not}[node.operator]()
        return ast.UnaryOp(op=op, operand=js_expression(node.argument))
    if kind == 'ConditionalExpression':
        return ast.IfExp(test=js_expression(node.test), body=js_expression(node.consequent),
                         orelse=js_expression(node.alternate))
    if kind == 'CallExpression':
        return ast.Call(func=js_expression(node.callee), args=[js_expression(arg) for arg in node.arguments], keywords=[])
    raise ValueError(f'Line {node.loc.start.line}: unsupported JavaScript expression {kind}')


def js_assignments(node):
    if node.type != 'VariableDeclaration' or node.kind != 'const':
        raise ValueError(f'Line {node.loc.start.line}: expected a function or const declaration')
    for decl in node.declarations:
        if decl.id.type != 'Identifier' or decl.init is None:
            raise ValueError(f'Line {decl.loc.start.line}: expected a named constant')
        yield decl.id.name, decl.init


def parse_js(source):
    try:
        import esprima
    except ImportError as exc:
        raise ValueError('Install esprima 4.0.1 in the editor Python environment to import JavaScript') from exc
    try:
        module = esprima.parseModule(source, loc=True)
    except esprima.Error as exc:
        raise ValueError(str(exc)) from exc
    functions = []
    constants = {}
    imports = []
    exports = set()
    for node in module.body:
        if node.type == 'ImportDeclaration':
            if (not re.fullmatch(r'\./[\w-]+\.m?js', node.source.value) or not node.specifiers or
                    any(item.type != 'ImportSpecifier' for item in node.specifiers)):
                raise ValueError(f'Line {node.loc.start.line}: use named imports from a sibling .js or .mjs file')
            imports.extend((node.source.value, item.imported.name, item.local.name) for item in node.specifiers)
            continue
        exported = node.type == 'ExportNamedDeclaration' and node.declaration is not None
        if exported:
            node = node.declaration
        if node.type == 'FunctionDeclaration':
            functions.append((node.id.name, node))
            if exported:
                exports.add(node.id.name)
        elif node.type == 'EmptyStatement' or (node.type == 'ExpressionStatement' and node.directive == 'use strict'):
            continue
        else:
            for name, value in js_assignments(node):
                if exported:
                    exports.add(name)
                if value.type in ('ArrowFunctionExpression', 'FunctionExpression'):
                    functions.append((name, value))
                elif name not in constants:
                    constants[name] = numeric_constant(js_expression(value))
                else:
                    raise ValueError(f'{name}: expected a numeric constant or a function')
    formulas = []
    for name, func in functions:
        if func.generator or func.isAsync or any(p.type != 'Identifier' for p in func.params):
            raise ValueError(f'{name}: use synchronous functions with simple numeric parameters')
        local = []
        result = func.body
        if result.type == 'BlockStatement':
            if not result.body or result.body[-1].type != 'ReturnStatement' or not result.body[-1].argument:
                raise ValueError(f'{name}: expected a final return expression')
            for stmt in result.body[:-1]:
                local.extend((key, js_expression(expr)) for key, expr in js_assignments(stmt))
            result = result.body[-1].argument
        formulas.append(Formula(name, [p.name for p in func.params], local, js_expression(result)))
    return formulas, constants, imports, exports


def js_library(entry):
    """Resolve named exports statically and qualify module-local identifiers."""
    entry = entry.resolve()
    modules = {}
    formulas = []
    constants = {}
    remaining = 256 * 1024

    def visit(path):
        nonlocal remaining
        if path in modules:
            if modules[path] is None:
                raise ValueError(f'Circular import in {path.name}')
            return modules[path]
        if path.parent != entry.parent or not path.is_file():
            raise ValueError(f'Expected {path.name} next to {entry.name}')
        remaining -= path.stat().st_size
        if remaining < 0 or len(modules) >= 32:
            raise ValueError('A script library can contain up to 32 files and 256 KiB')
        modules[path] = None
        try:
            local, numbers, imports, exports = parse_js(path.read_text('utf-8-sig'))
        except ValueError as exc:
            raise ValueError(f'{path.name}: {exc}') from exc
        prefix = '' if path == entry else path.stem + '.'
        names = [f.name for f in local] + list(numbers)
        symbols = {name: prefix + name for name in names}
        if len(names) != len(symbols) or 'Math' in symbols:
            raise ValueError(f'{path.name}: ambiguous library names')
        for filename, name, alias in imports:
            public = visit((path.parent / filename).resolve())
            if name not in public or alias in symbols or alias == 'Math':
                raise ValueError(f'{path.name}: missing or ambiguous import {name} from {filename}')
            symbols[alias] = public[name]
        for formula in local:
            formula.name = symbols[formula.name]
            locals_ = set(formula.arguments) | {name for name, _ in formula.locals}
            if locals_.intersection(symbols) or 'Math' in locals_:
                raise ValueError(f'{formula.name}: local names must be distinct from library names')
            for expr in [value for _, value in formula.locals] + [formula.result]:
                for node in ast.walk(expr):
                    if isinstance(node, ast.Name) and node.id not in locals_ and node.id != 'Math':
                        if node.id not in symbols:
                            raise ValueError(f'{formula.name}: unknown identifier {node.id}')
                        node.id = symbols[node.id]
            formulas.append(formula)
        for key, number in numbers.items():
            if symbols[key] in constants:
                raise ValueError(f'{path.name}: ambiguous constant {key}')
            constants[symbols[key]] = number
        modules[path] = {key: symbols[key] for key in exports}
        return modules[path]

    visit(entry)
    return formulas, constants


# Names and types of the native graph operations are defined by the node registry.
OPERATIONS = {
    ast.Add: 'Add', ast.Sub: 'Subtract', ast.Mult: 'Multiply', ast.Div: 'Divide', ast.Pow: 'Power',
    ast.Mod: 'Modulo', ast.Lt: 'Less', ast.Gt: 'Greater', ast.LtE: 'Less or Equal',
    ast.GtE: 'Greater or Equal', ast.Eq: 'Equal', ast.NotEq: 'Not Equal',
}
MATH = {'sin': 'Sin', 'cos': 'Cos', 'tan': 'Tan', 'atan2': 'Atan2', 'sqrt': 'Sqrt',
        'floor': 'Floor', 'ceil': 'Ceil', 'pow': 'Power'}
BUILTINS = {'min': 'Min', 'max': 'Max', 'abs': 'Abs', 'pow': 'Power'}


@dataclass(frozen=True)
class Output:
    node: str
    port: str
    kind: str
    depth: int = 0
    cost: int = 1


class FormulaGraph:
    def __init__(self, library, formula, definition):
        self.library = library
        self.definition = definition
        self.graph = definition['graph']
        self.values = {name: Output('entry', name, 'float') for name in formula.arguments}
        self.rows = {}

    def connect(self, value, node, port):
        self.graph['links'].append({'from': [value.node, value.port], 'to': [node['id'], port]})

    def emit(self, operation, args, literals=None):
        spec = self.library.registry.by_name(operation)
        inputs = [(port.name, port.type) for port in spec.data_inputs if port.name not in (literals or {})]
        output = spec.outputs[0]
        return self.add(spec.id, inputs, args, output.name, output.type, literals)

    def add(self, type_id, inputs, args, port, kind, literals=None):
        if [arg.kind for arg in args] != [expected for _, expected in inputs]:
            raise ValueError(f"expected inputs {', '.join(name + ': ' + t for name, t in inputs)}")
        depth = max((arg.depth for arg in args), default=0) + 1
        cost = 1 + sum(arg.cost for arg in args)
        nodes = self.graph['nodes']
        # IR expressions expand shared operands. Bound the expanded tree too.
        if cost > 4096 or depth > 96 or len(nodes) >= 512:
            raise ValueError('formula too complex, extract a helper function')
        row = self.rows.get(depth, 0)
        self.rows[depth] = row + 1
        node = dict(id=f'op{len(nodes)}', type=type_id, position=[depth * 360, row * 200], values=literals or {})
        nodes.append(node)
        for arg, (name, _) in zip(args, inputs):
            self.connect(arg, node, name)
        return Output(node['id'], port, kind, depth, cost)

    def expression(self, node):
        if isinstance(node, ast.Constant):
            if type(node.value) is bool:
                return self.emit('Boolean', [], {'Value': node.value})
            if type(node.value) in (int, float) and math.isfinite(node.value):
                return self.emit('Float', [], {'Value': float(node.value)})
        if isinstance(node, ast.Name):
            if node.id in self.values:
                return self.values[node.id]
            if node.id in self.library.constants:
                self.values[node.id] = self.expression(self.library.constants[node.id])
                return self.values[node.id]
            raise ValueError(f'unknown parameter or constant {node.id}')
        if isinstance(node, ast.Attribute) and self.library.math_member(node):
            if node.attr in self.library.constants_math:
                return self.expression(ast.Constant(self.library.constants_math[node.attr]))
        if isinstance(node, ast.UnaryOp):
            operand = self.expression(node.operand)
            if isinstance(node.op, ast.Not):
                return self.emit('NOT', [operand])
            if isinstance(node.op, ast.USub):
                return self.emit('Multiply', [operand], {'B': -1.})
            if isinstance(node.op, ast.UAdd) and operand.kind == 'float':
                return operand
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATIONS:
            if isinstance(node.op, ast.Mod) and not self.library.js:
                raise ValueError('use math.fmod for a signed remainder')
            return self.emit(OPERATIONS[type(node.op)], [self.expression(node.left), self.expression(node.right)])
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in OPERATIONS:
            return self.emit(OPERATIONS[type(node.ops[0])],
                             [self.expression(node.left), self.expression(node.comparators[0])])
        if isinstance(node, ast.IfExp):
            condition, yes, no = [self.expression(value) for value in (node.test, node.body, node.orelse)]
            return self.emit('Select Boolean' if yes.kind == 'bool' else 'Select Float', [condition, yes, no])
        if isinstance(node, ast.Call) and not node.keywords:
            args = [self.expression(expr) for expr in node.args]
            func = node.func
            if isinstance(func, ast.Name) and func.id in self.library.formulas:
                child = self.library.build(func.id)
                inputs = [(p['name'], p['type']) for p in child['inputs']]
                return self.add(child['id'], inputs, args, 'Result', child['outputs'][0]['type'])
            if self.library.math_member(func):
                if func.attr == 'exp':
                    return self.emit('Power', args, {'Base': math.e})
                if func.attr in self.library.math_calls:
                    return self.emit(self.library.math_calls[func.attr], args)
            if not self.library.js and isinstance(func, ast.Name) and func.id in BUILTINS:
                return self.emit(BUILTINS[func.id], args)
        raise ValueError(f'unsupported {type(node).__name__} in numeric formula')

    def finish(self, formula):
        for name, expression in formula.locals:
            if name in self.values or name in self.library.reserved:
                raise ValueError(f'duplicate or shadowed name {name}')
            self.values[name] = self.expression(expression)
        output = self.expression(formula.result)
        target = self.graph['nodes'][1]
        target['position'] = [(max(self.rows, default=0) + 1) * 360, 0]
        self.connect(output, target, 'Result')
        self.definition['outputs'][0]['type'] = output.kind


def graph_hash(definition):
    content = {key: definition[key] for key in ('inputs', 'outputs', 'graph', 'pure')}
    return hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class ScriptLibrary:
    def __init__(self, path, prefix, existing):
        self.path = Path(path)
        self.js = self.path.suffix.lower() in ('.js', '.mjs')
        if not self.js and self.path.suffix.lower() != '.py':
            raise ValueError('Choose a .js, .mjs or .py formula library')
        if self.path.stat().st_size > 256 * 1024:
            raise ValueError('Source library exceeds 256 KiB')
        formulas, self.constants = js_library(self.path) if self.js else parse_python(self.path.read_text('utf-8-sig'))
        self.formulas = {f.name: f for f in formulas}
        if not formulas or len({f.name.casefold() for f in formulas}) != len(formulas) or len(formulas) > 128:
            raise ValueError('Expected 1 to 128 uniquely named functions')
        self.prefix = prefix.strip()
        self.existing = {f['name'].casefold(): f for f in existing}
        self.used_ids = {f['id'] for f in existing}
        self.registry = Registry()
        self.constants_math = {'PI': math.pi, 'E': math.e} if self.js else {'pi': math.pi, 'e': math.e}
        self.math_calls = {**MATH, **(BUILTINS if self.js else {'fabs': 'Abs', 'fmod': 'Modulo'})}
        self.math_name = 'Math' if self.js else 'math'
        if (self.formulas.keys() & self.constants.keys()) or self.math_name in self.formulas | self.constants:
            raise ValueError('Ambiguous library names')
        self.reserved = set(self.formulas) | set(self.constants) | {self.math_name}
        if not self.js:
            if self.reserved.intersection(BUILTINS):
                raise ValueError('Library names must be distinct from math builtins')
            self.reserved.update(BUILTINS)
        self.building = set()
        self.completed = {}

    def math_member(self, node):
        return isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == self.math_name

    def build(self, key):
        if key in self.completed:
            return self.completed[key]
        if key in self.building:
            raise ValueError(f'Recursive formula {key}')
        self.building.add(key)
        formula = self.formulas[key]
        name = f'{self.prefix}.{key}' if self.prefix else key
        if not self.js and self.reserved.intersection(formula.arguments):
            raise ValueError(f'{name}: parameters cannot shadow library names')
        previous = self.existing.get(name.casefold())
        inputs = [dict(name=arg, type='float') for arg in formula.arguments]
        definition = new_function(name, inputs, [dict(name='Result', type='float')], pure=True)
        if previous:
            origin = previous.get('source_import', {})
            if not isinstance(origin, dict) or origin.get('file') != self.path.name or origin.get('hash') != graph_hash(previous):
                raise ValueError(f'{name} already exists or was edited. Choose another prefix.')
            definition['id'] = previous['id']
        else:
            while definition['id'] in self.used_ids:
                definition = new_function(name, inputs, definition['outputs'], pure=True)
            self.used_ids.add(definition['id'])
        try:
            FormulaGraph(self, formula, definition).finish(formula)
        except ValueError as exc:
            raise ValueError(f'{name}: {exc}') from exc
        if previous and (inputs != previous['inputs'] or definition['outputs'] != previous['outputs']):
            raise ValueError(f'{name}: signature changed. Choose another prefix.')
        definition['source_import'] = dict(file=self.path.name, hash=graph_hash(definition))
        self.completed[key] = definition
        self.building.remove(key)
        return definition


def import_library(path, existing=(), *, prefix=None, schema=None):
    """Return the full replacement list. Reimport retains stable call IDs."""
    try:
        library = ScriptLibrary(path, Path(path).stem if prefix is None else prefix, existing)
        incoming = [library.build(key) for key in library.formulas]
        merged = {f['id']: f for f in deepcopy(existing)}
        for definition in incoming:
            merged[definition['id']] = definition
        definitions = list(merged.values())
        signatures(definitions, schema)
        return definitions
    except (RecursionError, OverflowError) as exc:
        raise ValueError('Source nesting or numeric value exceeds import limits') from exc
