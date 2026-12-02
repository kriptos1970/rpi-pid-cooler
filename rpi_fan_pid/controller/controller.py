"""PID control loop and fail-safe handling."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable

from .actuator import ActuatorError, PwmActuator
from .config import Config
from .mqtt import MqttPublisher
from .pid import CoolingPid

_LOGGER = logging.getLogger(__name__)

RECONNECT_DELAY_SECONDS = 2.0


@dataclass(frozen=True)
class ControllerState:
    """State published to Home Assistant after one control tick."""

    fan_speed: float
    cpu_temperature: float | None
    status: str
    pid_output: float | None = None
    error: float | None = None


class FanController:
    """Run the cooling PID and keep pigpio/MQTT failures non-fatal."""

    def __init__(
        self,
        config: Config,
        actuator: PwmActuator,
        pid: CoolingPid,
        read_temperature: Callable[[], float | None],
        publisher: MqttPublisher,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        logger: logging.Logger = _LOGGER,
    ) -> None:
        self.config = config
        self.actuator = actuator
        self.pid = pid
        self.read_temperature = read_temperature
        self.publisher = publisher
        self._clock = clock
        self._sleep = sleep
        self._logger = logger
        self._last_duty: float | None = None
        self._last_pid_output: float | None = None
        self._lost_since: float | None = None
        self._ever_connected = False
        self._stop = False

    def stop(self) -> None:
        """Ask the control loop to stop at the next iteration."""
        self._stop = True

    def initialize(self) -> None:
        """Start MQTT and connect to pigpio with the startup duty."""
        self.publisher.start()
        self._connect(initial=True)
        self._publish(
            ControllerState(
                fan_speed=float(self._last_duty or 0.0),
                cpu_temperature=None,
                status="starting",
            )
        )

    def tick(self, now: float | None = None) -> ControllerState:
        """Read the temperature, run the PID and publish one state."""
        timestamp = self._clock() if now is None else now
        temperature = self.read_temperature()

        if temperature is None:
            return self._handle_sensor_loss(timestamp)

        if self._lost_since is not None:
            self._logger.info("CPU temperature recovered")
            self._lost_since = None
            self.pid.reset(
                self._last_duty
                if self._last_duty is not None
                else float(self.config.startup_output)
            )

        try:
            if not self.actuator.connected:
                self._connect(initial=not self._ever_connected)

            pid_output = self.pid.update(temperature)
            duty = self._clamp_duty(round(pid_output))
            self._apply_duty(duty)

            actual_duty = self.actuator.read_duty()
            if actual_duty is None:
                actual_duty = duty

            self._last_pid_output = pid_output
            status = "idle" if actual_duty <= 0 else "running"
            state = ControllerState(
                fan_speed=round(actual_duty, 1),
                cpu_temperature=temperature,
                status=status,
                pid_output=pid_output,
                error=round(temperature - self.config.setpoint, 2),
            )
            self._publish(state)
            return state
        except ActuatorError as err:
            self._logger.warning("PWM error: %s", err)
            self.actuator.close()
            state = ControllerState(
                fan_speed=round(self._last_duty or 0.0, 1),
                cpu_temperature=temperature,
                status="pwm_error",
                error=round(temperature - self.config.setpoint, 2),
            )
            self._publish(state)
            return state

    def run_forever(self) -> None:
        """Run the control loop until stop() is called."""
        try:
            self.initialize()
        except ActuatorError as err:
            self._logger.warning("PWM unavailable at startup: %s", err)
            self._publish(
                ControllerState(
                    fan_speed=0.0,
                    cpu_temperature=None,
                    status="pwm_error",
                )
            )

        next_tick = self._clock()
        while not self._stop:
            if not self.actuator.connected:
                try:
                    self._connect(initial=not self._ever_connected)
                except ActuatorError as err:
                    self._logger.warning("pigpio reconnect failed: %s", err)
                    self._publish(
                        ControllerState(
                            fan_speed=round(self._last_duty or 0.0, 1),
                            cpu_temperature=None,
                            status="pwm_error",
                        )
                    )
                    self._sleep(RECONNECT_DELAY_SECONDS)
                    continue

            try:
                self.tick(self._clock())
            except Exception:  # noqa: BLE001
                self._logger.exception("Unexpected controller error")

            next_tick += self.config.sample_time
            now = self._clock()
            if next_tick < now:
                next_tick = now
            self._sleep(next_tick - now)

        self.close()

    def close(self) -> None:
        """Close MQTT and pigpio without stopping the PWM output."""
        try:
            self.publisher.close()
        finally:
            self.actuator.close()

    def _connect(self, *, initial: bool) -> None:
        self.actuator.connect()
        duty = (
            float(self.config.startup_output)
            if initial
            else float(self.config.fail_safe_output)
        )
        self.actuator.set_duty(duty)
        self.pid.reset(duty)
        self._last_duty = duty
        self._ever_connected = True
        self._logger.info(
            "PWM connected: mode=%s frequency=%s Hz duty=%.1f%%",
            self.actuator.mode,
            self.actuator.frequency,
            duty,
        )

    def _handle_sensor_loss(self, now: float) -> ControllerState:
        if self._lost_since is None:
            self._lost_since = now
            self._logger.warning("CPU temperature unavailable")

        duty = self._last_duty
        status = "sensor_lost"
        if now - self._lost_since >= self.config.sensor_timeout:
            try:
                self._apply_duty(float(self.config.fail_safe_output))
                duty = float(self.config.fail_safe_output)
            except ActuatorError as err:
                self._logger.warning("Could not apply fail-safe duty: %s", err)
                self.actuator.close()
                status = "pwm_error"

        state = ControllerState(
            fan_speed=round(duty if duty is not None else 0.0, 1),
            cpu_temperature=None,
            status=status,
        )
        self._publish(state)
        return state

    def _apply_duty(self, duty: float) -> None:
        if self._last_duty is None or abs(duty - self._last_duty) >= 0.05:
            self.actuator.set_duty(duty)
            self._last_duty = duty

    def _clamp_duty(self, duty: float) -> float:
        return float(
            max(self.config.output_min, min(self.config.output_max, duty))
        )

    def _publish(self, state: ControllerState) -> None:
        try:
            self.publisher.publish_state(
                state.fan_speed,
                state.cpu_temperature,
                state.status,
            )
        except Exception:  # noqa: BLE001
            self._logger.exception("Could not publish controller state")
