# Realtime channel (browser ↔ console)

*Implemented in `cozmonaute/realtime.py` (server) and `frontend/ts/app.ts` (page). Transport only: the
robot link (UDP, firmware 2381) and `MotionGate` are untouched. Not yet validated with a real browser
on the LAN or on a robot.*

The page used to poll the HTTP API: status about every 800 ms, camera every 300 ms, drive every 180 ms.
One WebSocket, `GET /api/live`, now carries the three. The HTTP routes remain, both as the polling
fallback and as a second path for Stop.

## Why a WebSocket, standard library only

Status and camera only go server → page, which SSE would cover, but drive and Stop go the other way and
should not each open an HTTP request. One bidirectional socket serves all three and keeps one
authentication point. The server is `http.server`, so the handshake and framing (RFC 6455: small, masked,
unfragmented text frames from the page; text and binary frames to it) are implemented in one small module
without a new dependency.

## Authorization

The handshake is an ordinary `GET` and passes the same gates as the rest of the API, in this order:

1. `Host` must be one of the console's names (DNS-rebinding protection).
2. Access key: this computer, or a device carrying the access cookie. The key in the address is **not**
   accepted on `/api/live`. Without it: `401`, nothing is upgraded.
3. `Origin`: if present, it must be `http://<Host>`, the `Host` compared in lower case (a name typed as
   `DEMO-HOST.local:8765` matches the lower-case origin a browser sends). A browser always sends it, so a page of another site
   cannot drive the robot through a visitor's browser (`403`). A client without `Origin` is not a browser
   page and has passed step 2.
4. WebSocket version 13 and a valid key (`400` / `426`), then at most 8 live connections (`503`).

## Messages

JSON text frames. The camera is a binary frame holding one JPEG.

| Direction | Message | Meaning |
| --- | --- | --- |
| → page | `{"type":"hello","version":1,"status_ms":500,"camera_ms":250}` | on connection |
| → page | `{"type":"status","data":{…}}` | light status (see below), about every 500 ms |
| → page | binary JPEG | latest camera frame, at most every 250 ms, never the same frame twice |
| → page | `{"type":"stop","ok":true}` | Stop was executed |
| → page | `{"type":"error","for":"drive","message":"…"}` | refused message or command, shown like an HTTP error |
| page → | `{"type":"drive","left":40,"right":40}` | same fields and limits as `POST /api/command/drive` |
| page → | `{"type":"stop"}` | same as `POST /api/command/stop` (also cancels the planner) |
| page → | `{"type":"camera","enabled":true}` | start or stop the frames (hidden pages unsubscribe) |

Commands run through `robot.command`, so `MotionGate`, Stop priority, explicit Resume and the 600 ms wheel
timeout apply as for HTTP. The channel adds no motion authority and no new command.

## Light status

`GET /api/status` weighed about 29 KB on the robot, and the push repeats it every 500 ms. The pushed status is
the same object **minus** the fields the page does not read continuously, so it is much lighter:

- dropped: `memory` (the largest, about 16 KB), `world`, `saved_cubes`, `cube_diagnostics`;
- truncated: `events` keeps only its last 12 items (the page shows 8);
- everything else is identical, so the safety state (`companion`, `telemetry`, `lifecycle`…) is never
  withheld from the push.

`GET /api/status` is unchanged and complete. The page merges each pushed status over the last known full one
(the dropped fields keep their last value) and, while the channel is fresh, fetches the full status over HTTP
about every 30 s to renew them. That answer only renews the dropped fields when a push is newer than the
request. Without a fresh channel the page polls the full status as before. The channel adds no field, no
authority and no change to Stop, drive or the motion gate.

## Stop

- The socket's reading thread never writes and never drives. Drive messages go to a latest-wins slot run by
  another thread; **Stop runs on the reading thread at once**, empties that slot and voids a drive message
  not yet executed. It cannot wait behind drives, status or camera frames, nor behind a page that stopped
  reading.
- The page sends Stop on the socket **and** over HTTP (`POST /api/command/stop`) at the same time. Each path
  works without the other; a second Stop is harmless.

## Backpressure

- Status and camera each have one slot per connection: a newer value replaces the waiting one, so stale
  frames are dropped, never queued. Replies and pongs share a queue of 16 that drops its oldest entry.
- The status is only prepared when the previous one has left.
- A page that cannot take a message in 5 s is disconnected (close code 1013); a page silent for 45 s,
  pings every 15 s included, is disconnected. Client messages are limited to 2 KiB.
- On server shutdown (Ctrl+C, SIGTERM) the console closes every live channel with code 1001 before closing
  the server, then puts the robot to sleep. Handler threads are daemons, so a connected page never delays
  that. Closing a channel is idempotent: one close frame, whichever thread ends it first.
- Long animations are unaffected: the channel carries no animation data and has no per-command timeout.

## Fallback and reconnection

- The page polls exactly as before unless the socket is open **and** a status arrived in the last 3 s; the
  camera is fetched over HTTP in the same case. A browser without WebSocket never leaves polling.
- Closing the socket triggers an immediate poll. The page reconnects with exponential backoff from 1 s to a
  30 s cap, with jitter; a delivered status resets it. A refused handshake therefore retries slowly while
  the page keeps working on polling.
- Drive messages use the socket only while it is open **and** its status is fresh (3 s); otherwise
  `POST /api/command/drive`. A half-open socket (server gone without a close) therefore stops swallowing
  drives as soon as the pushed status goes stale.

## Idle camera

The session watchdog checks every 100 ms under the session lock. An awake companion in
`observing` or `idle` needs **4 uninterrupted seconds** of quiet capture before it pauses
the wire for **12 seconds**. It then starts another 4-second burst. These provisional
timings use monotonic time and take effect on the first eligible tick.

- Every HTTP fetch or subscribed WebSocket frame request counts as a viewer for 4 seconds,
  even when there is no image yet. It wakes capture on the next tick. The quiet interval
  starts after that window expires, so the first pause comes at least 8 seconds after
  the last request. Status keeps `camera` true during a pause so clients can resubscribe.
  `camera_paused` reports the pause. Cached frames are discarded when pausing.
- Touch, pickup, put-down, shaking, cube interaction and user robot commands (including
  voice calls) interrupt a pause and reset the timer. Stop or loss of companion control
  ends an idle pause and restores the previously active stream while awake. This leaves
  the Stop latch intact. If capture cannot restart, both camera flags become false.
  Explicitly enabling camera, detection or following requests continuous capture for
  the connection. An explicit camera-off preference takes precedence. Starting sleep
  leaves a paused stream off. Entering sleep turns off any active stream.
- Activity keeps capture running through games, sequences, navigation, exploration,
  searches, docking, learning, playback and lifecycle transitions. Recent faces,
  movement, cube sightings, gaze following, hands and colour work also defer pauses.
  Visual events alone cannot be sensed while capture is off. A brief event can be missed.
  Cliff protection continues to use telemetry.
- Browser frames use JPEG quality 88. Both canvases request high-quality smoothing
  when drawing. The browser controls the final display scaling.

Before tuning the timings, measure camera restart latency, detection after a pause,
battery use and JPEG throughput on supervised hardware. No power savings have been measured.

## Tests

`tests/integration/test_camera_duty.py` (fake camera timing, activity and inhibitors),
`tests/integration/test_realtime.py` (handshake, key, Origin, messages, Stop preemption, backpressure, limits) and the
last block of `tests/test_interface.js` (page: push, drive, Stop, fallback, backoff).
