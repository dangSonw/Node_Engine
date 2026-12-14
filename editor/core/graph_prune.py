"""Conservative, reversible cleanup of unused data trees and repeated expressions."""
from collections import defaultdict
from graphlib import TopologicalSorter, CycleError
import json
import re

from .compact_nodes import _default_label


def _inline_constants(graph, registry, eligible):
    """Move literal values to type-identical input pins, retaining dynamic wires."""
    nodes = {n['id']: n for n in graph['nodes']}
    uses = defaultdict(list)
    inputs = defaultdict(set)
    for link in graph['links']:
        source, pin = link['from']
        dest, port = link['to']
        uses[source].append((dest, port))
        inputs[dest].add(port)

    constants = {3001, 3002, 3003, 3090, 4020, 4080, 4090}
    pending = [nid for nid in nodes if nid in eligible and not inputs[nid] and nodes[nid]['type'] in constants]
    inlined = set()
    while pending:
        nid = pending.pop()
        source = nodes[nid]
        spec = registry[source['type']]
        # Implicit conversions and custom code keep their original connection.
        if any(nodes[dest].get('code') or
               not any(p.name == name and p.type == spec.outputs[0].type
                       for p in registry[nodes[dest]['type']].data_inputs)
               for dest, name in uses[nid]):
            continue
        values = [source.get('values', {}).get(p.name, p.default) for p in spec.data_inputs]
        inlined.add(nid)
        for dest, name in uses[nid]:
            node = nodes[dest]
            literal = values[0] if len(values) == 1 else list(values)
            nodes[dest] = dict(node, values={**node.get('values', {}), name: literal})
            inputs[dest].remove(name)
            if not inputs[dest] and dest in eligible and node['type'] in constants:
                pending.append(dest)
    if inlined:
        graph['nodes'] = [node for nid, node in nodes.items() if nid not in inlined]
        graph['links'] = [link for link in graph['links'] if link['from'][0] not in inlined]
    return sorted(inlined)


def prune_graph(graph, registry, protected=(), *, named=False, merge=True, inline=False):
    """Keep all execution paths. Never modify shared node dictionaries in place."""
    nodes = {n['id']: n for n in graph['nodes']}
    keep = set(protected)
    layout = graph.get('layout', {})
    for mark in layout.get('marks', []):
        keep.update(mark['nodes'])
    for route in layout.get('routes', []):
        keep.update(end[0] for end in route['ends'])
    inputs = defaultdict(dict)
    parents = defaultdict(set)
    for wire in graph['links']:
        source, dest = wire['from'], wire['to']
        if source[0] not in nodes or dest[0] not in nodes:
            raise ValueError('Resolve disconnected links before cleaning the graph')
        if dest[1] in inputs[dest[0]]:
            if not any(p.name == dest[1] and p.type == 'exec' for p in registry[nodes[dest[0]]['type']].inputs):
                raise ValueError('Resolve multiple sources on a data input before cleaning the graph')
        inputs[dest[0]][dest[1]] = tuple(source)
        parents[dest[0]].add(source[0])
    candidates = {}
    for nid, node in nodes.items():
        spec = registry[node['type']]
        if (nid in keep or node.get('code') or not _default_label(node, registry)
                or spec.kind not in ('pure', 'select', 'struct_make', 'struct_break', 'enum_value')
                or not named and not re.fullmatch(r'n\d+_\d+|[0-9a-f]{32}', str(nid))):
            continue
        candidates[nid] = spec
    # Every ancestor of an execution node, a named node or a protected pin is live.
    pending = list(nodes.keys() - candidates.keys())
    live = set(pending)
    while pending:
        for src in parents.get(pending.pop(), ()):
            if src not in live:
                live.add(src)
                pending.append(src)

    unused = sorted(nodes.keys() - live)
    replacements = {}
    if merge:
        # A shared clock or variable reader is evaluated at each use. Keep
        # random draws, function calls and other context queries independent.
        reusable = {nid for nid, spec in candidates.items() if nid in live
                    and spec.kind in ('pure', 'select')
                    and (not spec.context and spec.category in (2, 3, 4)
                         or spec.category == 3 and spec.variable_access == 'read'
                         or spec.id in (5001, 5002, 5003, 5032, 5033, 5034))}
        dependencies = {nid: [src for src, _ in inputs[nid].values() if src in reusable]
                        for nid in sorted(reusable)}
        seen = {}
        try:
            for nid in TopologicalSorter(dependencies).static_order():
                node = nodes[nid]
                args = [(port, replacements.get(src, src), pin)
                        for port, (src, pin) in sorted(inputs[nid].items())]
                key = (node['type'], json.dumps(node.get('values', {}), sort_keys=True), tuple(args))
                if key in seen:
                    replacements[nid] = seen[key]
                else:
                    seen[key] = nid
        except CycleError as exc:
            raise ValueError('Resolve cyclic data dependencies before merging') from exc

    removed = set(unused) | replacements.keys()
    if removed:
        graph['nodes'] = [node for nid, node in nodes.items() if nid not in removed]
        links = []
        for wire in graph['links']:
            if wire['to'][0] in removed:
                continue
            src, pin = wire['from']
            if src in replacements:
                wire = {**wire, 'from': [replacements[src], pin]}
            links.append(wire)
        graph['links'] = links
    result = dict(unused=unused, merged=replacements)
    if inline:
        result['inlined'] = _inline_constants(graph, registry, candidates)
    return result
