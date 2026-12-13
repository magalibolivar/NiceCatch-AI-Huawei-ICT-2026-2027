# NiceCatch ESP-NOW protocol (pendant ⇄ master)

This document is the contract between the pendant (`pulsera/`, the ESP-NOW *slave*) and the
master (`master/`, plugged in at home: forwards data to the webapp over USB and/or straight to
Huawei Cloud IoTDA over WiFi, sends a few remote commands back down — `master/README.md`).

Implementation on this side: `main/espnow_protocol.h` (wire format, also the channel-search state
machine), `main/espnow_link.c` (transport). The copy in `master/main/espnow_protocol.h` must stay
byte-identical. This link is **in addition to**, not instead of, the existing USB-serial/NDJSON path
(`main/telemetry.c`, contract in `WEBAPP_COMPANION.md`) — that keeps working unchanged for local
dev with a cable plugged in.

## 1. Transport basics

- ESP-NOW, connectionless sends. The pendant runs WiFi in **station mode without ever associating
  to an access point** — `esp_wifi_start()` then straight to `esp_now_init()`. The master does the
  same in USB-only mode; in MQTT mode it also joins the home router (`master/README.md`).
- **Both ends must be on the same WiFi channel.** v3: the master's channel is not configured on the
  pendant any more. A master that joins a router *must* use the router's channel (a station can't
  choose), so the pendant **searches** for it (section 3). `NICECATCH_ESPNOW_CHANNEL` is only the
  first channel the pendant tries; after pairing it saves the channel in NVS and starts there on the
  next boot. In USB-only mode the master sits on `NICECATCH_MASTER_ESPNOW_CHANNEL` (default 1).
- **Both ends must be ESP32 running ESP-IDF with the same struct packing (`#pragma pack(1)`) and
  byte order.** Packets are sent as a raw memory image of `gl_espnow_packet_t`
  (`memcpy`/cast, no field-by-field serialization) — this is *not* portable to a non-ESP32 receiver
  without adding real serialization.
- Every message but the window fragments fits in ~40 bytes; window fragments are exactly 250 bytes
  (the ESP-NOW v1 cap, section 8).

## 2. Wire format

`main/espnow_protocol.h` (copied verbatim to `master/main/`) *is* the spec. Summary:

```c
#define GL_ESPNOW_MAGIC   0x474C   // "GL"
#define GL_ESPNOW_VERSION 3   // v2: variable-length packets + GL_MSG_WINDOW_FRAG
                              // v3: channel search (ANNOUNCE nonce/channel + GL_MSG_ACK), encryption

typedef enum { GL_MSG_ANNOUNCE=0, GL_MSG_SAMPLE, GL_MSG_EVENT, GL_MSG_STATUS, GL_MSG_CMD,
               GL_MSG_WINDOW_FRAG, GL_MSG_ACK } gl_msg_type_t;
typedef enum { GL_CMD_SET_ACTIVE=0, GL_CMD_SET_DEBUG_MODE, GL_CMD_RESET_ALERT } gl_cmd_type_t;

#pragma pack(push, 1)
typedef struct {
    uint16_t magic;   // GL_ESPNOW_MAGIC -- reject anything else outright
    uint8_t  version; // GL_ESPNOW_VERSION
    uint8_t  type;    // gl_msg_type_t
    union {
        struct { uint8_t active; uint8_t debug_mode;
                 uint8_t channel; uint32_t nonce; } announce;           // v3: + channel, nonce
        struct { uint32_t seq; float ax,ay,az,gx,gy,gz,temp; uint8_t fall_state; } sample;
        struct { uint8_t event; uint8_t state_after; uint32_t ts_ms;
                 float svm_g, peak_impact_svm_g, peak_gyro_dps, tilt_change_deg; } event;
        struct { uint8_t active; } status;
        struct { uint8_t cmd; uint8_t bool_arg; } cmd;
        gl_window_frag_t window_frag;   // v2, see section 8
        struct { uint8_t pendant_mac[6]; uint8_t channel; uint8_t flags;
                 uint32_t nonce; uint8_t tag[8]; } ack;              // v3, see section 3
    } body;
} gl_espnow_packet_t;
#pragma pack(pop)
```

