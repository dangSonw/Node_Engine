"""Native Flappy gameplay; these checks never call the legacy Python simulator."""
import json
import os
from pathlib import Path
import pytest

from editor.core.projects import compile_project,project_snapshot
from editor.core.runtime_build import current
from tools.verify_template_games import assert_state
from tests.test_native import native, template_state

ROOT=Path(__file__).resolve().parents[1]
PROJECT=ROOT/'templates/games/flappy_bird/flappy_bird.nen'


def test_game_is_editable_native_graph_and_saved_export_matches():
    graph=json.loads((PROJECT.parent/'graphs/gameplay.json').read_text('utf-8'))
    assert len(graph.get('functions',[]))>=7
    assert not any(n.get('code') for body in [graph,*[f['graph'] for f in graph['functions']]] for n in body['nodes'])
    assert json.loads((PROJECT.parent/'generated/game.ir.json').read_text('utf-8'))==compile_project(project_snapshot(PROJECT))


@pytest.mark.parametrize('scenario',['ready','score','death','pipe_death','restart','pause','recycle'])
def test_native_gameplay_scenario_and_backend_parity(scenario,request):
    contract=json.loads((PROJECT.parent/'acceptance.json').read_text('utf-8'))
    case=next(c for c in contract['scenarios'] if c['id']==scenario)
    if directory := os.environ.get('NODE_ENGINE_TEMPLATE_FLAPPY_BUILD'):
        assert current(Path(directory)/'node_view.exe'), 'Rebuild the configured Flappy export'
    state=template_state(request,PROJECT,case['frames'],PROJECT.parent/case['replay'],'NODE_ENGINE_TEMPLATE_FLAPPY_BUILD')
    for assertion in case['assertions']:
        assert_state(state,assertion)
