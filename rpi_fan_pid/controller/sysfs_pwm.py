"""Sysfs PWM actuator for the kernel pwm driver."""

from __future__ import annotations

import errno
import logging
import os
import time
from pathlib import Path

from .actuator import ActuatorError

_LOGGER = logging.getLogger(__name__)

DEFAULT_CHIP_PATH = "/sys/class/pwm/pwmchip0"
_EXPORT_RETRIES = 50
_EXPORT_DELAY = 0.002


class SysfsPwmActuator:
    """Drive a fan PWM through ``/sys/class/pwm``.

    The kernel pwm driver configures the PWM clock through the clock
    framework, which avoids the high-frequency problems seen with pigpio's
    direct register access on this installation.
    """

    def __init__(
        self,
        *,
        chip_path: str | Path = DEFAULT_CHIP_PATH,
        channel: int = 0,
        frequency: int = 25000,
    ) -> None:
        self.chip_path = Path(chip_path)
        self.channel = int(channel)
        self._frequency = int(frequency)
        self._period_ns = 0
        self._connected = False

    @property
    def connected(self) -> bool:
        """Return True when the channel is configured and enabled."""
        return self._connected

    @property
    def mode(self) -> str:
        """Return the active PWM backend name."""
        return "sysfs"

    @property
    def frequency(self) -> int:
        """Return the active PWM frequency."""
        return self._frequency

    @property
    def _pwm_dir(self) -> Path:
        return self.chip_path / f"pwm{self.channel}"

    def connect(self) -> None:
        """Export and configure the PWM channel."""
        self._connected = False
        if not self.chip_path.is_dir():
            raise ActuatorError(f"sysfs PWM chip not found at {self.chip_path}")

        period_ns = int(round(1_000_000_000 / self._frequency))
        if period_ns < 1:
            raise ActuatorError(f"Invalid PWM frequency: {self._frequency} Hz")

        pwm_dir = self._pwm_dir
        exported_here = False
        if not pwm_dir.is_dir():
            try:
                self._write(self.chip_path / "export", self.channel)
            except OSError as err:
                if err.errno != errno.EBUSY or not pwm_dir.is_dir():
                    raise ActuatorError(
                        f"Cannot export PWM channel {self.channel}: {err}"
                    ) from err
            else:
                exported_here = True
                if not self._wait_for_dir(pwm_dir):
                    self._unexport()
                    raise ActuatorError(
                        f"PWM channel {self.channel} did not appear after export"
                    )

        try:
            self._write(pwm_dir / "period", period_ns)
            self._write(pwm_dir / "duty_cycle", 0)
            if (pwm_dir / "polarity").exists():
                try:
                    self._write(pwm_dir / "polarity", "normal")
                except OSError:
                    _LOGGER.debug("Could not set PWM polarity", exc_info=True)
            self._write(pwm_dir / "enable", 1)
        except OSError as err:
            if exported_here:
                self._unexport()
            raise ActuatorError(f"Cannot configure sysfs PWM: {err}") from err

        self._period_ns = period_ns
        self._frequency = int(round(1_000_000_000 / period_ns))
        self._connected = True

    def set_duty(self, duty: float) -> None:
        """Set the fan duty cycle in percent."""
        if not self._connected:
            raise ActuatorError("sysfs PWM is not connected")
        duty = max(0.0, min(100.0, float(duty)))
        duty_ns = int(round(self._period_ns * duty / 100.0))
        try:
            self._write(self._pwm_dir / "duty_cycle", duty_ns)
        except OSError as err:
            raise ActuatorError(f"Could not set sysfs PWM duty: {err}") from err

    def read_duty(self) -> float | None:
        """Read the current duty cycle in percent, if possible."""
        try:
            period = int(self._read(self._pwm_dir / "period"))
            duty = int(self._read(self._pwm_dir / "duty_cycle"))
        except (OSError, ValueError):
            return None
        if period <= 0:
            return None
        return round(duty / period * 100.0, 1)

    def close(self) -> None:
        """Stop using the channel without disabling the PWM output."""
        self._connected = False

    def _wait_for_dir(self, path: Path) -> bool:
        for _ in range(_EXPORT_RETRIES):
            if path.is_dir():
                return True
            time.sleep(_EXPORT_DELAY)
        return path.is_dir()

    def _unexport(self) -> None:
        try:
            self._write(self._pwm_dir / "enable", 0)
        except OSError:
            pass
        try:
            self._write(self.chip_path / "unexport", self.channel)
        except OSError:
            _LOGGER.debug("Could not unexport PWM channel", exc_info=True)

    @staticmethod
    def _read(path: Path) -> str:
        return path.read_text(encoding="ascii").strip()

    @staticmethod
    def _write(path: Path, value: object) -> None:
        descriptor = os.open(str(path), os.O_WRONLY | os.O_TRUNC)
        try:
            os.write(descriptor, str(value).encode("ascii"))
        finally:
            os.close(descriptor)
