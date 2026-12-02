"""Cooling PID tests."""

from __future__ import annotations

from controller.pid import CoolingPid


def test_cooling_sign_positive_above_setpoint() -> None:
    pid = CoolingPid(
        setpoint=48,
        kp=1,
        ki=0,
        kd=0,
        output_min=0,
        output_max=100,
        startup_output=0,
    )
    assert pid.update(50) == 2.0


def test_cooling_sign_is_clamped_below_setpoint() -> None:
    pid = CoolingPid(
        setpoint=48,
        kp=1,
        ki=0,
        kd=0,
        output_min=0,
        output_max=100,
        startup_output=0,
    )
    assert pid.update(46) == 0.0


def test_startup_output_seeds_integral() -> None:
    pid = CoolingPid(
        setpoint=48,
        kp=1,
        ki=0,
        kd=0,
        output_min=0,
        output_max=100,
        startup_output=60,
    )
    assert pid.update(48) == 60.0


def test_output_is_limited() -> None:
    pid = CoolingPid(
        setpoint=48,
        kp=10,
        ki=0,
        kd=0,
        output_min=20,
        output_max=100,
        startup_output=60,
    )
    assert pid.update(40) == 20.0


def test_reset_is_bumpless() -> None:
    pid = CoolingPid(
        setpoint=48,
        kp=1,
        ki=0,
        kd=0,
        output_min=0,
        output_max=100,
        startup_output=60,
    )
    pid.reset(30)
    assert pid.update(48) == 30.0
