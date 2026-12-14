# Repeated NodeSCP replays

Enable NodeSCP in the editor, open a project with a current preview build and start a [streaming client](nodescp.md). For a project whose main graph includes a game start node named `start` with a free output, send one line at a time.

```json
{"method":"project.read"}
{"replay":180,"graph":"start>>sets(score=10)"}
{"replay":180,"graph":"start>>sets(score=25)"}
```

The second snapshot should report 25 for `variables.score`. Each draft starts from the current graph in the editor. Revision checks run before compilation and again before the reply. If the project changes during replay, read it again before submitting the next draft.

The editor can reuse one headless process for successive replays of a project on the shared preview build. Each simulation creates a fresh runtime context and reads the current IR, assets and input. A private save directory belongs to one request. Only a paired `restart` in that request reuses its saves. The combined frame limit is 10,000. The maximum combined snapshot size is 32 MiB.

Project-local builds use a fresh process for every run because embedded C++ hooks can retain static data. The editor also starts a new worker when changing project directories or executables. A worker exits after 15 seconds idle, on cancellation, on native error or when disabling NodeSCP. To release the shared executable immediately before an external Windows rebuild, disable NodeSCP.

## Native protocol

The editor starts `node_preview --worker` and waits for the line `node-preview/1`. Older builds that reject this option run in the original one-shot mode. This fallback happens before the first simulation command. An interrupted command returns an error to prevent duplicating game actions.

Each input line contains a JSON array of ordinary headless command-line arguments. Supply absolute paths for `--ir`, `--project-root`, `--save-root` and `--output`. Each output line contains either JSON `null` after a successful snapshot write or a diagnostic object. Closing stdin stops the worker. The one-shot CLI keeps its existing arguments and output.
