"""Export a fixed-step Node Engine replay to an H.264/AAC MP4."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from editor.core.codegen import generate_node_code
from editor.core.document import save_json
from editor.core.projects import compile_project, project_snapshot
from editor.core.registry import ROOT
from editor.core.runtime_build import current, fingerprint


FPS = 60
SAMPLE_RATE = 48000
PCM_BYTES_PER_FRAME = SAMPLE_RATE // FPS * 2 * 4  # stereo float32
MAX_FRAMES = (1 << 30) // PCM_BYTES_PER_FRAME  # native WAV capture limit
VIEW = 'node_view.exe' if os.name == 'nt' else 'node_view'


def preview(project, ir):
    source = generate_node_code(ir)
    code_hash = hashlib.sha256(source.encode()).hexdigest() if 'rt::RegisterNodeCode(' in source else None
    expected = fingerprint()
    local = project.parent / 'build' / VIEW
    for path in ((local,) if code_hash else (ROOT / 'build' / VIEW, local)):
        if current(path, expected, node_code=code_hash):
            return path
    raise RuntimeError('Rebuild the native preview with Build Game for this project or tools/build.ps1')


@contextmanager
def child(command, log, **options):
    """Stop the producer and encoder before removing their workspace on cancellation."""
    with log.open('wb') as errors, subprocess.Popen(command, stderr=errors, **options) as process:
        try:
            yield process
            if process.wait(timeout=60):
                raise RuntimeError(f'{Path(command[0]).name} failed')
        except Exception as error:
            if process.poll() is None:
                process.kill()
            process.wait()
            detail = log.read_text('utf-8', errors='replace').strip()
            if detail:
                raise RuntimeError(f'{error}\n{detail}') from error
            raise
        finally:
            if process.poll() is None:
                process.kill()


def capture(command, ffmpeg, folder, frames):
    # Keep only compressed video, the native mix and BMPs awaiting encoding.
    encode = [ffmpeg, '-v', 'error', '-xerror', '-f', 'image2pipe', '-framerate', str(FPS),
              '-c:v', 'bmp', '-i', 'pipe:0', '-vf', 'pad=ceil(iw/2)*2:ceil(ih/2)*2',
              '-c:v', 'libx264', '-threads', '2', '-pix_fmt', 'yuv420p', '-preset', 'veryfast',
              folder / 'video.mp4']
    env = dict(os.environ, SDL_WINDOW_ACTIVATE_WHEN_SHOWN='0', SDL_AUDIO_DRIVER='dummy')
    count = 0
    size = None
    with child(encode, folder / 'encoder.log', stdin=subprocess.PIPE) as encoder:
        with child(command, folder / 'runtime.log', stdout=subprocess.PIPE, env=env) as game:
            for line in game.stdout:
                event = json.loads(line)
                if event['event'] == 'node_error':
                    raise RuntimeError(event['message'])
                if event['event'] != 'capture_done':
                    continue
                frame = folder / f'{count}.bmp'
                if Path(event['path']) != frame:
                    raise RuntimeError(f'Expected replay frame {count}')
                dimensions = event['width'], event['height']
                if size and size != dimensions:
                    raise RuntimeError('Game window size changed during recording')
                size = dimensions
                with frame.open('rb') as image:
                    shutil.copyfileobj(image, encoder.stdin)
                frame.unlink()
                count += 1
        if count != frames:
            raise RuntimeError(f'Game stopped after {count} of {frames} frames')
        encoder.stdin.close()


def record(project, output, frames, input_replay=None, ui_replay=None):
    if not 1 <= frames <= MAX_FRAMES:
        raise ValueError(f'--frames must be between 1 and {MAX_FRAMES}')
    if output.suffix.lower() != '.mp4':
        raise ValueError('Choose an .mp4 output path')
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise RuntimeError('Install FFmpeg with libx264 and AAC on PATH')
    project = project.resolve()
    ir = compile_project(project_snapshot(project))
    executable = preview(project, ir)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix='.record-') as workspace:
        folder = Path(workspace).resolve()
        audio = folder / 'mix.wav'
        save_json(folder / 'game.ir.json', ir)
        command = [executable, '--ir', folder / 'game.ir.json', '--project-root', project.parent,
                   '--save-root', folder / 'saves', '--frames', str(frames),
                   '--capture-frames', folder, '--audio-output', audio]
        if input_replay:
            command.extend(['--input-replay', input_replay.resolve()])
        if ui_replay:
            command.extend(['--ui-replay', ui_replay.resolve()])
        capture(command, ffmpeg, folder, frames)
        if audio.stat().st_size != 44 + frames * PCM_BYTES_PER_FRAME:
            raise RuntimeError('Native audio length differs from the replay duration')
        movie = folder / 'recording.mp4'
        mux = [ffmpeg, '-v', 'error', '-xerror', '-nostdin', '-i', folder / 'video.mp4', '-i', audio,
               '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k',
               '-movie_timescale', str(SAMPLE_RATE), '-movflags', '+faststart', movie]
        result = subprocess.run(mux, stderr=subprocess.PIPE)
        if result.returncode:
            raise RuntimeError(result.stderr.decode('utf-8', errors='replace').strip() or 'FFmpeg mux failed')
        movie.replace(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path, help='Project manifest (.nen or project.json)')
    parser.add_argument('--frames', type=int, required=True, help=f'Number of frames at {FPS} fps')
    parser.add_argument('--output', type=Path, required=True, help='Destination MP4')
    parser.add_argument('--input-replay', type=Path)
    parser.add_argument('--ui-replay', type=Path)
    args = parser.parse_args()
    try:
        record(**vars(args))
    except KeyboardInterrupt:
        print('Recording interrupted', file=sys.stderr)
        return 130
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    print(f'Saved {args.output} ({args.frames} frames at {FPS} fps, {args.frames / FPS:.3f} s)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
