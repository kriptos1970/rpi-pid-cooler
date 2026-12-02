# Verification log

Historical hardware and packaging checks. Current behaviour, requirements and
test commands are in the [README](../README.md) and
[README italiano](../README.it.md); this file records what was actually run and
observed.

Date: 2026-11-30
Host: macOS, Python 3.13, Docker 29.9.2 (aarch64)

## Passed locally

| Check | Command | Result |
|---|---|---|
| Unit tests | `.venv/bin/pytest -q rpi_fan_pid/tests` | **44 passed** |
| Lint | `.venv/bin/ruff check rpi_fan_pid` | **All checks passed** |
| Byte-compile | `.venv/bin/python -m compileall -q rpi_fan_pid/controller` | exit 0 |
| YAML parse | PyYAML on `config.yaml`, `build.yaml`, `repository.yaml` | OK |
| Shell syntax | `bash -n` on both s6 run scripts | OK |
| Docker build | `docker build --platform linux/arm64 --build-arg BUILD_FROM=ghcr.io/home-assistant/aarch64-base-debian:bookworm ...` | exit 0; two `InvalidDefaultArgInFrom` warnings are expected because the HA builder supplies `BUILD_FROM` |
| Image imports | `docker run ... -c "import controller.main, controller.mqtt"` | `image-imports-ok` |
| Invalid config | controller with `output_min > output_max` | exit 2, `Invalid configuration: output_min must be <= output_max` |
| MQTT retained state | local Mosquitto 2 + publisher + late subscriber | 7 retained messages: 3 discovery, 3 state, 1 availability; `MQTT-RETAINED-OK` |
| pigpio failure path | controller in image without pigpiod | waits up to 10 s for the port, logs `pigpio unavailable at startup` and retries every 2 s; SIGTERM stops cleanly |
| Orphan cleanup | HA MCP `ha_remove_entity` | 2 removed; both return `ENTITY_NOT_FOUND` on re-read |
| Brand assets | `rpi_fan_pid/icon.png`, `rpi_fan_pid/logo.png` | Present; used by the add-on store and README |

## Code hygiene (2026-12-01)

- The `Config` dataclass is now the only source of Python defaults, and it
  matches `config.yaml`: `pwm_mode: auto`, `pwm_frequency: 25000`,
  `pigpiod_options: "-s 2"`.
- `Config.from_mapping()` derives its fallbacks from `Config()` instead of
  repeating them, so a value is defined once.
- `tests/test_config.py::test_defaults_match_config_yaml` fails if the
  dataclass and the shipped add-on options diverge again (58 tests total).
- README stale references to "software PWM at 100 Hz" corrected to 20 kHz.

## Safe PWM fallback (2026-12-01)

- New backend selection in `controller/auto.py`: `pwm_mode: auto` tries
  `/sys/class/pwm/pwmchip0` at 25 kHz and, if the chip is missing, read-only
  or cannot be configured, falls back to pigpio software PWM at 20 kHz.
  `pwm_mode: sysfs` is strict and raises instead; `hardware` and `software`
  keep the old pigpio behaviour.
- New `controller/sysfs_pwm.py`: exports the channel, sets `period` to
  40 000 ns (25 kHz), writes `duty_cycle` in nanoseconds, enables the
  channel and leaves it enabled on close. A partial failure disables and
  unexports the channel before the fallback starts, so two owners never
  drive GPIO 18 at the same time.
- Status `pigpio_error` renamed `pwm_error`; the MQTT discovery options were
  updated and the log now says `PWM connected: mode=...`.
- Tests: `test_sysfs_pwm.py` (configure, duty, missing chip, export,
  cleanup, close) and `test_auto.py` (sysfs preference, software fallback,
  strict sysfs, hardware/software passthrough). **58 passed**, ruff clean.
- The deployed add-on is set to `pwm_mode: auto`, `pwm_frequency: 25000`;
  until `dtoverlay=pwm` is added it must log the fallback and run software
  20 kHz. The sysfs runtime test is the remaining hardware step.
