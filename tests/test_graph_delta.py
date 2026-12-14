"""Live Qt graph reads during focused NodeSCP edits."""
import pytest

from tests.test_nodescp_graph_text import editor


def test_edit_reuses_nodes_and_reads_live_positions_and_fanout(editor):
    window, service = editor
    adapter = window.adapter

    def apply(operations):
        return service.dispatch('edit.apply', dict(revision=service.revision(), operations=operations))

    apply("vars(score=0); stamp=time(); calc=stamp+stamp; gain=calc*2; update>>set('score',gain)")
    nodes = {node.get_property('stable_id'): node for node in adapter.graph.all_nodes()}
    source = nodes['stamp']
    source.set_property('selected', True, push_undo=False)
    window.graph_debugger.entries()[window.scene_id, 'stamp'] = 'Get Game Time'
    revision = service.revision()
    source.view.setPos(-42.5, 19.25)
    before = adapter.document()
    assert next(n for n in before['nodes'] if n['id'] == 'stamp')['position'] == [-42.5, 19.25]
    assert [e['to'] for e in before['links'] if e['from'][0] == 'stamp'] == [['calc', 'A'], ['calc', 'B']]
    with pytest.raises(ValueError, match='Project changed'):
        service.dispatch('edit.apply', dict(revision=revision, operations="node.mode('calc','Multiply')"))

    apply([dict(op='node.set', id='gain', values={'B': 3.0})])
    assert source in adapter.graph.selected_nodes()
    assert nodes['gain'] in adapter.graph.all_nodes()
    assert nodes['gain'].get_property('value_B') == 3.0
    window.actions['Undo'].trigger()
    assert adapter.document() == before
    apply("node.mode('calc','Multiply')")
    after = adapter.document()
    assert after['links'] == before['links']
    assert nodes['calc'] not in adapter.graph.all_nodes()
    window.actions['Undo'].trigger()
    assert adapter.document() == before
    assert nodes['calc'] in adapter.graph.all_nodes()
    assert source in adapter.graph.selected_nodes()
    window.actions['Redo'].trigger()
    assert adapter.document() == after
    assert source in adapter.graph.all_nodes()
    assert (window.scene_id, 'stamp') in window.graph_debugger.entries()