**v2: packets are variable-length.** Each one goes on the air as the 4-byte header plus *that
type's* body (`gl_packet_size(type)`), not `sizeof(gl_espnow_packet_t)` -- otherwise every 100 Hz
sample would be padded to the 250-byte size of a window fragment.

Every received packet must be validated before trusting `type`/`body`: call
`gl_packet_is_valid(data, len)`, which checks `magic == GL_ESPNOW_MAGIC`, `version ==
GL_ESPNOW_VERSION`, a known `type`, and `len == gl_packet_size(type)`. Anything else (including any
other device's unrelated ESP-NOW traffic, which will land in the same recv callback) gets silently
dropped. Copy only `len` bytes into a zeroed `gl_espnow_packet_t`.

Versions don't interoperate (different version byte, different lengths): flash the pendant and
the master together. v2 -> v3 changed the ANNOUNCE size, added `GL_MSG_ACK` and made unicast
encrypted when keys are provisioned.

### `fall_state` / `event` integer mapping

These two fields carry the exact same enum values as `fall_state_t` / `fall_event_type_t` in this
repo's `main/fall_detector.h` (not `#include`d into the protocol header, to keep it portable —
just duplicate the mapping):

| `fall_state` (sample.fall_state, event.state_after) | value |
|---|---|
| warmup | 0 |
| idle | 1 |
| free_fall | 2 |
| impact_confirm | 3 |
| fall_confirmed | 4 |

| `event` (event.event) | value |
|---|---|
| free_fall_suspected | 0 |
| impact_detected | 1 |
| false_alarm_freefall_timeout | 2 |
| false_alarm_not_still | 3 |
| fall_confirmed | 4 |
| sos | 5 |
| ai_fall | 6 |
| checkin_ok | 7 |

`sos` (5) is not a fall-detector transition: it's the SOS button (hold 3 s, `main/sos.c`). It
travels as a regular `GL_MSG_EVENT` with `peak_*`/`tilt` = 0, `fall_state` = whatever state the
detector was in, and is **sent 3 times, 1 s apart, with the same `ts_ms`** (ESP-NOW has no
delivery guarantee). Receivers deduplicate by `ts_ms`. It works even while detection is paused
and stays latched (LED in alert mode) until `GL_CMD_RESET_ALERT`.

`checkin_ok` (7): wearer check-in (`main/checkin.c`, only with a buzzer fitted). The on-pendant
model saw a doubtful fall (0.5 <= p < 0.95) in a rejected impact, the pendant beeped and the
wearer answered with a short press ("I'm OK"). Same `ts_ms` as that `false_alarm_not_still`;
nothing is latched. With no answer within `CONFIG_NICECATCH_CHECKIN_S` the pendant sends
`ai_fall` as below. With p >= 0.95, or without a buzzer, `ai_fall` goes out at once.

`ai_fall` (6) is not a state-machine transition either: it's the on-pendant model (`main/edge_ai.c`,
the same MindSpore CNN the cloud serves) classifying the window of an impact the state machine
rejected (`false_alarm_not_still`) as a fall. It reuses that event's `ts_ms`, `peak_*` and `tilt`
(so receivers can match it with the window, whose `impact_ts_ms` is 0-8 s earlier), comes with
`state_after` = 4 and latches exactly like `fall_confirmed`: LED in alert mode until
`GL_CMD_RESET_ALERT`. It arrives a few tens of ms after the `false_alarm_not_still` (the model runs
in a background task). Same packet size as every other event: no protocol version change.

These line up with the string names already used in the existing UART JSON contract
(`WEBAPP_COMPANION.md` section 3/3.1) if the master wants to re-emit matching JSON for the webapp.