- Runtime check with 0.1.1 (no overlay): the log shows
  `sysfs PWM unavailable (sysfs PWM chip not found at /sys/class/pwm/pwmchip0);
  falling back to software PWM`, then
  `PWM connected: mode=software frequency=20000 Hz duty=60.0%`; the fan runs
  and the sensors report `running`. The fallback is therefore verified on the
  real add-on, not only in unit tests.


## Verified on the Raspberry Pi (2026-11-30)

- Add-on `local_rpi_fan_pid` 0.1.0 installed and started; `boot: auto`.
- Options after the PWM investigation: `pwm_pin: 18`, `pwm_mode: software`,
  `pwm_frequency: 20000`, `pigpiod_options: "-s 2"`, setpoint 48,
  Kp/Ki/Kd 1.3/0.1/0.6, output 20–100, startup 60. (Later moved to
  `pwm_mode: auto` and `pwm_frequency: 25000` for the safe sysfs fallback.)
- MQTT connected to `core-mosquitto:1883`.
- MQTT discovery created
  `sensor.rpi_fan_pid_fan_speed`,
  `sensor.rpi_fan_pid_cpu_temperature`,
  `sensor.rpi_fan_pid_status`.
- **Software 20 kHz, 50 %**: with `-s 1`, startup 60 %, fan starts and keeps
  running at a good mid speed (user confirmed).
- **Software 100 Hz, 100 %**: fan spins continuously (user confirmed).
- **Software 100 Hz, normal PID**: startup 60 %; fan starts and keeps
  running; after cooling it settles at 20 %, CPU ~41.4 °C. User confirmed
  that it is still spinning at 20 %.
- **Software 100 Hz, fixed 50 %, startup 50 %**: fan does not start. This is
  a start-threshold issue; the normal `startup_output: 60` provides the
  needed boost.
- **Hardware 25 kHz, 100 %**: fan attempts to start, turns a few times,
  then stops (user confirmed).
- **Hardware 25 kHz, 0 %**: fan stays stopped (user confirmed).
- The fan speed sensor is the **commanded PWM duty**, not measured RPM.
  There is no tach connection, so a 100 % reading does not prove rotation.
- **HA Core restart**: the add-on stayed `started`; its log has no new
  "Starting RPi Fan PID" line after the restart, so it was not restarted.
  MQTT entities returned; Fan Duty 20 %, CPU 47.2 °C, status `running`.
- Old integration disabled and old `pigpio` app stopped before the new
  add-on was started; after the HA restart the old app remained stopped
  (`boot: manual`). The user chose to keep this rollback state for now.

## Hardware PWM retest (2026-12-01)

The add-on was switched to `pwm_mode: hardware` on GPIO 18 with a fixed
duty (PID disabled by clamping output), then restored to software 20 kHz.

| Test | Result (user confirmed) |
|---|---|
| 25 kHz, 100 % | starts, then stops |
| 25 kHz, 50 % | starts, then stops |
| 25 kHz, 0 % | stays stopped (so the signal is not inverted) |
| **1 kHz, 100 %** | **runs at full speed, stable** |
| 20 kHz, 100 % | starts, then stops |
| 20 kHz, 50 % | starts, then stops |

Conclusion: the GPIO, the wiring and the fan are fine, and pigpio's
hardware PWM path works at low frequency. The failure is specific to
pigpio's high-frequency hardware PWM on this installation, not to the
3.3 V logic level and not to an audio conflict: on Pi 4 the analogue
audio uses PWM1 on GPIO 40/41, while GPIO 18 is PWM0. A 3.3 V → 5 V level
shifter is not required by Noctua and would not address this.

The kernel `pwm` overlay (`dtoverlay=pwm,pin=18,func=2`, then
`/sys/class/pwm`) is the next candidate because it configures the PWM
clock through the kernel instead of pigpio. It requires editing
`config.txt` and has not been tested yet.

After the retest the add-on was restored to `pwm_mode: software`,
`pwm_frequency: 20000`, `pigpiod_options: "-s 2"`; the fan runs normally
(user confirmed).

Root causes found during installation:

1. Starting `pigpiod` with `-l` made the controller unable to connect to
   `127.0.0.1:8888` in this container. Removing `-l` fixed it; the add-on
   does not publish port 8888, so no LAN listener is created.
