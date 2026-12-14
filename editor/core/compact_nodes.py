"""Opt-in authoring transforms for existing function graphs.

Only consume private intermediate nodes. Retain the output node's stable ID
so existing links, group membership and debugger references survive.
"""
from collections import Counter
from copy import deepcopy

from .registry import Registry


class _NoMatch(Exception):
    pass


def _default_label(node, registry):
    label = node.get('label', '')
    base = registry[node['type']].name
    return not label or label == base or (label.startswith(base + ' ') and label[len(base) + 1:].isdigit())


class _Pattern:
    def __init__(self, nodes, sources, protected, registry):
        self.nodes = nodes
        self.sources = sources
        self.protected = protected
        self.registry = registry
        self.consumed = set()

    def source(self, node, port):
        return self.sources.get((node['id'], port))

    def wire(self, node, port):
        link = self.source(node, port)
        if not link:
            raise _NoMatch
        return link

    def literal(self, node, port):
        if self.source(node, port):
            raise _NoMatch
        if port in node.get('values', {}):
            return node['values'][port]
        return next(p.default for p in self.registry[node['type']].data_inputs if p.name == port)

    def consume(self, node, port, kind):
        source, _ = self.wire(node, port)
        child = self.nodes[source]
        if child['type'] != kind or source in self.protected or child.get('code'):
            raise _NoMatch
        if not _default_label(child, self.registry):
            raise _NoMatch
        self.consumed.add(source)
        return child

    def wave(self, scale):
        sine = self.consume(scale, 'A', 4009)
        offset = self.consume(sine, 'Radians', 4001)
        speed = self.consume(offset, 'A', 4003)
        return (self.wire(speed, 'A'), self.literal(speed, 'B'),
                self.literal(offset, 'B'), self.literal(scale, 'B'))

    def scalar(self, node):
        time, speed, phase, amplitude = self.wave(node)
        return 4140, dict(Speed=speed, Phase=phase, Amplitude=amplitude), {'Time': time}

    def vector(self, node):
        vector = self.consume(node, 'B', 4020)
        time = None
        speeds, phases, amplitudes = [], [], []
        for axis in 'XYZ':
            if not self.source(vector, axis):
                if self.literal(vector, axis) != 0:
                    raise _NoMatch
                speed = phase = amplitude = 0.
            else:
                scale = self.consume(vector, axis, 4003)
                clock, speed, phase, amplitude = self.wave(scale)
                if time is None:
                    time = clock
                elif time != clock:
                    # Distinct unmodified reads of the same literal scene clock.
                    first = self.nodes[time[0]]
                    if first['type'] != 3004 or first.get('code'):
                        raise _NoMatch
                    duplicate = self.nodes[clock[0]]
                    if (duplicate['type'] != 3004 or duplicate.get('code') or not _default_label(duplicate, self.registry)
                            or clock[0] in self.protected or self.literal(duplicate, 'Name') != self.literal(first, 'Name')):
                        raise _NoMatch
                    self.consumed.add(clock[0])
            speeds.append(speed)
            phases.append(phase)
            amplitudes.append(amplitude)
        if time is None:
            raise _NoMatch
        values = dict(Speed=speeds, Phase=phases, Amplitude=amplitudes)
        return 4141, values, {'Base': self.wire(node, 'A'), 'Time': time}

    def label(self, node):
        formatter = self.consume(node, 'A', 3051)
        integer = self.consume(formatter, 'Value', 4036)
        rounded = self.consume(integer, 'Value', 4045)
        scale = self.consume(rounded, 'Value', 4003)
        values = dict(Scale=self.literal(scale, 'B'), Suffix=self.literal(node, 'B'))
        return 3060, values, {'Value': self.wire(scale, 'A')}

    def widget(self, node):
        text = node['type'] == 18005
        choice = self.consume(node, 'Text' if text else 'Value', 2103)
        prop = 'text' if text else self.literal(node, 'Property')
        if not text and prop == 'text':
            raise _NoMatch
        values = {'Widget': self.literal(node, 'Widget'), 'Element': self.literal(node, 'Element'),
                  'Property': prop, 'True': self.literal(choice, 'True'), 'False': self.literal(choice, 'False')}
        return 18017, values, {'Condition': self.wire(choice, 'Condition')}


def compact_functions(definitions):
    """Return a copy with exact, single-consumer formula chains fused."""
    result = deepcopy(definitions)
    registry = Registry()
    for definition in result:
        if 'source_import' in definition:
            continue
        graph = definition['graph']
        nodes = {n['id']: n for n in graph['nodes']}
        if any(link[side][0] not in nodes for link in graph['links'] for side in ('from', 'to')):
            # Older documents may mix numeric IDs and their string spellings.
            continue
        sources = {tuple(link['to']): link['from'] for link in graph['links']}
        uses = Counter(link['from'][0] for link in graph['links'])
        protected = {key for key, count in uses.items() if count > 1}
        for mark in graph.get('layout', {}).get('marks', []):
            protected.update(mark.get('nodes', []))
        removed = set()
        replaced = {}
        # Larger patterns must be considered before their scalar subexpressions.
        for kind, match in ((4021, _Pattern.vector), (4003, _Pattern.scalar), (3052, _Pattern.label),
                            (18005, _Pattern.widget), (18014, _Pattern.widget)):
            for key, node in nodes.items():
                if node['type'] != kind or key in removed or node.get('code'):
                    continue
                attempt = _Pattern(nodes, sources, protected, registry)
                try:
                    new_type, values, inputs = match(attempt, node)
                except _NoMatch:
                    continue
                if _default_label(node, registry):
                    node.pop('label', None)
                node.update(type=new_type, values=values)
                removed.update(attempt.consumed)
                replaced[key] = inputs
        if replaced:
            graph['nodes'] = [node for key, node in nodes.items() if key not in removed]
            # A widget's execution input can join multiple branches. Keep every
            # incoming execution wire, including its editor routing metadata.
            graph['links'] = [link for link in graph['links']
                              if link['to'][0] not in removed
                              and (link['to'][0] not in replaced or link['to'][1] == 'In')]
            for key, inputs in replaced.items():
                graph['links'].extend({'from': source, 'to': [key, port]} for port, source in inputs.items())
    return result