## 3. Discovery / pairing (v3: channel search, no hardcoded MAC or channel)

Neither side hardcodes the other's MAC address or the channel:

1. The pendant adds the broadcast address (`FF:FF:FF:FF:FF:FF`) as an unencrypted peer (channel 0
   = "the current one") and **searches**: it switches to a channel, broadcasts `GL_MSG_ANNOUNCE`
   (with that `channel` and a random `nonce`), waits `GL_SCAN_DWELL_MS` (200 ms) for an ACK and
   moves to the next channel, 1..`NICECATCH_ESPNOW_MAX_CHANNEL` (13; 11 in the US). A full sweep
   takes ~2.6 s. It starts on the channel saved in NVS (`nicecatch`/`espnow_last_ch`) or on
   `NICECATCH_ESPNOW_CHANNEL`.
2. The master, on a valid `GL_MSG_ANNOUNCE`, learns the pendant's MAC from
   `esp_now_recv_info_t.src_addr`, adds it as a peer (channel 0, encrypted with the LMK when keys
   are set), remembers the nonce and answers with a **broadcast** `GL_MSG_ACK`: `pendant_mac`,
   its current `channel` (the router's in MQTT mode), `flags`, the echoed `nonce` and, with
   encryption, `tag`. It's broadcast because the pendant can't decrypt anything yet.
3. The pendant accepts the ACK only if `pendant_mac` is its own MAC, `nonce` is the one it's
   announcing with, the encryption flag matches its own setting and (with encryption) the tag is
   valid. Then it adds the master as a peer (encrypted with the LMK when keys are set), locks on the
   channel and sends all telemetry there by unicast.
4. **Heartbeat**: the master sends a unicast `GL_MSG_ACK` (same content) every `GL_HEARTBEAT_MS`
   (2 s) to the last pendant that announced. Any valid ACK or `GL_MSG_CMD` from the master keeps
   the pendant locked. After `GL_LINK_TIMEOUT_MS` (7 s) of silence — or 20 unicasts in a row not
   acked at MAC level — the pendant forgets the master, picks a new nonce and searches again,
   starting from the last good channel. This covers a master reboot, a router that changes channel
   and a master that loses WiFi (while it reconnects its radio scans and ESP-NOW goes deaf).
5. The master also counts a heartbeat acked at MAC level as "pendant alive", so a paused pendant
   (no samples) doesn't show `{"type":"link","paired":false}`.
6. **Commands are accepted only from the master learned through a verified ACK** (v2 accepted the
   first sender of any valid command).
7. Telemetry (`SAMPLE`/`STATUS`/other events) sent while there's no master is dropped (lossy by
   design). **Critical events** (`fall_confirmed`, `sos`, `ai_fall`, `checkin_ok`) are not: up to 4 wait in the
   pendant and go out as soon as it pairs again; they're also sent waiting for the MAC-level ack
   (3 attempts) and kept if the master didn't ack them.

`GL_MSG_ANNOUNCE.body.announce.active` reflects the pendant's current wear/pause state at the time
of the broadcast. `debug_mode` in `ANNOUNCE` is always `0` — it can only become `1` after a master
has already set it via `GL_CMD_SET_DEBUG_MODE`.

The search state machine (`gl_chan_scan_*` in `espnow_protocol.h`) and the ACK tag are tested on
the PC: `tests_host/test_master_chan_scan.c`.

## 4. Commands (master → pendant, `GL_MSG_CMD`)

