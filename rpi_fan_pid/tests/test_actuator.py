"""pigpio actuator tests."""

from __future__ import annotations

import pytest

from controller.actuator import ActuatorError, PigpioActuator


class FakePi:
    def __init__(
        self,
        *,
        connected: bool = True,
        hardware_status: int = 0,
        software_frequency: int = 8000,
    ) -> None:
        self.connected = connected
        self.hardware_status = hardware_status
        self.software_frequency = software_frequency
        self.duty_raw = 0
        self.pwm_range = 1000
        self.calls: list[tuple[object, ...]] = []
        self.stopped = False

    def hardware_PWM(self, pin: int, frequency: int, duty: int) -> int:
        self.calls.append(("hardware", pin, frequency, duty))
        self.duty_raw = duty
        self.pwm_range = 1_000_000
        return self.hardware_status

    def set_PWM_frequency(self, pin: int, frequency: int) -> int:
        self.calls.append(("frequency", pin, frequency))
        return self.software_frequency

    def set_PWM_range(self, pin: int, pwm_range: int) -> int:
        self.calls.append(("range", pin, pwm_range))
        self.pwm_range = pwm_range
        return 0

    def set_PWM_dutycycle(self, pin: int, duty: int) -> int:
        self.calls.append(("duty", pin, duty))
        self.duty_raw = duty
        return 0

    def get_PWM_dutycycle(self, pin: int) -> int:
        return self.duty_raw

    def get_PWM_range(self, pin: int) -> int:
        return self.pwm_range

    def stop(self) -> None:
        self.stopped = True


def test_hardware_connect_and_duty() -> None:
    pi = FakePi()
    actuator = PigpioActuator(
        host="localhost",
        port=8888,
        pin=18,
        mode="hardware",
        frequency=25000,
        pi_factory=lambda host, port: pi,
    )
    actuator.connect()
    assert actuator.connected
    assert actuator.mode == "hardware"
    actuator.set_duty(60)
    assert pi.duty_raw == 600000
    assert actuator.read_duty() == 60.0


def test_connection_failure_raises() -> None:
    pi = FakePi(connected=False)
    actuator = PigpioActuator(
        host="localhost",
        port=8888,
        pin=18,
        mode="hardware",
        frequency=25000,
        pi_factory=lambda host, port: pi,
    )
    with pytest.raises(ActuatorError, match="Cannot connect"):
        actuator.connect()
    assert pi.stopped


def test_hardware_failure_falls_back_to_software() -> None:
    pi = FakePi(hardware_status=-1, software_frequency=8000)
    actuator = PigpioActuator(
        host="localhost",
        port=8888,
        pin=18,
        mode="hardware",
        frequency=25000,
        pi_factory=lambda host, port: pi,
    )
    actuator.connect()
    assert actuator.mode == "software"
    assert actuator.frequency == 8000
    actuator.set_duty(50)
    assert pi.duty_raw == 500
    assert actuator.read_duty() == 50.0


def test_hardware_pin_is_validated() -> None:
    pi = FakePi()
    actuator = PigpioActuator(
        host="localhost",
        port=8888,
        pin=17,
        mode="hardware",
        frequency=25000,
        pi_factory=lambda host, port: pi,
    )
    with pytest.raises(ActuatorError, match="does not support hardware PWM"):
        actuator.connect()


def test_close_does_not_reset_pwm() -> None:
    pi = FakePi()
    actuator = PigpioActuator(
        host="localhost",
        port=8888,
        pin=18,
        mode="hardware",
        frequency=25000,
        pi_factory=lambda host, port: pi,
    )
    actuator.connect()
    actuator.set_duty(40)
    actuator.close()
    assert pi.stopped
    assert pi.duty_raw == 400000
    assert not actuator.connected


def test_reconnect_creates_a_new_connection() -> None:
    devices = [FakePi(), FakePi()]
    actuator = PigpioActuator(
        host="localhost",
        port=8888,
        pin=18,
        mode="hardware",
        frequency=25000,
        pi_factory=lambda host, port: devices.pop(0),
    )
    actuator.connect()
    actuator.close()
    actuator.connect()
    assert actuator.connected
