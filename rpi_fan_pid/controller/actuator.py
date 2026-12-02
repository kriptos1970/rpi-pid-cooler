"""pigpio PWM actuator with hardware/software modes."""

from __future__ import annotations

import logging
from typing import Any, Callable, Protocol

import pigpio

_LOGGER = logging.getLogger(__name__)

HARDWARE_PWM_PINS = frozenset({12, 13, 18, 19})
SOFTWARE_PWM_RANGE = 1000


class ActuatorError(RuntimeError):
    """Raised when the PWM actuator cannot complete an operation."""


class PwmActuator(Protocol):
    """Common interface for pigpio and sysfs PWM backends."""

    @property
    def connected(self) -> bool: ...

    @property
    def mode(self) -> str: ...

    @property
    def frequency(self) -> int: ...

    def connect(self) -> None: ...

    def set_duty(self, duty: float) -> None: ...

    def read_duty(self) -> float | None: ...

    def close(self) -> None: ...


class PigpioActuator:
    """Drive a fan PWM pin through the pigpio daemon."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        pin: int,
        mode: str,
        frequency: int,
        pi_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.pin = pin
        self._mode = mode
        self._frequency = frequency
        self._pi_factory = pi_factory or pigpio.pi
        self._pi: Any | None = None
        self._last_duty = 0.0

    @property
    def connected(self) -> bool:
        """Return True when the pigpio socket is usable."""
        return self._pi is not None and bool(getattr(self._pi, "connected", False))

    @property
    def mode(self) -> str:
        """Return the active PWM mode after any fallback."""
        return self._mode

    @property
    def frequency(self) -> int:
        """Return the active PWM frequency."""
        return self._frequency

    def connect(self) -> None:
        """Connect to pigpiod and configure the PWM pin."""
        self.close()
        if self._mode == "hardware" and self.pin not in HARDWARE_PWM_PINS:
            raise ActuatorError(
                f"GPIO {self.pin} does not support hardware PWM "
                f"(use one of {sorted(HARDWARE_PWM_PINS)})"
            )
        pi = self._pi_factory(self.host, self.port)
        if not getattr(pi, "connected", False):
            try:
                pi.stop()
            except Exception:  # noqa: BLE001
                pass
            raise ActuatorError(f"Cannot connect to pigpiod at {self.host}:{self.port}")
        self._pi = pi
        try:
            self._configure()
        except ActuatorError:
            if self._mode != "hardware":
                self.close()
                raise
            _LOGGER.warning("Hardware PWM failed; falling back to software PWM")
            self._mode = "software"
            try:
                self._configure()
            except ActuatorError:
                self.close()
                raise
        self._last_duty = 0.0

    def _configure(self) -> None:
        pi = self._require_pi()
        if self._mode == "hardware":
            if self.pin not in HARDWARE_PWM_PINS:
                raise ActuatorError(
                    f"GPIO {self.pin} does not support hardware PWM "
                    f"(use one of {sorted(HARDWARE_PWM_PINS)})"
                )
            status = pi.hardware_PWM(self.pin, self._frequency, 0)
            if status < 0:
                raise ActuatorError(f"hardware_PWM failed with status {status}")
            return

        actual = pi.set_PWM_frequency(self.pin, self._frequency)
        if actual < 0:
            raise ActuatorError(f"set_PWM_frequency failed with status {actual}")
        self._frequency = int(actual)
        if pi.set_PWM_range(self.pin, SOFTWARE_PWM_RANGE) < 0:
            raise ActuatorError("set_PWM_range failed")
        if pi.set_PWM_dutycycle(self.pin, 0) < 0:
            raise ActuatorError("set_PWM_dutycycle failed")

    def set_duty(self, duty: float) -> None:
        """Set the fan duty cycle in percent."""
        pi = self._require_pi()
        duty = max(0.0, min(100.0, float(duty)))
        if self._mode == "hardware":
            status = pi.hardware_PWM(
                self.pin, self._frequency, int(round(duty * 10_000))
            )
        else:
            status = pi.set_PWM_dutycycle(
                self.pin, int(round(duty * SOFTWARE_PWM_RANGE / 100))
            )
        if status < 0:
            raise ActuatorError(f"Could not set PWM duty: status {status}")
        self._last_duty = duty

    def read_duty(self) -> float | None:
        """Read the current duty cycle in percent, if possible."""
        pi = self._require_pi()
        raw = pi.get_PWM_dutycycle(self.pin)
        if raw < 0:
            return None
        pwm_range = pi.get_PWM_range(self.pin)
        if pwm_range <= 0:
            return self._last_duty
        return round(raw / pwm_range * 100.0, 1)

    def close(self) -> None:
        """Close the pigpio socket without stopping the PWM output."""
        pi = self._pi
        self._pi = None
        if pi is None:
            return
        try:
            pi.stop()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Error while closing pigpio connection", exc_info=True)

    def _require_pi(self) -> Any:
        if self._pi is None or not getattr(self._pi, "connected", False):
            raise ActuatorError("pigpio is not connected")
        return self._pi
