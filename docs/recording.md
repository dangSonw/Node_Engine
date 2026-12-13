# Record a game replay

Run these commands from the repository root with a current native GPU
preview and FFmpeg on PATH. The encoder needs `libx264` and `aac`. Build
the preview with `tools/build.ps1` after native source changes. For projects
with embedded C++ nodes, use **Build Game** in the editor for that project.

```powershell
.\.venv\Scripts\python.exe -m tools.record_game examples/audio_demo/project.json --input-replay examples/audio_demo/input-replay.json --frames 42 --output clips/audio.mp4
.\.venv\Scripts\python.exe -m tools.record_game examples/camera_demo/project.json --input-replay examples/camera_demo/input-replay.json --frames 60 --output clips/camera.mp4
```

Pass a saved `.nen` or `project.json` manifest. The command compiles the
saved scenes and graphs for the native preview. Supply an [input replay](input.md),
a UI replay with `--ui-replay`, or both. Omit both to record scripted gameplay.
The recorder ignores live gameplay input and uses a temporary save directory.
Keep the GPU window open at its initial size until the command completes.

Each tick advances the game by 1/60 second. Frame zero shows the result of
the first update, including replay events for tick zero. The same update
produces 800 stereo samples at 48 kHz, including silence for games without
sounds. The recorder encodes each completed GPU frame, then muxes the
native mix with the H.264 video. A 600-frame recording lasts 10 seconds
regardless of rendering speed. The native 1 GiB WAV limit allows up to
167,772 frames per clip.

Frame numbers start at zero. For example, at normal speed with no pauses,
a cutscene cue scheduled at 0.5 seconds on initial scene load fires during
update 30. Its effects appear in frame 29 (timestamp 29/60 seconds) and
its audio block starts at stereo sample frame 23,200. This follows the
[Delay scheduler](flow-control.md#delay-and-wait-until), which counts the
first update toward the delay. A replay input assigned to frame 1 instead
takes effect in frame 1, whose audio block starts at sample frame 800.

The recorder stages files beside the destination and replaces an existing
MP4 only after successful encoding. Ctrl+C cancels the export. An early
game exit, capture error or incomplete audio mix also cancels it.

To check the example with ffprobe, expect 42 video frames at 60 fps
and two streams starting at zero and lasting 0.700 seconds.

```powershell
ffprobe -v error -show_entries stream=codec_name,nb_frames,r_frame_rate,sample_rate,start_time,duration -of compact clips/audio.mp4
```
