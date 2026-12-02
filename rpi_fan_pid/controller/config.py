"""Configuration handling for the RPi Fan PID add-on."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

DEFAULT_OPTIONS_PATH = "/data/options.json"
DEFAULT_TEMPERATURE_PATH = "/sys/class/thermal/thermal_zone0/temp"
PWM_MODES = ("hardware", "software", "sysfs", "auto")
LOG_LEVELS = ("debug", "info", "warning", "error")


class ConfigError(ValueError):
    """Raised when the add-on options are invalid."""


def _get_float(data: Mapping[str, Any], key: str, default: float) -> float:
    value = data.get(key, default)
    try:
        return float(value)
    except (TypeError, ValueError) as err:
        raise ConfigError(f"{key} must be a number, got {value!r}") from err


def _get_int(data: Mapping[str, Any], key: str, default: int) -> int:
    value = data.get(key, default)
    try:
        return int(value)
    except (TypeError, ValueError) as err:
        raise ConfigError(f"{key} must be an integer, got {value!r}") from err


def _get_str(data: Mapping[str, Any], key: str, default: str) -> str:
    value = data.get(key, default)
    if not isinstance(value, str):
        raise ConfigError(f"{key} must be a string, got {value!r}")
    return value


@dataclass(frozen=True)
class Config:
    """Validated add-on options."""

    setpoint: float = 48.0
    kp: float = 1.3
    ki: float = 0.1
    kd: float = 0.6
    sample_time: int = 10
    output_min: int = 20
    output_max: int = 100
    startup_output: int = 60
    fail_safe_output: int = 100
    sensor_timeout: int = 30
    pwm_pin: int = 18
    pwm_mode: str = "auto"
    pwm_frequency: int = 25000
    log_level: str = "info"
    pigpiod_options: str = "-s 2"
    temperature_path: str = DEFAULT_TEMPERATURE_PATH

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "Config":
        """Build a validated config from the add-on option mapping."""
        defaults = cls()
        config = cls(
            setpoint=_get_float(data, "setpoint", defaults.setpoint),
            kp=_get_float(data, "kp", defaults.kp),
            ki=_get_float(data, "ki", defaults.ki),
            kd=_get_float(data, "kd", defaults.kd),
            sample_time=_get_int(data, "sample_time", defaults.sample_time),
            output_min=_get_int(data, "output_min", defaults.output_min),
            output_max=_get_int(data, "output_max", defaults.output_max),
            startup_output=_get_int(data, "startup_output", defaults.startup_output),
            fail_safe_output=_get_int(
                data, "fail_safe_output", defaults.fail_safe_output
            ),
            sensor_timeout=_get_int(data, "sensor_timeout", defaults.sensor_timeout),
            pwm_pin=_get_int(data, "pwm_pin", defaults.pwm_pin),
            pwm_mode=_get_str(data, "pwm_mode", defaults.pwm_mode),
            pwm_frequency=_get_int(data, "pwm_frequency", defaults.pwm_frequency),
            log_level=_get_str(data, "log_level", defaults.log_level),
            pigpiod_options=_get_str(
                data, "pigpiod_options", defaults.pigpiod_options
            ),
        )
        config.validate()
        return config

    @classmethod
    def from_options_file(cls, path: str = DEFAULT_OPTIONS_PATH) -> "Config":
        """Read the Supervisor options file and validate it."""
        options_path = Path(path)
        if not options_path.exists():
            return cls()
        with options_path.open(encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            raise ConfigError(f"{path} must contain a JSON object")
        return cls.from_mapping(data)

    def validate(self) -> None:
        """Reject values that would make the controller unsafe or ambiguous."""
        if not 0 <= self.setpoint <= 120:
            raise ConfigError("setpoint must be between 0 and 120")
        if self.kp < 0 or self.ki < 0 or self.kd < 0:
            raise ConfigError("kp, ki and kd must be >= 0")
        if not 1 <= self.sample_time <= 300:
            raise ConfigError("sample_time must be between 1 and 300 seconds")
        if not 0 <= self.output_min <= 100 or not 0 <= self.output_max <= 100:
            raise ConfigError("output_min and output_max must be between 0 and 100")
        if self.output_min > self.output_max:
            raise ConfigError("output_min must be <= output_max")
        if not self.output_min <= self.startup_output <= self.output_max:
            raise ConfigError("startup_output must be within output_min..output_max")
        if not 0 <= self.fail_safe_output <= 100:
            raise ConfigError("fail_safe_output must be between 0 and 100")
        if not 1 <= self.sensor_timeout <= 600:
            raise ConfigError("sensor_timeout must be between 1 and 600 seconds")
        if not 0 <= self.pwm_pin <= 31:
            raise ConfigError("pwm_pin must be between 0 and 31")
        if self.pwm_mode not in PWM_MODES:
            raise ConfigError(f"pwm_mode must be one of {PWM_MODES}")
        if not 10 <= self.pwm_frequency <= 40000:
            raise ConfigError("pwm_frequency must be between 10 and 40000 Hz")
        if self.log_level not in LOG_LEVELS:
            raise ConfigError(f"log_level must be one of {LOG_LEVELS}")


@dataclass(frozen=True)
class MqttSettings:
    """MQTT broker settings supplied by the Supervisor."""

    host: str = "localhost"
    port: int = 1883
    username: str | None = None
    password: str | None = None
    discovery_prefix: str = "homeassistant"
    base_topic: str = "rpi_fan_pid"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "MqttSettings":
        """Read the MQTT service credentials exported by the s6 run script."""
        source = os.environ if env is None else env
        host = source.get("MQTT_HOST") or "localhost"
        port_raw = source.get("MQTT_PORT") or "1883"
        try:
            port = int(port_raw)
        except ValueError as err:
            raise ConfigError(f"MQTT_PORT must be an integer, got {port_raw!r}") from err
        if not 1 <= port <= 65535:
            raise ConfigError("MQTT_PORT must be between 1 and 65535")
        username = source.get("MQTT_USERNAME") or None
        password = source.get("MQTT_PASSWORD") or None
        return cls(
            host=host,
            port=port,
            username=username,
            password=password,
            discovery_prefix=source.get("MQTT_DISCOVERY_PREFIX") or "homeassistant",
            base_topic=source.get("MQTT_BASE_TOPIC") or "rpi_fan_pid",
        )

    @property
    def availability_topic(self) -> str:
        """Return the availability topic."""
        return f"{self.base_topic}/availability"

    def state_topic(self, suffix: str) -> str:
        """Return a state topic under the base topic."""
        return f"{self.base_topic}/{suffix}"
