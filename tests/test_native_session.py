"""Ninja telemetry must measure only commands run by this test session."""
from collections import Counter

import pytest

from tests.native_session import record_ninja_times


HEADER = b'# ninja log v7\n'
OLD = b'0\t8000\t100\t_sdl/old.obj\tab01\n'
KEEP = b'100\t600\t200\t_ui/widget.obj\tab02\n'
REBUILD = b'0\t250\t300\t_sdl/old.obj\tab01\n'


@pytest.mark.parametrize('extra', [b'', b'250\t750\t400\tCMakeFiles/game.dir/generated.cpp.obj\tab03\n'])
def test_compaction_can_shrink_or_grow_log(extra):
    previous = HEADER + OLD + OLD + KEEP + KEEP
    current = HEADER + KEEP + OLD + REBUILD + extra
    timings = Counter()
    objects = Counter()

    record_ninja_times(previous, current, timings, objects)

    assert objects == {'_sdl/old.obj': 1}
    assert timings == {'compile': 0.75 if extra else 0.25}


def test_incremental_build_counts_rebuilds_and_times_multi_output_link_once():
    timings = Counter()
    objects = Counter()
    initial = HEADER + OLD
    built = initial + REBUILD + (
        b'250\t750\t401\t_sdl/SDL3.dll\tab03\n'
        b'250\t750\t402\t_sdl/libSDL3.dll.a\tab03\n'
    )

    record_ninja_times(b'', initial, timings, objects)
    record_ninja_times(initial, initial, timings, objects)
    record_ninja_times(initial, built, timings, objects)

    assert objects == {'_sdl/old.obj': 2}
    assert timings == {'compile': 8.25, 'link': 0.5}