| `cmd` | `bool_arg` | Effect on the pendant |
|---|---|---|
| `GL_CMD_SET_ACTIVE` (0) | 1 = arm, 0 = pause | Same code path as the physical power button (`set_active()` in `main/hello_world_main.c`): wakes/sleeps the MPU-6050, resets the fall-detector baseline on arm, updates the status LED, and re-broadcasts `GL_MSG_STATUS`. |
| `GL_CMD_SET_DEBUG_MODE` (1) | 1 = on, 0 = off | While on, every sample is sent over ESP-NOW (not just the decimated ~10Hz UART rate) — this is "modo debug", intended for live analysis on the webapp via the master. Doesn't affect the existing UART decimation at all. |
| `GL_CMD_RESET_ALERT` (2) | ignored | Clears a latched `FALL_CONFIRMED` state (`fall_detector_reset()`) — until now this existed in the firmware with nothing calling it. This is the remote equivalent of the manual reset described in `WEBAPP_COMPANION.md` section 4, without needing to power-cycle the pendant. |

## 5. Telemetry (pendant → master)

- `GL_MSG_SAMPLE`: one sensor reading + current `fall_state`. Sent at the same ~10Hz decimation as
  the UART path, or every sample (~100Hz) while `debug_mode` is on.
- `GL_MSG_EVENT`: sent immediately (never decimated) on every fall-detector phase transition —
  same events as `WEBAPP_COMPANION.md` section 3.1, same field meanings.
- `GL_MSG_EVENT` with `event` = 5 (`sos`): SOS button, see the mapping table in section 2.
- `GL_MSG_EVENT` with `event` = 6 (`ai_fall`): fall found by the on-pendant model, see section 2.
- `GL_MSG_EVENT` with `event` = 7 (`checkin_ok`): the wearer answered the check-in, see section 2.
- `GL_MSG_STATUS`: sent whenever `active` changes (short button press or `GL_CMD_SET_ACTIVE`).
- `GL_MSG_ACK` (v3, master -> pendant): discovery answer and heartbeat, section 3.
- `GL_MSG_WINDOW_FRAG` (v2): fragments of the signal window around each impact -- section 8.
- `GL_MSG_ACTIVITY` (appended type, v3 kept): every 15 min, 15 per-minute activity summaries
  (`gl_activity_t`, 128 bytes; `pulsera/main/activity_summary.h`): mean dynamic acceleration (mg), steps,
  still seconds, posture (low nibble: 0 upright, 1 reclined, 2 lying, 3 no data; high nibble: get-ups
  from lying), seconds lying, lowest 1 s std of |a| (mg), seconds covered. `seq` +1 per packet (a gap =
  lost minutes), `end_uptime_s`, flag `GL_ACTIVITY_FLAG_UP_LEARNED`. Not critical: dropped if there's no
  master. The master forwards it as `{"type":"activity",...}` with its own clock (`rx_unix`), sent only
  when online (not queued: the bulk slots are for windows). An older master drops it as unknown.

## 6. Security (v3) and what's still not covered

**Encryption (PMK + LMK).** With both keys provisioned on both ends, every unicast frame
(telemetry, windows, commands, heartbeat) is encrypted and authenticated by ESP-NOW itself (CCMP):
`esp_now_set_pmk(PMK)` at init and each peer added with `encrypt = true` and the LMK. Broadcast
can't be encrypted, so the discovery frames are plaintext: `ANNOUNCE` carries nothing secret, and
the `ACK` carries `tag` = first 8 bytes of HMAC-SHA256(LMK, `"GLACK3"` | master MAC | pendant MAC |
channel | flags | nonce LE) (`gl_ack_tag_input()`, `master/main/gl_hmac_sha256.c`, compiled into
both firmwares), so a forged ACK can't make the pendant adopt another "master". The nonce changes on
every search, so an old ACK can't be replayed.

**Provisioning.** Two random 16-byte keys, the **same on the pendant and the master**:

```
python -c "import secrets; print(secrets.token_hex(16)); print(secrets.token_hex(16))"
```

- Kconfig: `idf.py menuconfig` -> *NiceCatch (collar) -> ESP-NOW link* (`NICECATCH_ESPNOW_PMK`,
  `NICECATCH_ESPNOW_LMK`) and *NiceCatch master* (same names). They end up in `sdkconfig`, which is
  git-ignored: never put them in `sdkconfig.defaults`.