2. Hardware PWM at 25 kHz on GPIO 18 did not drive this fan. The
   2026-12-01 retest (above) shows that 1 kHz hardware PWM works and
   20–25 kHz does not, so the GPIO, wiring and fan are fine; the failure
   is in pigpio's high-frequency hardware PWM on this installation. Noctua
   says 3.3 V is a valid logical high, so a level shifter is **not**
   required. The Pi 4 analogue audio uses PWM1 on GPIO 40/41, not PWM0 on
   GPIO 18, so the audio-conflict theory is not supported. Software
   20 kHz with `-s 2` is the verified fallback; the kernel `pwm` overlay
   is the next candidate but requires `config.txt`.

## Resource check (2026-11-30)

- Host CPU 5-minute means before the add-on work: ~8.5 %. During Docker
  build/restarts: peaks 24.5 % mean / 60 % max and 13.2 % mean / 45 % max.
  During the HA restart: 11.4 % mean / 40 % max. After settling:
  6.9–7.7 % means; a later 5-minute window showed 9.8 %.
- Add-on `local_rpi_fan_pid` stats with `-s 1`: CPU **5.65 % of one core**
  (about 1.4 % of the four-core host), memory 16.4 MB.
- Add-on stats with `-s 2`: CPU **3.29 % of one core** (about 0.8 % of the
  four-core host), memory 18.7 MB. Fan still smooth at 20 % (user
  confirmed).
- Host memory: ~70–72 % before, ~57–61 % after; the add-on's 16–19 MB is
  not the cause. Memory did not increase because of this add-on.
- `pigpiod -s 1` (1 µs) has 50 PWM steps at 20 kHz; `-s 2` (2 µs) has 25
  steps but lower CPU. The 25-step resolution is sufficient for the fan.

## Reliability fixes (2026-12-01)

- Missing CPU temperature: the MQTT sensor now receives Home Assistant's
  `None` sentinel instead of the literal `unknown`. HA 2026.11 rejects
  `unknown` on a numeric temperature sensor and logs a value error.
- MQTT reconnect delay capped at 10 s (was 60 s), so the three entities
  return quickly when the broker starts after the add-on.
- Startup waits up to 10 s for `pigpiod` to accept connections; a failed
  connect is retried every 2 s (was 5 s). This removes the first-connect
  race with the s6-started daemon and its pigpio banner.
- Version bumped to 0.1.2 (local add-on: rebuild after copying the files).
- Verification: `.venv/bin/pytest -q rpi_fan_pid/tests` → **63 passed**;
  `ruff check` → **All checks passed**; `compileall` → exit 0.

## Not yet verified on hardware

- Separate noise judgment at 20 % and 60 % (rotation was confirmed at 100 %
  and with the normal PID; the user has not rated the noise at each step).
- `sensor.rpi_fan_pid_fan_speed` matching a measured RPM (no tach connected).
- Fail-safe 100 % with an actual lost temperature (covered by unit tests only).
- Mosquitto restart while the fan control continues.
- Final removal of the old HACS integration and old `pigpio` app.

## On-device acceptance checklist

1. Add-on starts; logs show `pigpiod` and `controller`.
2. HA has `sensor.rpi_fan_pid_fan_speed`, `sensor.rpi_fan_pid_cpu_temperature`, `sensor.rpi_fan_pid_status`.
3. `status = running`; PID settles around 20 % when the CPU is below the setpoint.
4. 100 % software mode → fan reaches full speed (user confirmed).
5. Normal PID with startup 60 → fan starts and keeps running; it also keeps spinning at 20 % (user confirmed).
6. Reload add-on → PWM is not stopped by the controller close.
7. Restart HA Core → add-on remains started, fan keeps being controlled
   (verified: no new add-on start, entities returned, status `running`).
8. Restart Mosquitto → control continues, entities unavailable then online.
9. Stop old pigpio app/integration; verify no two `pigpiod` writers.
10. Remove old HACS integration and old control entities.

## Hardware note

The target fan is a Noctua NF-A4x10 5V PWM on GPIO 18. The tach wire is
unused; if it is connected later, level-shift it because it is a 5 V open
collector output.
