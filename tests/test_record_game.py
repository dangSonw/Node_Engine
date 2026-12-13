"""Check the recording CLI against decoded native video and audio."""
from array import array
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from editor.core.registry import ROOT
from tools import record_game


@pytest.fixture
def export(tmp_path, monkeypatch):
    if not (ROOT / 'build' / record_game.VIEW).is_file():
        pytest.skip('Requires the native GPU preview')
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('Requires FFmpeg and ffprobe')
    monkeypatch.setenv('SDL_VIDEO_WINDOW_POS', '-2500,-2500')
    monkeypatch.setenv('SDL_WINDOW_ACTIVATE_WHEN_SHOWN', '0')
    monkeypatch.setenv('SDL_AUDIO_DRIVER', 'dummy')

    def run(demo, frames, replay='input-replay', fail=False):
        project = ROOT / 'examples' / demo
        output = tmp_path / 'movie with spaces.mp4'
        command = [sys.executable, '-m', 'tools.record_game', project / 'project.json',
                   '--frames', str(frames), '--output', output, '--' + replay, project / f'{replay}.json']
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
        assert not list(tmp_path.glob('.record-*'))
        if fail:
            assert result.returncode != 0
            return result.stderr
        assert result.returncode == 0, result.stderr
        streams = json.loads(subprocess.check_output([
            'ffprobe', '-v', 'error', '-show_streams', '-of', 'json', output]))['streams']
        video, audio = streams
        assert (video['codec_name'], video['r_frame_rate'], int(video['nb_frames'])) == ('h264', '60/1', frames)
        assert (audio['codec_name'], audio['sample_rate'], audio['channels']) == ('aac', '48000', 2)
        for stream in streams:
            assert float(stream['start_time']) == 0
            assert float(stream['duration']) == pytest.approx(frames / 60, abs=1 / 48000)
        decode = ['ffmpeg', '-v', 'error', '-threads', '2', '-i', output]
        pixels = subprocess.check_output([*decode, '-vf', 'scale=160:100', '-pix_fmt', 'gray', '-f', 'rawvideo', '-'])
        assert len(pixels) == frames * 16000
        images = [pixels[i:i + 16000] for i in range(0, len(pixels), 16000)]
        samples = array('f', subprocess.check_output([*decode, '-ac', '1', '-f', 'f32le', '-']))
        assert len(samples) >= frames * 800
        return images, samples

    return run


def test_audio_replay_synchronizes_sprite_changes_and_sound(export):
    images, samples = export('audio_demo', 42)

    def rms(first, last):
        clip = samples[first * 800:last * 800]
        return math.sqrt(sum(value * value for value in clip) / len(clip))

    # Music pauses on tick 6, resumes at 12, mutes at 24 and restarts at 30.
    # Leave a margin at AAC block boundaries for the encoder's filter.
    assert rms(0, 2) > .01 and rms(9, 11) < .001 and rms(14, 17) > .01
    assert rms(26, 29) < .001 and rms(31, 35) > .01 and rms(40, 42) < .001
    assert max(abs(a - b) for a, b in zip(images[5], images[6])) > 30


def test_silent_camera_motion_is_repeatable(export):
    images, samples = export('camera_demo', 12)
    assert max(map(abs, samples)) == 0
    assert len(set(images)) == 12
    assert export('camera_demo', 12)[0] == images


def test_early_quit_preserves_previous_movie(export, tmp_path):
    movie = tmp_path / 'movie with spaces.mp4'
    movie.write_bytes(b'previous recording')
    assert 'of 30 frames' in export('application_quit_demo', 30, fail=True)
    assert movie.read_bytes() == b'previous recording'


def test_interrupt_preserves_previous_movie(monkeypatch, tmp_path):
    output = tmp_path / 'movie.mp4'
    output.write_bytes(b'previous recording')
    monkeypatch.setattr(shutil, 'which', lambda name: name)
    monkeypatch.setattr(record_game, 'preview', lambda *args: Path('preview'))

    def interrupt(command, ffmpeg, folder, frames):
        (folder / 'video.mp4').write_bytes(b'partial recording')
        raise KeyboardInterrupt

    monkeypatch.setattr(record_game, 'capture', interrupt)
    with pytest.raises(KeyboardInterrupt):
        record_game.record(ROOT / 'examples/audio_demo/project.json', output, 60)
    assert list(tmp_path.iterdir()) == [output]
    assert output.read_bytes() == b'previous recording'


@pytest.mark.parametrize('frames', [0, -1, record_game.MAX_FRAMES + 1])
def test_invalid_frame_count_fails_before_launch(tmp_path, frames):
    with pytest.raises(ValueError, match='--frames'):
        record_game.record(tmp_path / 'project.json', tmp_path / 'movie.mp4', frames)
