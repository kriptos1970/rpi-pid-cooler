"""Backend selection and software fallback tests."""

from __future__ import annotations

import pytest

from controller.actuator import ActuatorError
from controller.auto import AutoPwmActuator


class FakePwm:
    def __init__(self, *, mode: str, frequency: int) -> None:
        self.mode = mode
        self.frequency = frequency
        self.connected = False
        self.connect_calls = 0
        self.duties: list[float] = []
        self.closed = False

    def connect(self) -> None:
        self.connect_calls += 1
        self.connected = True

    def set_duty(self, duty: float) -> None:
        self.duties.append(duty)

    def read_duty(self) -> float | None:
        return 42.0

    def close(self) -> None:
        self.closed = True
        self.connected = False


def sysfs_ok(**kwargs) -> FakePwm:  # noqa: ANN003
    return FakePwm(mode="sysfs", frequency=kwargs["frequency"])


def sysfs_fail(**kwargs) -> FakePwm:  # noqa: ANN003, ARG001
    raise ActuatorError("no PWM chip")


def pigpio_factory(**kwargs) -> FakePwm:  # noqa: ANN003
    return FakePwm(mode=kwargs["mode"], frequency=kwargs["frequency"])


def make_actuator(
    *,
    mode: str = "auto",
    frequency: int = 25000,
    sysfs_factory=sysfs_ok,  # noqa: ANN001
    wait_for_daemon=None,  # noqa: ANN001
) -> tuple[AutoPwmActuator, list[FakePwm]]:
    created: list[FakePwm] = []

    def tracking_pigpio(**kwargs) -> FakePwm:  # noqa: ANN003
        actuator = pigpio_factory(**kwargs)
        created.append(actuator)
        return actuator

    actuator = AutoPwmActuator(
        mode=mode,
        frequency=frequency,
        pin=18,
        sysfs_factory=sysfs_factory,
        pigpio_factory=tracking_pigpio,
        wait_for_daemon=wait_for_daemon,
    )
    return actuator, created


def test_auto_prefers_sysfs() -> None:
    actuator, pigpio_created = make_actuator()
    actuator.connect()
    assert actuator.mode == "sysfs"
    assert actuator.frequency == 25000
    assert pigpio_created == []


def test_auto_falls_back_to_software_at_20_khz() -> None:
    actuator, pigpio_created = make_actuator(sysfs_factory=sysfs_fail)
    actuator.connect()
    assert actuator.connected
    assert actuator.mode == "software"
    assert actuator.frequency == 20000
    assert len(pigpio_created) == 1
    assert pigpio_created[0].connect_calls == 1


def test_auto_does_not_raise_a_software_frequency() -> None:
    actuator, _ = make_actuator(frequency=15000, sysfs_factory=sysfs_fail)
    actuator.connect()
    assert actuator.frequency == 15000


def test_software_mode_skips_sysfs() -> None:
    actuator, pigpio_created = make_actuator(mode="software")
    actuator.connect()
    assert actuator.mode == "software"
    assert actuator.frequency == 20000
    assert len(pigpio_created) == 1


def test_hardware_mode_skips_sysfs() -> None:
    actuator, pigpio_created = make_actuator(mode="hardware")
    actuator.connect()
    assert actuator.mode == "hardware"
    assert actuator.frequency == 25000
    assert len(pigpio_created) == 1


def test_strict_sysfs_raises_when_unavailable() -> None:
    actuator, _ = make_actuator(mode="sysfs", sysfs_factory=sysfs_fail)
    with pytest.raises(ActuatorError, match="no PWM chip"):
        actuator.connect()


def test_delegates_duty_to_the_selected_backend() -> None:
    actuator, _ = make_actuator()
    actuator.connect()
    actuator.set_duty(35)
    assert actuator.read_duty() == 42.0
    actuator.close()
    assert not actuator.connected


def test_operations_before_connect_raise() -> None:
    actuator, _ = make_actuator()
    with pytest.raises(ActuatorError, match="not connected"):
        actuator.set_duty(50)


def test_first_pigpio_connect_waits_for_the_daemon() -> None:
    waits: list[bool] = []
    actuator, _ = make_actuator(
        sysfs_factory=sysfs_fail,
        wait_for_daemon=lambda: waits.append(True),
    )
    actuator.connect()
    assert waits == [True]
    actuator.close()
    actuator.connect()
    assert waits == [True]


def test_sysfs_connect_does_not_wait_for_pigpiod() -> None:
    waits: list[bool] = []
    actuator, _ = make_actuator(wait_for_daemon=lambda: waits.append(True))
    actuator.connect()
    assert actuator.mode == "sysfs"
    assert waits == []
