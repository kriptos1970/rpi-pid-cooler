"""PWM backend selection with a safe software fallback."""

from __future__ import annotations

import logging
from typing import Callable

from .actuator import ActuatorError, PigpioActuator, PwmActuator
from .sysfs_pwm import DEFAULT_CHIP_PATH, SysfsPwmActuator

_LOGGER = logging.getLogger(__name__)

SOFTWARE_PWM_MAX_FREQUENCY = 20000


class AutoPwmActuator:
    """Try the sysfs backend, then fall back to pigpio software PWM.

    The fallback is deliberately unconditional for ``auto``: a missing
    ``/sys/class/pwm`` chip, a read-only sysfs, or a configuration error
    must never leave the fan without a controller.  ``sysfs`` is strict and
    raises instead, which is useful only for a deliberate hardware test.
    """

    def __init__(
        self,
        *,
        mode: str,
        frequency: int,
        pin: int,
        pigpio_host: str = "127.0.0.1",
        pigpio_port: int = 8888,
        chip_path: str = DEFAULT_CHIP_PATH,
        channel: int = 0,
        sysfs_factory: Callable[..., PwmActuator] = SysfsPwmActuator,
        pigpio_factory: Callable[..., PwmActuator] = PigpioActuator,
        wait_for_daemon: Callable[[], None] | None = None,
        logger: logging.Logger = _LOGGER,
    ) -> None:
        self._mode = mode
        self._frequency = int(frequency)
        self._pin = int(pin)
        self._pigpio_host = pigpio_host
        self._pigpio_port = pigpio_port
        self._chip_path = chip_path
        self._channel = int(channel)
        self._sysfs_factory = sysfs_factory
        self._pigpio_factory = pigpio_factory
        self._wait_for_daemon = wait_for_daemon
        self._logger = logger
        self._inner: PwmActuator | None = None
        self._first_pigpio_connect = True

    @property
    def connected(self) -> bool:
        """Return True when the selected backend is connected."""
        return self._inner is not None and self._inner.connected

    @property
    def mode(self) -> str:
        """Return the active backend name."""
        return self._inner.mode if self._inner is not None else self._mode

    @property
    def frequency(self) -> int:
        """Return the active frequency."""
        return self._inner.frequency if self._inner is not None else self._frequency

    def connect(self) -> None:
        """Connect the best available backend."""
        if self._mode in ("auto", "sysfs"):
            try:
                sysfs = self._sysfs_factory(
                    chip_path=self._chip_path,
                    channel=self._channel,
                    frequency=self._frequency,
                )
                sysfs.connect()
            except ActuatorError as err:
                if self._mode == "sysfs":
                    raise
                self._logger.warning(
                    "sysfs PWM unavailable (%s); falling back to software PWM",
                    err,
                )
            else:
                self._inner = sysfs
                return

        pigpio_mode = "hardware" if self._mode == "hardware" else "software"
        frequency = self._frequency
        if pigpio_mode == "software":
            frequency = min(frequency, SOFTWARE_PWM_MAX_FREQUENCY)
        if self._first_pigpio_connect:
            # pigpiod is started in parallel by s6; give it a moment instead
            # of failing the first connect while it is still opening its port.
            if self._wait_for_daemon is not None:
                self._wait_for_daemon()
            self._first_pigpio_connect = False
        actuator = self._pigpio_factory(
            host=self._pigpio_host,
            port=self._pigpio_port,
            pin=self._pin,
            mode=pigpio_mode,
            frequency=frequency,
        )
        actuator.connect()
        self._inner = actuator

    def set_duty(self, duty: float) -> None:
        """Set the duty cycle through the active backend."""
        self._require_inner().set_duty(duty)

    def read_duty(self) -> float | None:
        """Read the duty cycle from the active backend."""
        return self._require_inner().read_duty()

    def close(self) -> None:
        """Close the active backend without stopping its output."""
        if self._inner is not None:
            self._inner.close()

    def _require_inner(self) -> PwmActuator:
        if self._inner is None:
            raise ActuatorError("PWM backend is not connected")
        return self._inner
