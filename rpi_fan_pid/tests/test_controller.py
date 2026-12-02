"""Controller loop, fail-safe and status tests."""

from __future__ import annotations

from controller.actuator import ActuatorError
from controller.config import Config
from controller.controller import FanController
from controller.pid import CoolingPid


class FakeActuator:
    def __init__(
        self,
        *,
        connected: bool = False,
        read_value: float | None = None,
        connect_error: Exception | None = None,
        set_error: Exception | None = None,
    ) -> None:
        self._connected = connected
        self.read_value = read_value
        self.connect_error = connect_error
        self.set_error = set_error
        self.connect_calls = 0
        self.duties: list[float] = []
        self.closed = False
        self.mode = "hardware"
        self.frequency = 25000

    @property
    def connected(self) -> bool:
        return self._connected

    def connect(self) -> None:
        if self.connect_error is not None:
            raise self.connect_error
        self.connect_calls += 1
        self._connected = True

    def set_duty(self, duty: float) -> None:
        if self.set_error is not None:
            raise self.set_error
        self.duties.append(duty)

    def read_duty(self) -> float | None:
        return self.read_value

    def close(self) -> None:
        self.closed = True
        self._connected = False


class FakePublisher:
    def __init__(self) -> None:
        self.started = False
        self.states: list[tuple[float, float | None, str]] = []
        self.closed = False

    def start(self) -> None:
        self.started = True

    def publish_state(
        self, fan_speed: float, cpu_temperature: float | None, status: str
    ) -> None:
        self.states.append((fan_speed, cpu_temperature, status))

    def close(self) -> None:
        self.closed = True


class FakeReader:
    def __init__(self, value: float | None) -> None:
        self.value = value

    def __call__(self) -> float | None:
        return self.value


def make_config(**overrides) -> Config:
    data = {
        "setpoint": 48,
        "kp": 1,
        "ki": 0,
        "kd": 0,
        "sample_time": 10,
        "output_min": 0,
        "output_max": 100,
        "startup_output": 60,
        "fail_safe_output": 100,
        "sensor_timeout": 30,
        "pwm_pin": 18,
        "pwm_mode": "hardware",
        "pwm_frequency": 25000,
    }
    data.update(overrides)
    return Config.from_mapping(data)


def make_controller(
    *,
    config: Config | None = None,
    actuator: FakeActuator | None = None,
    reader: FakeReader | None = None,
    publisher: FakePublisher | None = None,
) -> tuple[FanController, FakeActuator, FakeReader, FakePublisher]:
    cfg = config or make_config()
    act = actuator or FakeActuator()
    temp_reader = reader or FakeReader(50)
    pub = publisher or FakePublisher()
    pid = CoolingPid(
        setpoint=cfg.setpoint,
        kp=cfg.kp,
        ki=cfg.ki,
        kd=cfg.kd,
        output_min=cfg.output_min,
        output_max=cfg.output_max,
        startup_output=cfg.startup_output,
    )
    controller = FanController(
        config=cfg,
        actuator=act,
        pid=pid,
        read_temperature=temp_reader,
        publisher=pub,
        sleep=lambda _seconds: None,
    )
    return controller, act, temp_reader, pub


def test_initialize_applies_startup_output() -> None:
    controller, actuator, _, publisher = make_controller()
    controller.initialize()
    assert publisher.started
    assert actuator.connect_calls == 1
    assert actuator.duties == [60]
    assert publisher.states == [(60.0, None, "starting")]


def test_tick_runs_pid_and_publishes_running() -> None:
    controller, actuator, _, publisher = make_controller()
    controller.initialize()
    state = controller.tick(100)
    assert state.status == "running"
    assert state.fan_speed == 62.0
    assert state.cpu_temperature == 50
    assert actuator.duties == [60, 62]
    assert publisher.states[-1] == (62.0, 50, "running")


def test_tick_does_not_rewrite_unchanged_duty() -> None:
    controller, actuator, _, _ = make_controller()
    controller.initialize()
    controller.tick(100)
    controller.tick(110)
    assert actuator.duties == [60, 62]


def test_actual_duty_is_published() -> None:
    actuator = FakeActuator(read_value=42)
    controller, _, _, publisher = make_controller(actuator=actuator)
    controller.initialize()
    state = controller.tick(100)
    assert state.fan_speed == 42.0
    assert publisher.states[-1][0] == 42.0


def test_sensor_loss_keeps_last_duty_then_fails_safe() -> None:
    controller, actuator, reader, publisher = make_controller()
    controller.initialize()
    controller.tick(100)
    reader.value = None

    state = controller.tick(101)
    assert state.status == "sensor_lost"
    assert state.fan_speed == 62.0
    assert state.cpu_temperature is None
    assert actuator.duties == [60, 62]

    state = controller.tick(131)
    assert state.status == "sensor_lost"
    assert state.fan_speed == 100.0
    assert actuator.duties == [60, 62, 100]
    assert publisher.states[-1] == (100.0, None, "sensor_lost")


def test_sensor_recovery_resets_pid_to_current_duty() -> None:
    controller, actuator, reader, _ = make_controller()
    controller.initialize()
    controller.tick(100)
    reader.value = None
    controller.tick(101)
    controller.tick(131)

    reader.value = 50
    state = controller.tick(132)
    assert state.status == "running"
    assert state.fan_speed == 100.0
    assert actuator.duties == [60, 62, 100]


def test_connect_error_is_reported_not_raised() -> None:
    actuator = FakeActuator(
        connected=False,
        connect_error=ActuatorError("pigpiod down"),
    )
    controller, _, _, publisher = make_controller(actuator=actuator)
    state = controller.tick(100)
    assert state.status == "pwm_error"
    assert state.fan_speed == 0.0
    assert publisher.states[-1] == (0.0, 50, "pwm_error")


def test_idle_when_duty_is_zero() -> None:
    config = make_config(startup_output=0, output_min=0)
    controller, _, _, _ = make_controller(
        config=config,
        reader=FakeReader(40),
    )
    controller.initialize()
    state = controller.tick(100)
    assert state.status == "idle"
    assert state.fan_speed == 0.0


def test_run_forever_closes_on_stop() -> None:
    controller, actuator, _, publisher = make_controller()
    controller._sleep = lambda _seconds: controller.stop()  # noqa: SLF001
    controller.run_forever()
    assert publisher.closed
    assert actuator.closed


def test_missing_temperature_never_raises() -> None:
    controller, _, _, publisher = make_controller(reader=FakeReader(None))
    controller.initialize()
    state = controller.tick(100)
    assert state.status == "sensor_lost"
    assert state.cpu_temperature is None
    assert publisher.states[-1][2] == "sensor_lost"
