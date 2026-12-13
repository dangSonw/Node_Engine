# Native LAN games

Start the same exported SDL game on a trusted LAN. The host binds its own IPv4
address and the other players use that address to join. For a local test, run
the two commands in separate terminals.

```powershell
.\node_game_view.exe --host-game 127.0.0.1:7777
.\node_game_view.exe --join-game 127.0.0.1:7777
```

Replace `127.0.0.1` with the host's LAN address for multiple computers.
`node_view.exe --ir game.ir.json --project-root .` accepts the same flags.
Without either flag the replication journal stays local and the runtime opens
no game socket. LAN playback with `--frames` uses the configured FPS cap so
both processes have time to exchange snapshots.

## Wire the graph

Use **Get Replication Authority** at scene startup and branch on the role.
The host initializes as `server` and each joining player as `owner`.

| Graph | Publish Replicated Value | Get Replicated Value |
| --- | --- | --- |
| Host | `state/score` = `42` | `peer/1/input/move` reads player 1's movement |
| Player | `input/move` = `left` | `state/score` reads the host's score |

Read incoming values in **On Update**. The host decides how to validate
movement, advance gameplay and publish results. Only the two outgoing prefixes
in the table travel over the network. Reserve `peer/` for host-side incoming data
and `state/` for incoming data on players. A client can read `net/slot` to get
its assigned slot from `1` through `4`. The host sees `peer/1/connected` equal
to `1` while that player is present. Missing keys read as empty strings.

## Timing and limits

- Up to four clients send a full UDP input snapshot every 50 ms during play.
  The host replies with its latest state. Newer snapshots supersede older ones.
  Hold inputs across ticks or use counters for events that must survive packet loss.
- Two seconds without a valid update clears the corresponding remote values
  and slot. A running client retries automatically when the host returns.
  Slots are temporary and can be reused.
- Each snapshot supports 16 string fields, 48 UTF-8 bytes per name after
  the prefix, 256 bytes per value and 1,200 bytes for the whole encoded packet.
  An over-budget snapshot is skipped as a unit. **Accepted** on the publish
  node reports a local journal write. **Get Replication Revision** also advances
  once per update when incoming values change.
- The game polls a nonblocking socket for up to 16 packets per frame. This
  transport is intended for trusted LANs with small shared state. It uses
  plaintext UDP without participant authentication or guaranteed delivery.

Run `python -m pytest -q tests/test_lan_game.py` after building `node_view`.
Set `NODE_ENGINE_LAN_VIEWER` to point the test at a separate native build.
