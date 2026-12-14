"""Promote fixed-name variables to local values in pure numeric For Loop bodies."""

from dataclasses import dataclass

from .registry import NodeSpec


_NUMERIC = frozenset(('float', 'int', 'bool', 'vec2', 'vec3', 'vec4', 'quat', 'mat4'))


@dataclass
class _Slot:
    local: str
    name: str
    kind: str
    scope: str
    read: NodeSpec | None = None
    write: NodeSpec | None = None


class _Unsupported(Exception):
    pass


class _Batch:
    def __init__(self, emitter):
        self.emitter = emitter
        self.slots = {}
        self.steps = 1  # For Loop's own per-iteration tick.
        self.lines = []

    def variable(self, spec, name):
        if (name['op'] != 'literal' or name['type'] != 'string' or spec.variable_type not in _NUMERIC
                or spec.variable_scope not in ('', 'scene', 'global')):
            raise _Unsupported
        key = name['value']
        if key not in self.slots:
            self.slots[key] = _Slot(f'slot{len(self.slots)}', self.emitter.expr(name),
                                    spec.variable_type, spec.variable_scope)
        slot = self.slots[key]
        # Implicit scope may alias an explicit one, depending on the active scene.
        if slot.kind != spec.variable_type or slot.scope != spec.variable_scope:
            raise _Unsupported
        return slot

    def expression(self, expr):
        if expr['op'] in ('literal', 'parameter', 'local'):
            return self.emitter.expr(expr)
        if expr['op'] != 'call' or expr.get('code'):
            raise _Unsupported
        spec = self.emitter.registry[expr['type']]
        self.steps += 1
        if spec.variable_access == 'read':
            slot = self.variable(spec, expr['args'][0])
            slot.read = spec
            return slot.local
        if (spec.kind != 'pure' or spec.context or not spec.data_inputs or len(spec.outputs) != 1
                or spec.outputs[0].type not in _NUMERIC or any(p.type not in _NUMERIC for p in spec.data_inputs)):
            raise _Unsupported
        args = [self.expression(arg) for arg in expr['args']]
        local = f'term{len(self.lines)}'
        self.lines.append(f'const auto {local} = {self.emitter.call(spec, args)};')
        return local

    def collect(self, body):
        for statement in body:
            if statement['op'] != 'action' or statement.get('code'):
                raise _Unsupported
            spec = self.emitter.registry[statement['type']]
            if spec.variable_access != 'write' or len(statement['args']) != 2:
                raise _Unsupported
            name, value = statement['args']
            slot = self.variable(spec, name)
            slot.write = spec
            self.steps += 1
            result = self.expression(value)
            self.lines.append(f'{slot.local} = {result};')
            self.lines.append(f'rt::CheckValue({slot.local});')
            # Bound generated code growth for large, infrequently repeated graphs.
            if self.steps > 64 or len(self.slots) > 8:
                raise _Unsupported
        if any(slot.read is None for slot in self.slots.values()):
            raise _Unsupported


def emit_numeric_batch(emitter, loop, count, index):
    """Called after the ordinary body, so the first iteration validates every access."""
    trip_count = loop['args'][0]
    if not loop['body'] or (trip_count['op'] == 'literal' and trip_count['value'] < 8):
        return
    batch = _Batch(emitter)
    try:
        batch.collect(loop['body'])
    except _Unsupported:
        return

    # The checked body ends on the same node every iteration. Only run complete
    # iterations within the budget, leaving the exact failing tick to that body.
    line = emitter.line
    line('#if defined(NDEBUG)')
    line(f'if ({index} == 0 && {count} >= 8) {{')
    line(f'    const int batch = std::min({count} - 1, ctx.remaining / {batch.steps});')
    line('    if (batch > 0) {')
    for slot in batch.slots.values():
        line(f'        auto {slot.local} = {emitter.call(slot.read, [slot.name])};')
    line('        try {')
    line('            for (int repeat = 0; repeat < batch; ++repeat) {')
    for operation in batch.lines:
        line('                ' + operation)
    line('            }')
    line('        } catch (const std::runtime_error&) {')
    line('            // Discard speculative locals and replay with per-node checks.')
    line('            continue;')
    line('        }')
    for slot in batch.slots.values():
        if slot.write:
            line(f'        {emitter.call(slot.write, [slot.name, slot.local])};')
    line(f'        ctx.remaining -= batch * {batch.steps};')
    line(f'        {index} += batch;')
    line('    }')
    line('}')
    line('#endif')
