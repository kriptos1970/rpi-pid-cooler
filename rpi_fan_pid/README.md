# RPi Fan PID

Home Assistant Supervisor add-on that controls a 4-wire PWM fan on a Raspberry
Pi with a PID and publishes three read-only sensors through MQTT discovery.

- Keeps regulating the fan while Home Assistant Core restarts or updates.
- `pwm_mode: auto` tries the kernel PWM at 25 kHz and falls back to pigpio
  software PWM at 20 kHz.
- Fail-safe raises the fan to 100 % when the CPU temperature is unavailable.
- No HACS integration and no `pigpio` port exposed on the LAN.

> **Vibe coding project.** Built with an AI-assisted, conversational workflow.
> See the main README for
> [provenance and credits](../README.md#provenance-and-credits).

## Install

1. Home Assistant → **Settings → Add-ons → Add-on Store**.
2. **⋮ → Repositories** → add
   `https://github.com/kriptos1970/rpi-pid-cooler`.
3. Install **RPi Fan PID**, review the options and start it.
4. Check that Home Assistant created the three `sensor.rpi_fan_pid_*` entities.

## Requirements

- Raspberry Pi with a 40-pin header (`aarch64` or `armv7`).
- A 4-wire 5 V PWM fan; tested with the Noctua NF-A4x10 5V PWM.
- PWM wire on GPIO 18 (physical pin 12), fan powered from 5 V, common ground.
- Home Assistant OS or Supervised with an MQTT broker and the MQTT integration.

## Sensors

| Entity | Unit | Meaning |
|---|---|---|
| `sensor.rpi_fan_pid_fan_speed` | % | Actual PWM duty read back from the active backend |
| `sensor.rpi_fan_pid_cpu_temperature` | °C | CPU temperature used by the PID |
| `sensor.rpi_fan_pid_status` | enum | `starting`, `running`, `idle`, `sensor_lost`, `pwm_error` |

The fan speed sensor is the PWM duty, not a measured RPM: the tach wire is not
used.

## Documentation

- [English README](../README.md)
- [README italiano](../README.it.md)

The complete option table, PWM backends, fail-safe behaviour and test
instructions are in the main README.

## License

[MIT](../LICENSE) © 2026 Maurizio Antonio Sicoli.
