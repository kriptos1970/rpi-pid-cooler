"""Entry point for the RPi Fan PID add-on."""

from __future__ import annotations

import logging
import os
import signal
import socket
import sys
import time

from .auto import AutoPwmActuator
from .config import Config, ConfigError, MqttSettings
from .controller import FanController
from .mqtt import MqttPublisher
from .pid import CoolingPid
from .temperature import read_cpu_temperature

_LOGGER = logging.getLogger(__name__)

PIGPIOD_HOST = "127.0.0.1"
PIGPIOD_PORT = 8888
PIGPIOD_WAIT_SECONDS = 10.0


def wait_for_pigpiod(
    host: str = PIGPIOD_HOST,
    port: int = PIGPIOD_PORT,
    timeout: float = PIGPIOD_WAIT_SECONDS,
) -> None:
    """Wait briefly for pigpiod's TCP port before the first connect.

    s6 starts ``pigpiod`` and ``controller`` in parallel, so the first
    ``pigpio.pi()`` can run before the daemon is listening.  Probing the port
    avoids the large pigpio connection banner on that normal startup race.
    """
    deadline = time.monotonic() + timeout
    while True:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                _LOGGER.info("pigpiod is ready at %s:%s", host, port)
                return
        except OSError:
            if time.monotonic() >= deadline:
                _LOGGER.warning(
                    "pigpiod is not reachable at %s:%s after %.0f s; "
                    "the controller keeps retrying",
                    host,
                    port,
                    timeout,
                )
                return
            time.sleep(0.1)


def configure_logging(level: str) -> None:
    """Configure process-wide logging."""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def build_controller(config: Config, mqtt: MqttSettings) -> FanController:
    """Wire the production dependencies together."""
    actuator = AutoPwmActuator(
        mode=config.pwm_mode,
        frequency=config.pwm_frequency,
        pin=config.pwm_pin,
        pigpio_host=PIGPIOD_HOST,
        pigpio_port=PIGPIOD_PORT,
        wait_for_daemon=wait_for_pigpiod,
    )
    pid = CoolingPid(
        setpoint=config.setpoint,
        kp=config.kp,
        ki=config.ki,
        kd=config.kd,
        output_min=config.output_min,
        output_max=config.output_max,
        startup_output=config.startup_output,
    )
    publisher = MqttPublisher(mqtt, config)
    supervisor_token = os.environ.get("SUPERVISOR_TOKEN")

    def read_temperature() -> float | None:
        return read_cpu_temperature(
            config.temperature_path,
            fallback_entity="sensor.processor_temperature",
            supervisor_token=supervisor_token,
        )

    return FanController(
        config=config,
        actuator=actuator,
        pid=pid,
        read_temperature=read_temperature,
        publisher=publisher,
    )


def main() -> int:
    """Run the add-on controller."""
    options_path = os.environ.get("OPTIONS_PATH", "/data/options.json")
    try:
        config = Config.from_options_file(options_path)
    except (ConfigError, OSError, ValueError) as err:
        print(f"Invalid configuration: {err}", file=sys.stderr)
        return 2

    configure_logging(config.log_level)
    _LOGGER.info(
        "Starting RPi Fan PID: setpoint=%.1f pin=%s mode=%s frequency=%s Hz",
        config.setpoint,
        config.pwm_pin,
        config.pwm_mode,
        config.pwm_frequency,
    )

    try:
        mqtt = MqttSettings.from_env()
    except (ConfigError, ValueError) as err:
        _LOGGER.error("Invalid MQTT configuration: %s", err)
        return 2

    controller = build_controller(config, mqtt)

    def _stop(_signum: int, _frame: object) -> None:
        _LOGGER.info("Stopping controller")
        controller.stop()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    try:
        controller.run_forever()
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Fatal controller error")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
