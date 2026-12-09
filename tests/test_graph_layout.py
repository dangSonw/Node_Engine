from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from editor.core.builder import GraphBuilder
from editor.core.compiler import compile_graph
from editor.core.document import default_scene
from editor.ui.graph import GraphAdapter


def test_layout_routes_groups_navigation_undo_roundtrip(app):
    graph = GraphBuilder()
    graph.add('start', 'On Game Start')
    graph.add('set', 'Set Variable')
    graph.connect('start', 'Out', 'set', 'In')
    graph.graph['nodes'][0]['position'] = [0, 0]
    graph.graph['nodes'][1]['position'] = [340, 150]
    adapter = GraphAdapter()
    adapter.load(graph.graph)
    viewer = adapter.graph.viewer()
    viewer.resize(900, 560)
    viewer.show()
    try:
        app.processEvents()
        viewer.zoom_to_nodes([n.view for n in adapter.graph.all_nodes()])
        pipe, = viewer.all_pipes()
        midpoint = pipe.path().pointAtPercent(.5)
        QTest.mouseDClick(viewer.viewport(), Qt.LeftButton, pos=viewer.mapFromScene(midpoint))
        assert len(adapter.document()['layout']['routes'][0]['points']) == 1
        route = adapter.organization.route(pipe)
        point = viewer.mapFromScene(QPointF(*route['points'][0]))
        target = point + viewer.mapFromScene(midpoint+QPointF(0, 45)) - viewer.mapFromScene(midpoint)
        QTest.mousePress(viewer.viewport(), Qt.LeftButton, pos=point)
        QTest.mouseMove(viewer.viewport(), target)
        QTest.mouseRelease(viewer.viewport(), Qt.LeftButton, pos=target)
        assert pipe.path().boundingRect().contains(viewer.mapToScene(target))
        for node in adapter.graph.all_nodes():
            node.set_property('selected', True, push_undo=False)
        adapter.organization.add_mark('Group', 'Initialization')
        adapter.organization.add_mark('Comment', 'Set the score once')
        adapter.organization.add_mark('Bookmark', 'Start here')
        adapter.organization.align()
        assert len({n.pos()[1] for n in adapter.graph.all_nodes()}) == 1
        adapter.graph.undo_stack().undo()
        assert len({n.pos()[1] for n in adapter.graph.all_nodes()}) == 2
        adapter.clear_selection()
        adapter.organization.focus(adapter.organization.data['marks'][0])
        assert len(adapter.graph.selected_nodes()) == 2
        saved = adapter.document()
        assert compile_graph(saved, default_scene()) == compile_graph(graph.graph, default_scene())
        adapter.load(saved)
        assert adapter.document() == saved
        pipe, = viewer.all_pipes()
        point = adapter.organization.route(pipe)['points'][0]
        QTest.mouseDClick(viewer.viewport(), Qt.LeftButton, Qt.ShiftModifier, viewer.mapFromScene(QPointF(*point)))
        assert 'routes' not in adapter.document()['layout']
        adapter.graph.undo_stack().undo()
        assert adapter.document() == saved
    finally:
        viewer.close()
