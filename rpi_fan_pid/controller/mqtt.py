"""MQTT discovery and state publishing for the RPi Fan PID add-on."""

from __future__ import annotations

import json
import logging
from typing import Any

import paho.mqtt.client as mqtt

from . import VERSION
from .config import Config, MqttSettings

_LOGGER = logging.getLogger(__name__)

DEVICE_ID = "rpi_fan_pid"
DEVICE_NAME = "RPi Fan PID"
MODEL_NAME = "Noctua NF-A4x10 5V PWM"
STATUS_OPTIONS = ["starting", "running", "idle", "sensor_lost", "pwm_error"]
SUPPORT_URL = "https://github.com/kriptos1970/rpi-pid-cooler"
# Home Assistant uses the literal "None" for a numeric sensor with no value.
# "unknown" is rejected for sensors with a unit/state class and logs an error.
PAYLOAD_NONE = "None"


def _device(config: Config) -> dict[str, Any]:
    return {
        "identifiers": [DEVICE_ID],
        "name": DEVICE_NAME,
        "manufacturer": "Raspberry Pi",
        "model": MODEL_NAME,
        "sw_version": VERSION,
    }


def discovery_messages(
    settings: MqttSettings, config: Config
) -> list[tuple[str, dict[str, Any]]]:
    """Return the MQTT discovery topics and payloads for the three sensors."""
    device = _device(config)
    origin = {
        "name": DEVICE_NAME,
        "sw_version": VERSION,
        "support_url": SUPPORT_URL,
    }
    common: dict[str, Any] = {
        "availability_topic": settings.availability_topic,
        "payload_available": "online",
        "payload_not_available": "offline",
        "availability_mode": "latest",
        "device": device,
        "origin": origin,
        "qos": 0,
    }

    fan_speed = {
        **common,
        "name": "Fan Speed",
        "object_id": f"{DEVICE_ID}_fan_speed",
        "unique_id": f"{DEVICE_ID}_fan_speed",
        "state_topic": settings.state_topic("fan_speed"),
        "unit_of_measurement": "%",
        "state_class": "measurement",
        "icon": "mdi:fan",
    }
    cpu_temperature = {
        **common,
        "name": "CPU Temperature",
        "object_id": f"{DEVICE_ID}_cpu_temperature",
        "unique_id": f"{DEVICE_ID}_cpu_temperature",
        "state_topic": settings.state_topic("cpu_temperature"),
        "device_class": "temperature",
        "unit_of_measurement": "°C",
        "state_class": "measurement",
        "icon": "mdi:thermometer",
    }
    status = {
        **common,
        "name": "Status",
        "object_id": f"{DEVICE_ID}_status",
        "unique_id": f"{DEVICE_ID}_status",
        "state_topic": settings.state_topic("status"),
        "device_class": "enum",
        "options": STATUS_OPTIONS,
        "icon": "mdi:fan-alert",
        "entity_category": "diagnostic",
    }

    return [
        (f"{settings.discovery_prefix}/sensor/{DEVICE_ID}/fan_speed/config", fan_speed),
        (
            f"{settings.discovery_prefix}/sensor/{DEVICE_ID}/cpu_temperature/config",
            cpu_temperature,
        ),
        (f"{settings.discovery_prefix}/sensor/{DEVICE_ID}/status/config", status),
    ]


class MqttPublisher:
    """Publish discovery and read-only sensor state to Home Assistant."""

    def __init__(
        self,
        settings: MqttSettings,
        config: Config,
        client: Any | None = None,
    ) -> None:
        self.settings = settings
        self.config = config
        self._client = client or mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=DEVICE_ID,
        )
        if settings.username:
            self._client.username_pw_set(settings.username, settings.password)
        self._client.will_set(
            settings.availability_topic,
            payload="offline",
            qos=1,
            retain=True,
        )
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._connected = False
        self._latest: tuple[float, float | None, str] | None = None

    def start(self) -> None:
        """Start the background MQTT loop; failures do not stop the PID."""
        try:
            # Keep the cap short so the three entities return soon after a
            # host reboot, when the broker can start after this add-on.
            self._client.reconnect_delay_set(min_delay=1, max_delay=10)
            self._client.connect_async(
                self.settings.host, self.settings.port, keepalive=60
            )
            self._client.loop_start()
        except Exception:  # noqa: BLE001
            _LOGGER.exception("MQTT startup failed; control continues without it")

    def _on_connect(
        self,
        client: Any,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any,
    ) -> None:
        if reason_code == 0:
            self._connected = True
            _LOGGER.info("Connected to MQTT broker at %s:%s", self.settings.host, self.settings.port)
            try:
                self._publish_discovery()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Could not publish MQTT discovery")
            self._publish_availability("online")
            if self._latest is not None:
                self._publish_state(*self._latest)
        else:
            _LOGGER.warning("MQTT connection refused: %s", reason_code)

    def _on_disconnect(
        self,
        client: Any,
        userdata: Any,
        disconnect_flags: Any,
        reason_code: Any,
        properties: Any,
    ) -> None:
        self._connected = False
        _LOGGER.warning("MQTT disconnected: %s", reason_code)

    def _publish_discovery(self) -> None:
        for topic, payload in discovery_messages(self.settings, self.config):
            self._client.publish(
                topic,
                json.dumps(payload),
                qos=1,
                retain=True,
            )

    def publish_state(
        self,
        fan_speed: float,
        cpu_temperature: float | None,
        status: str,
    ) -> None:
        """Publish the latest state; the value is kept for MQTT reconnects."""
        self._latest = (float(fan_speed), cpu_temperature, status)
        if self._connected:
            self._publish_state(*self._latest)

    def _publish_state(
        self,
        fan_speed: float,
        cpu_temperature: float | None,
        status: str,
    ) -> None:
        temperature_payload = (
            PAYLOAD_NONE if cpu_temperature is None else f"{cpu_temperature:.1f}"
        )
        try:
            self._client.publish(
                self.settings.state_topic("fan_speed"),
                f"{fan_speed:.1f}",
                qos=0,
                retain=True,
            )
            self._client.publish(
                self.settings.state_topic("cpu_temperature"),
                temperature_payload,
                qos=0,
                retain=True,
            )
            self._client.publish(
                self.settings.state_topic("status"),
                status,
                qos=0,
                retain=True,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Could not publish MQTT state")

    def _publish_availability(self, payload: str) -> None:
        try:
            self._client.publish(
                self.settings.availability_topic,
                payload,
                qos=1,
                retain=True,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Could not publish MQTT availability")

    def close(self) -> None:
        """Publish offline and stop the MQTT loop."""
        try:
            self._publish_availability("offline")
        finally:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Error while closing MQTT client", exc_info=True)
