"""Config validation tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from controller.config import Config, ConfigError, MqttSettings


def test_defaults() -> None:
    config = Config.from_mapping({})
    assert config.setpoint == 48
    assert config.kp == 1.3
    assert config.ki == 0.1
    assert config.kd == 0.6
    assert config.sample_time == 10
    assert config.output_min == 20
    assert config.output_max == 100
    assert config.startup_output == 60
    assert config.fail_safe_output == 100
    assert config.sensor_timeout == 30
    assert config.pwm_pin == 18
    assert config.pwm_mode == "auto"
    assert config.pwm_frequency == 25000
    assert config.pigpiod_options == "-s 2"


def test_defaults_match_config_yaml() -> None:
    """Keep the Python defaults and the shipped add-on options in lockstep."""
    config_yaml = Path(__file__).resolve().parents[1] / "config.yaml"
    options = yaml.safe_load(config_yaml.read_text(encoding="utf-8"))["options"]
    defaults = Config()
    for key, value in options.items():
        assert getattr(defaults, key) == value, f"{key} differs from config.yaml"


def test_options_file(tmp_path) -> None:
    path = tmp_path / "options.json"
    path.write_text(json.dumps({"setpoint": 55, "kp": 2, "output_max": 80}))
    config = Config.from_options_file(str(path))
    assert config.setpoint == 55
    assert config.kp == 2
    assert config.output_max == 80


def test_missing_options_file_uses_defaults(tmp_path) -> None:
    config = Config.from_options_file(str(tmp_path / "missing.json"))
    assert config.setpoint == 48


def test_output_range_must_be_ordered() -> None:
    with pytest.raises(ConfigError, match="output_min"):
        Config.from_mapping({"output_min": 90, "output_max": 20})


def test_startup_must_be_within_output_range() -> None:
    with pytest.raises(ConfigError, match="startup_output"):
        Config.from_mapping({"output_min": 40, "output_max": 100, "startup_output": 20})


def test_invalid_mode_rejected() -> None:
    with pytest.raises(ConfigError, match="pwm_mode"):
        Config.from_mapping({"pwm_mode": "magic"})


def test_negative_gain_rejected() -> None:
    with pytest.raises(ConfigError, match="kp, ki and kd"):
        Config.from_mapping({"kp": -1})


def test_mqtt_settings_defaults() -> None:
    settings = MqttSettings.from_env({})
    assert settings.host == "localhost"
    assert settings.port == 1883
    assert settings.username is None
    assert settings.password is None
    assert settings.availability_topic == "rpi_fan_pid/availability"
    assert settings.state_topic("fan_speed") == "rpi_fan_pid/fan_speed"


def test_mqtt_settings_from_env() -> None:
    settings = MqttSettings.from_env(
        {
            "MQTT_HOST": "broker",
            "MQTT_PORT": "1884",
            "MQTT_USERNAME": "user",
            "MQTT_PASSWORD": "pass",
        }
    )
    assert settings.host == "broker"
    assert settings.port == 1884
    assert settings.username == "user"
    assert settings.password == "pass"