- or NVS, namespace `nicecatch`, string keys `espnow_pmk` / `espnow_lmk` (32 hex chars), which win
  over Kconfig. On the master: over USB, `{"cmd":"set_config","key":"espnow_lmk","value":"..."}`
  then `{"cmd":"reboot"}`. On the pendant: an NVS partition image (`nvs_partition_gen.py`, see
  `master/README.md`).

Empty keys = no encryption (a loud warning at boot). If one end encrypts and the other doesn't, or
the LMKs differ, the pendant ignores the ACKs and logs why: they never pair, nothing is half-open.

Still not covered:

- **Discovery is unauthenticated without keys**, and an attacker in range can always jam the radio
  or answer ANNOUNCEs to slow the search down (denial of service, not control).
- **No multi-slave / multi-master support.** One pendant, one master; the last pendant that
  announces is the master's pendant.
- **No deep-sleep / wake-window integration** (`esp_now_set_wake_window` etc.).
- **Current draw**: the radio is always on; the search adds an `ANNOUNCE` every 200 ms while there's
  no master.

## 7. Master side

`master/` in this repo (`master/README.md`): ESP-NOW reception, window reassembly, USB JSON lines,
direct MQTT/TLS uplink to IoTDA with an offline queue, ACK/heartbeat and encryption. The webapp side
(buttons, the `{"cmd":...}` lines it writes, `{"type":"link",...}`) is `WEBAPP_COMPANION.md`
section 10.

## 8. Signal window (v2, NiceCatch)

Every time the fall detector resolves an impact (`IMPACT_CONFIRM` -> `fall_confirmed` or
`false_alarm_not_still`), the pendant sends the raw signal around it so the cloud model can decide
on **every impact**, not only on the ones the state machine confirms (see `modelo/README.md`: on
FallAllD that raises recall from 59 % to 82 % at 96 % precision).

- **Window:** 1.5 s before + 2.5 s after the impact at 100 Hz = 400 samples (`GL_WINDOW_PRE_SAMPLES`
  = 150, `GL_WINDOW_TOTAL_SAMPLES` = 400). It ends exactly when the state machine resolves, because
  the confirmation window is also 2.5 s.
- **Samples:** raw MPU-6050 counts, int16, 6 axes (ax, ay, az, gx, gy, gz). Divide by
  `accel_lsb_per_g` (4096 at ±8 g) and `gyro_lsb_per_dps_x10 / 10` (65.5 at ±500 °/s).
- **Fragments:** 19 samples each -> 22 fragments of 250 bytes (the ESP-NOW maximum). Every
  fragment repeats the window metadata (`window_id`, `impact_ts_ms`, `total_samples`,
  `pre_samples`, `outcome`, scales), so any one of them describes the window.
- **Pendant side** (`main/window_capture.c`): ring buffer of the last 512 samples (~6 KB). One
  fragment per 10 ms main-loop iteration (~220 ms per window), retried if the TX queue is full, so
  sampling never blocks. A newer window replaces one still being sent. If the master is unreachable
  long enough for the ring to overwrite the window, it's dropped.
- **Master side** (`master/main/window_reassembly.c`): rebuilds the window and emits one line (USB and/or
  IoTDA, as `{"name":"window","content":<line>}`):

```json
{"type":"window","id":7,"impact_ts_ms":123456,"outcome":"fall_confirmed","hz":100,
 "pre":150,"n":400,"accel_lsb_per_g":4096,"gyro_lsb_per_dps":65.5,"data":"<base64>"}
```

  `data` = n x 6 int16 little-endian, sample after sample. Reference decoder:
  `modelo/window_format.py`. If a fragment is missing when the next window starts, or after 2 s:
  `{"type":"window_incomplete","id":7,"received":21,"expected":22}`.
- **Tests:** `tests_host/` builds the real C code (fall detector + capture + reassembly) on a PC and
  checks it against FallAllD, including retries and a lost fragment.
