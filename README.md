<div align="center">

<img src="rpi_fan_pid/logo.png" alt="RPi Fan PID" width="128">

# RPi Fan PID

**A Home Assistant Supervisor add-on that keeps a 4-wire PWM fan on a Raspberry Pi under PID control — even while Home Assistant Core restarts.**

[![Open your Home Assistant instance and add the RPi Fan PID repository](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fkriptos1970%2Frpi-pid-cooler)

[![CI](https://github.com/kriptos1970/rpi-pid-cooler/actions/workflows/ci.yml/badge.svg)](https://github.com/kriptos1970/rpi-pid-cooler/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Architectures](https://img.shields.io/badge/arch-aarch64%20%7C%20armv7-lightgrey)

[Italiano](README.it.md)

</div>

> **Vibe coding project.** This repository was built through an AI-assisted,
> conversational development workflow (vibe coding). The implementation, tests,
> documentation and repository setup were produced in dialogue with an AI
> assistant and reviewed, tested and validated by the maintainer. See
> [Provenance and credits](#provenance-and-credits).

## What it does

RPi Fan PID reads the Raspberry Pi CPU temperature, runs a cooling PID, and
drives a 4-wire fan on a GPIO pin with PWM. It publishes three read-only
sensors to Home Assistant through MQTT discovery.

The add-on runs its own `pigpiod` and control loop inside the container, so the
fan keeps being regulated when Home Assistant Core restarts, updates, or is
temporarily unavailable. Only the MQTT sensors become unavailable during that
time.

There is no HACS integration, no separate `pigpio` add-on, and no `pigpio` port
exposed on the LAN. The Python controller connects to `pigpiod` on
`127.0.0.1:8888` inside the add-on container.

## How it works

```
Home Assistant
├── MQTT discovery ───────────────► 3 read-only sensors
└── Supervisor ───────────────────► options + MQTT credentials

RPi Fan PID add-on
├── controller (Python) ──────────► CPU temperature + PID + fail-safe
├── PWM backend
│   ├── sysfs   /sys/class/pwm/pwmchip0   (25 kHz, when available)
│   └── pigpiod software PWM              (20 kHz fallback)
└── pigpiod ──────────────────────► GPIO PWM output
```

### Control loop

1. Read the CPU temperature from `/sys/class/thermal/thermal_zone0/temp`.
   If the file is unavailable, the controller asks the Supervisor API for
   `sensor.processor_temperature`.
2. Compute a cooling output with a PID. The error is
   `temperature - setpoint`, so the duty rises when the CPU is hotter than the
   target. The output is clamped to `output_min..output_max`.
3. Apply the duty through the active PWM backend and read the duty back.
4. Publish fan speed, CPU temperature and status to MQTT, then wait
   `sample_time` seconds.

On startup the controller connects the PWM backend, applies
`startup_output`, seeds the integral term with that duty (bumpless transfer)
and publishes status `starting`. The startup value is a deliberate boost:
some 4-wire fans, including the tested Noctua NF-A4x10 5V PWM, do not start at
a low duty.

### PWM backends

`pwm_mode: auto` (default) tries the kernel PWM exposed at
`/sys/class/pwm/pwmchip0`, channel 0, at `pwm_frequency` (25 kHz by default).
If the chip is missing, read-only or cannot be configured, it logs the reason
and falls back to pigpio software PWM, capped at 20 kHz.

| `pwm_mode` | Behaviour |
|---|---|
| `auto` | Try sysfs at 25 kHz, then fall back to pigpio software PWM at up to 20 kHz |
| `sysfs` | Use `/sys/class/pwm` only; raise if it is unavailable |
| `hardware` | Use pigpio hardware PWM; valid on GPIO 12, 13, 18 or 19 |
| `software` | Use pigpio software PWM; the requested frequency is capped at 20 kHz |

The software fallback needs `pigpiod_options: "-s 2"` (the default) to keep
20 kHz with lower CPU load. A standard HAOS installation without the kernel PWM
overlay normally ends up on the software fallback; that is expected.

### Fail-safe and recovery

- **Temperature lost:** the fan keeps its last duty while the status is
  `sensor_lost`. After `sensor_timeout` seconds without a valid temperature the
  controller applies `fail_safe_output` (100 % by default). When the
  temperature returns, the PID restarts from the current duty. While it is
  missing, the temperature entity reports `unknown`.
- **PWM failure:** the status becomes `pwm_error`, the PWM handle is closed and
  the controller retries every 2 seconds. A reconnect applies
  `fail_safe_output` and then resumes PID control.
- **MQTT failure:** MQTT runs in a background loop and does not stop the PID.
  Reconnects are capped at 10 seconds. Discovery, state and availability
  messages are retained.
- **Home Assistant Core restart:** the add-on is not restarted; the fan keeps
  being controlled and the MQTT entities return when the broker is reachable.
- **Add-on stop/restart:** stopping the add-on stops `pigpiod`, so the PWM
  output may stop. The controller closes only its own PWM handle on shutdown.

### MQTT topics

| Purpose | Topic |
|---|---|
| Availability | `rpi_fan_pid/availability` (`online` / `offline`) |
| Fan speed | `rpi_fan_pid/fan_speed` |
| CPU temperature | `rpi_fan_pid/cpu_temperature` |
| Status | `rpi_fan_pid/status` |
| Discovery prefix | `homeassistant` |

The MQTT broker credentials are supplied by the Supervisor through the
`mqtt:need` service and are never stored in the add-on options or in this
repository.

## Requirements

### Hardware

- Raspberry Pi with a 40-pin header (tested on a Raspberry Pi 4 running 64-bit
  HAOS).
- A **4-wire 5 V PWM fan**; the tested model is the **Noctua NF-A4x10 5V PWM**
  (40 × 40 × 10 mm, 5000 rpm).
- A stable 5 V supply for the fan, shared ground with the Raspberry Pi.
- The PWM wire connected to **GPIO 18** (BCM), physical pin 12.

| Fan wire | Raspberry Pi |
|---|---|
| Black (GND) | GND, physical pin 6 |
| Yellow (+5 V) | 5 V, physical pin 2 or 4 |
| Blue (PWM) | GPIO 18, physical pin 12 |
| Green (tach) | Not connected |

Notes:

- Do **not** power the fan from a GPIO.
- The Noctua PWM input accepts the Raspberry Pi 3.3 V logic level; no level
  shifter is required for the PWM wire.
- The tach output is an open-collector 5 V signal. If it is connected later,
  use a level shifter or a divider.
- `output_min: 20` keeps the fan above its stall speed. If your sample stalls
  at 20 %, raise it to 25–30.
- GPIO 18 is PWM channel 0. If another service uses PWM0, move the fan to
  another hardware-PWM pin (12/13/19) or use `pwm_mode: software`.

### Software

- Home Assistant OS or Home Assistant Supervised with the add-on store.
- An MQTT broker (for example the Mosquitto add-on) and the Home Assistant
  MQTT integration.
- The Supervisor must be able to build the add-on for `aarch64` or `armv7`.
  The first build compiles `pigpio` and can take a few minutes.

The add-on requests the permissions it needs to drive the pin and read the
temperature: `gpio`, `SYS_RAWIO`, `/dev/mem`, `/dev/vcio`, the `mqtt:need`
service and `homeassistant_api`.

## Install

1. In Home Assistant open **Settings → Add-ons → Add-on Store**.
2. Open the **⋮** menu → **Repositories** and add:
   `https://github.com/kriptos1970/rpi-pid-cooler`
   (or use the badge at the top).
3. Refresh the store, open **RPi Fan PID** and install it.
4. Open **Configuration**, review the options and start the add-on.
5. Confirm that Home Assistant created the three MQTT sensors.

For local development, copy the `rpi_fan_pid/` folder into the Home Assistant
`/addons` directory and install it from **Local add-ons**.

## Configuration

| Option | Default | Description |
|---|---:|---|
| `setpoint` | 48 | Target CPU temperature in °C |
| `kp` | 1.3 | Proportional gain |
| `ki` | 0.1 | Integral gain |
| `kd` | 0.6 | Derivative gain |
| `sample_time` | 10 | PID period in seconds |
| `output_min` | 20 | Minimum fan duty while running (%) |
| `output_max` | 100 | Maximum fan duty (%) |
| `startup_output` | 60 | Duty applied at start and used to seed the integral |
| `fail_safe_output` | 100 | Duty used when the CPU temperature is lost |
| `sensor_timeout` | 30 | Seconds without a valid temperature before fail-safe |
| `pwm_pin` | 18 | BCM GPIO number |
| `pwm_mode` | `auto` | `auto`, `sysfs`, `hardware` or `software` |
| `pwm_frequency` | 25000 | PWM frequency in Hz; software PWM is capped at 20000 |
| `log_level` | `info` | `debug`, `info`, `warning` or `error` |
| `pigpiod_options` | `-s 2` | Extra `pigpiod` arguments; `-s 2` gives 20 kHz software PWM with lower CPU |

Changing options restarts the add-on. The fan briefly uses `startup_output`
and then resumes PID control.

## Home Assistant entities

MQTT discovery creates one device, **RPi Fan PID**, with three read-only
sensors:

| Entity | Unit | Meaning |
|---|---|---|
| `sensor.rpi_fan_pid_fan_speed` | % | Actual PWM duty read back from the active backend |
| `sensor.rpi_fan_pid_cpu_temperature` | °C | CPU temperature used by the PID |
| `sensor.rpi_fan_pid_status` | enum | `starting`, `running`, `idle`, `sensor_lost`, `pwm_error` |

`sensor.rpi_fan_pid_fan_speed` is the commanded/read-back PWM duty, not a
measured RPM: the tach wire is not used. A 100 % reading does not prove that
the fan is rotating.

The setpoint and the PID gains are intentionally not Home Assistant entities;
they live in the add-on configuration, which keeps the Home Assistant surface
read-only.

## Tests and development

The unit tests use fake pigpio, MQTT and sysfs objects. They do not need a
Raspberry Pi, `pigpiod`, a fan or a broker.

```bash
python3 -m venv .venv
.venv/bin/pip install -r rpi_fan_pid/requirements.txt pytest pyyaml ruff
.venv/bin/pytest -q rpi_fan_pid/tests
.venv/bin/ruff check rpi_fan_pid
```

At the time of writing the suite contains **63 tests** and passes with
`ruff`. The tests cover:

- configuration validation and consistency with `config.yaml`;
- PID sign, output limits, startup seeding and bumpless reset;
- temperature reading and the Supervisor fallback;
- pigpio, sysfs and automatic PWM backend selection and cleanup;
- the control loop, sensor loss/fail-safe and reconnect behaviour;
- MQTT discovery and retained state payloads;
- startup waiting for `pigpiod` and the process entry point.

CI runs the same commands on every push and pull request
(`.github/workflows/ci.yml`).

Hardware behaviour cannot be verified in CI. The on-device checks are:

1. The add-on starts and the log shows `pigpiod` and the controller.
2. Home Assistant has the three `sensor.rpi_fan_pid_*` entities.
3. The fan starts and keeps running with `startup_output` and normal PID.
4. The fan reaches the expected speed at 20 %, 60 % and 100 %.
5. The active PWM backend and frequency are logged (software 20 kHz on a
   standard installation).
6. A Home Assistant Core restart does not restart the add-on and the entities
   return.
7. A broker restart does not stop fan control.
8. The fail-safe path is checked on a real temperature loss if possible.

The historical on-device and packaging checks are recorded in
[`docs/VERIFICATION.md`](docs/VERIFICATION.md).

## Provenance and credits

The add-on was built by taking requirements, tuning values and repository
conventions from these projects:

| Project | What was used |
|---|---|
| [kriptos1970/simple_cooler_heater_pid](https://github.com/kriptos1970/simple_cooler_heater_pid) | The previous HACS integration that this add-on replaces: the cooling-PID approach and the tuning already used on the device (setpoint 48, Kp 1.3, Ki 0.1, Kd 0.6, 10 s sample time, 20–100 % output, 60 % startup). The fan/GPIO layout comes from the previous HACS + `pigpio` add-on installation. |
| [bvweerd/simple_pid_controller](https://github.com/bvweerd/simple_pid_controller) | Upstream project of the previous integration; original PID concepts and the basis for the cooling-mode approach. |
| [kriptos1970/opencode-ha](https://github.com/kriptos1970/opencode-ha) and [kriptos1970/verdant-ha](https://github.com/kriptos1970/verdant-ha) | Repository conventions: bilingual README, MIT license, CI, Dependabot, issue and pull-request templates, docs layout. |
| [joan2937/pigpio](https://github.com/joan2937/pigpio) | pigpio daemon and PWM backends used by the add-on. |
| [simple-pid](https://pypi.org/project/simple-pid/) | PID implementation used by the controller. |
| [paho-mqtt](https://pypi.org/project/paho-mqtt/) | MQTT client used for discovery and state publishing. |
| [Home Assistant add-on documentation](https://developers.home-assistant.io/docs/add-ons/) | Add-on structure, `config.yaml`/`build.yaml`, s6 services, Supervisor MQTT service and API access. |

The logo was supplied by the maintainer. No screenshots, options or
credentials from the live Home Assistant installation were included.

**Vibe coding:** the project was developed through AI-assisted, conversational
iteration. The maintainer defined the requirements, provided the hardware
context and reviewed the result; the AI assistant produced the implementation,
tests, documentation and repository setup. Hardware behaviour still has to be
verified on the Raspberry Pi as described above.

## Safety

This add-on drives a physical fan and accesses `/dev/mem` through `pigpiod`.
Check the wiring and the 5 V supply before starting it. The fail-safe raises
the fan to 100 % when the temperature is unavailable: that is the safe
direction for a CPU cooler, but it can be noisy.

Only one process should drive the PWM pin. Do not run the old HACS
`simple_cooler_heater_pid` integration or another `pigpiod` instance at the
same time as this add-on.

## License

[MIT](LICENSE) © 2026 Maurizio Antonio Sicoli.

The logo is the project's own asset. The add-on uses
[`pigpio`](https://abyz.me.uk/rpi/pigpio/), `simple-pid` and `paho-mqtt`;
their licenses remain with their respective authors.
