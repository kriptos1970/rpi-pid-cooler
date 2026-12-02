"""MQTT discovery payload tests."""

from __future__ import annotations

from controller.config import Config, MqttSettings
from controller.mqtt import STATUS_OPTIONS, MqttPublisher, discovery_messages


class FakeClient:
    def __init__(self) -> None:
        self.published: list[tuple[str, str, int, bool]] = []
        self.on_connect = None
        self.on_disconnect = None
        self.username = None
        self.password = None
        self.will = None
        self.loop_started = False
        self.reconnect_delays: list[tuple[int, int]] = []

    def username_pw_set(self, username, password) -> None:  # noqa: ANN001
        self.username = username
        self.password = password

    def will_set(self, topic, payload, qos, retain) -> None:  # noqa: ANN001
        self.will = (topic, payload, qos, retain)

    def reconnect_delay_set(self, min_delay, max_delay) -> None:  # noqa: ANN001
        self.reconnect_delays.append((min_delay, max_delay))

    def connect_async(self, host, port, keepalive) -> None:  # noqa: ANN001, ARG002
        return None

    def loop_start(self) -> None:
        self.loop_started = True

    def loop_stop(self) -> None:
        self.loop_started = False

    def disconnect(self) -> None:
        return None

    def publish(self, topic, payload, qos=0, retain=False) -> None:  # noqa: ANN001
        self.published.append((topic, payload, qos, retain))


def _messages():
    settings = MqttSettings(host="broker")
    config = Config()
    return discovery_messages(settings, config)


def test_discovery_topics() -> None:
    topics = [topic for topic, _ in _messages()]
    assert topics == [
        "homeassistant/sensor/rpi_fan_pid/fan_speed/config",
        "homeassistant/sensor/rpi_fan_pid/cpu_temperature/config",
        "homeassistant/sensor/rpi_fan_pid/status/config",
    ]


def test_fan_speed_payload() -> None:
    payload = dict(_messages())["homeassistant/sensor/rpi_fan_pid/fan_speed/config"]
    assert payload["name"] == "Fan Speed"
    assert payload["state_topic"] == "rpi_fan_pid/fan_speed"
    assert payload["unit_of_measurement"] == "%"
    assert payload["state_class"] == "measurement"
    assert payload["device"]["identifiers"] == ["rpi_fan_pid"]


def test_cpu_temperature_payload() -> None:
    payload = dict(_messages())[
        "homeassistant/sensor/rpi_fan_pid/cpu_temperature/config"
    ]
    assert payload["device_class"] == "temperature"
    assert payload["unit_of_measurement"] == "°C"
    assert payload["state_topic"] == "rpi_fan_pid/cpu_temperature"


def test_status_payload() -> None:
    payload = dict(_messages())["homeassistant/sensor/rpi_fan_pid/status/config"]
    assert payload["device_class"] == "enum"
    assert payload["options"] == STATUS_OPTIONS
    assert payload["state_topic"] == "rpi_fan_pid/status"
    assert payload["entity_category"] == "diagnostic"


def test_availability_is_shared() -> None:
    for _, payload in _messages():
        assert payload["availability_topic"] == "rpi_fan_pid/availability"
        assert payload["payload_available"] == "online"
        assert payload["payload_not_available"] == "offline"


def test_state_publishing_topics_and_payloads() -> None:
    client = FakeClient()
    publisher = MqttPublisher(
        MqttSettings(host="broker"), Config(), client=client
    )
    publisher._connected = True  # noqa: SLF001
    publisher.publish_state(62.0, 50.0, "running")
    assert client.published == [
        ("rpi_fan_pid/fan_speed", "62.0", 0, True),
        ("rpi_fan_pid/cpu_temperature", "50.0", 0, True),
        ("rpi_fan_pid/status", "running", 0, True),
    ]


def test_missing_temperature_uses_the_numeric_none_payload() -> None:
    client = FakeClient()
    publisher = MqttPublisher(
        MqttSettings(host="broker"), Config(), client=client
    )
    publisher._connected = True  # noqa: SLF001
    publisher.publish_state(100.0, None, "sensor_lost")
    assert client.published[1] == (
        "rpi_fan_pid/cpu_temperature",
        "None",
        0,
        True,
    )


def test_start_caps_the_reconnect_delay() -> None:
    client = FakeClient()
    publisher = MqttPublisher(
        MqttSettings(host="broker"), Config(), client=client
    )
    publisher.start()
    assert client.reconnect_delays == [(1, 10)]


def test_on_connect_publishes_discovery_and_availability() -> None:
    client = FakeClient()
    publisher = MqttPublisher(
        MqttSettings(host="broker"), Config(), client=client
    )
    publisher._on_connect(client, None, None, 0, None)  # noqa: SLF001
    topics = [item[0] for item in client.published]
    assert topics[:3] == [
        "homeassistant/sensor/rpi_fan_pid/fan_speed/config",
        "homeassistant/sensor/rpi_fan_pid/cpu_temperature/config",
        "homeassistant/sensor/rpi_fan_pid/status/config",
    ]
    assert client.published[-1] == (
        "rpi_fan_pid/availability",
        "online",
        1,
        True,
    )
