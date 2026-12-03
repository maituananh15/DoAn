# Emily protocol 2

WebSocket `/device`, authenticated before upgrade using `X-Device-ID: emily-01`
and `Authorization: Bearer <token>` (wrong credentials: HTTP 401). Only one
robot may connect at a time. The gateway listens on `127.0.0.1:8766`; the public
WSS endpoint terminates TLS upstream.

Every JSON control includes `type` and `session` (32 hex characters representing
16 random bytes, renewed on reconnect). Robot controls are limited to 1024 UTF-8
bytes. Fields below omit `type` and `session`.

| Direction | Type | Fields / meaning |
| --- | --- | --- |
| Server -> robot | `hello` | `protocol:2, heartbeat:10` |
| Robot -> server | `ready` | Must arrive within 5 seconds of `hello` |
| Server -> robot | `ready` | Handshake complete |
| Robot -> server | `ping` | `seq`: unsigned 32-bit integer; send regularly (e.g. every 5 s) |
| Server -> robot | `pong` | Echoes `seq` |
| Server -> robot | `state` | `state`: `idle`, `listening`, `thinking`, `speaking` |
| Server -> robot | `mic` | `on`: boolean; enabling resets expected mic sequence to zero |
| Server -> robot | `audio_begin` | `turn, rate:24000, total, window:262144, codec:"pcm16"` (gateway Emily; firmware vẫn nhận `"ima-adpcm"`) |
| Robot -> server | `audio_ready` | `turn`; permits audio transmission |
| Robot -> server | `audio_progress` | `turn, consumed`: cumulative **decoded PCM bytes** played |
| Server -> robot | `audio_end` | `turn`; all frames sent, including the final partial block |
| Robot -> server | `audio_done` | `turn, consumed`; all `total` bytes actually played |
| Server -> robot | `cancel` | `turn`; stop playback and discard buffered audio for this turn |
| Robot -> server | `pair_request` | Requests a temporary pairing code |
| Server -> robot | `pair_code` | `code`: six-digit string, `expires_in:300` seconds |
| Server -> robot | `pair_error` | Pairing code could not be created; connection stays open |

Binary frame layout (both directions):

| Offset | Size | Meaning |
| --- | --- | --- |
| 0 | 16 bytes | Raw session bytes |
| 16 | 4 bytes | Unsigned big-endian `turn` |
| 20 | 4 bytes | Unsigned big-endian `seq` |
| 24 | Remaining | `pcm16`: 2..4096 bytes of little-endian 16-bit mono PCM; `ima-adpcm`: one independent IMA ADPCM block |

ADPCM starts with `<HhBB` (little-endian sample count, signed predictor, step
index 0..88, reserved zero), then low nibble first. The predictor is the first
sample; block size is `6 + floor(sample_count / 2)` bytes. Decoded audio is mono
signed 16-bit little-endian PCM.

- Mic: 16 kHz, `turn=0`, 1..512 samples (6..262 ADPCM bytes; frame 30..286
  bytes). Sequence starts at 0 after **each** `mic{on:true}` and increments by
  exactly 1. The mic is initially off. Frames arriving while off are silently
  discarded, including in-flight frames from before muting.
- Speaker: 24 kHz, positive conversation `turn`, sequence starts at 0 for each
  stream and increments by 1. Blocks contain 1..2048 samples (up to 1030 ADPCM
  bytes). A new `audio_begin` replaces any previous playback and resets its
  buffer. Only one output stream is active.
- Audio credit counts decoded PCM bytes, never compressed/network bytes.
  `consumed` must be an even integer, monotonic, and no greater than bytes sent.
  At most 262144 unconsumed PCM bytes may be in flight. The server waits up to
  5 s for `audio_ready`, and up to 10 s when blocked on credit.
- `audio_end` alone does not complete speech. Only a matching `audio_done`
  with `consumed == total` notifies the conversation. Ready/progress/done for
  another or already cancelled/completed turn are silently ignored.
- Pairing codes are stored in the web SQLite database by default (`--store`),
  expire after 300 s, and can be redeemed once. A new request replaces the
  previous unused code for that device. `--no-store` keeps codes only in RAM
  and records history in the JSONL file selected by `--history`.
- The gateway updates device presence after a valid `ready` and each valid
  `ping`. Storage failures do not close the connection; pairing failures send
  `pair_error` instead of `pair_code`, without error details.

Malformed controls, wrong session, unknown type, invalid mic turn/sequence or
ADPCM, invalid current-stream credit, incomplete `audio_done`,
and handshake/receive timeouts close with **1008**. No received message for
25 s triggers the receive timeout. Internal conversation failures close with 1011.
A new authenticated connection replaces the current one, which is closed with
**1012** (the robot reconnected after a silent WiFi drop).
Disconnect cancels all connection tasks and releases the robot slot.
