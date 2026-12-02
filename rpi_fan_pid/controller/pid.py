"""Cooling PID wrapper around simple-pid."""

from __future__ import annotations

from simple_pid import PID


class CoolingPid:
    """PID controller for a cooling actuator.

    simple-pid computes ``error = setpoint - input``.  For cooling we want a
    positive output when the measured temperature is *above* the setpoint, so
    both the setpoint and the input are negated.  The configured gains stay
    positive and the output limits remain in duty-cycle percent.
    """

    def __init__(
        self,
        *,
        setpoint: float,
        kp: float,
        ki: float,
        kd: float,
        output_min: float,
        output_max: float,
        startup_output: float,
    ) -> None:
        self._setpoint = float(setpoint)
        self._output_min = float(output_min)
        self._output_max = float(output_max)
        self._pid = PID(
            Kp=kp,
            Ki=ki,
            Kd=kd,
            setpoint=-self._setpoint,
            sample_time=None,
            output_limits=(self._output_min, self._output_max),
            auto_mode=False,
        )
        self._pid.set_auto_mode(True, startup_output)

    @property
    def setpoint(self) -> float:
        """Return the configured temperature setpoint."""
        return self._setpoint

    @property
    def components(self) -> tuple[float, float, float]:
        """Return the last P, I and D contributions."""
        return self._pid.components

    def update(self, temperature: float) -> float:
        """Compute the output for a measured temperature."""
        output = self._pid(-float(temperature))
        if output is None:
            return self._output_min
        return float(round(output))

    def reset(self, output: float) -> None:
        """Restart the controller from a known output (bumpless transfer)."""
        self._pid.set_auto_mode(False)
        self._pid.set_auto_mode(True, float(output))
