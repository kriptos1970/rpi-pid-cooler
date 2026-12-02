"""Sysfs PWM backend tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from controller.actuator import ActuatorError
from controller.sysfs_pwm import SysfsPwmActuator


def make_chip(tmp_path: Path) -> tuple[Path, Path]:
    chip = tmp_path / "pwmchip0"
    chip.mkdir()
    (chip / "export").write_text("")
    (chip / "unexport").write_text("")
    (chip / "npwm").write_text("1\n")
    pwm = chip / "pwm0"
    pwm.mkdir()
    for name in ("period", "duty_cycle", "enable"):
        (pwm / name).write_text("0\n")
    (pwm / "polarity").write_text("normal\n")
    return chip, pwm


def test_connect_configures_the_channel(tmp_path: Path) -> None:
    chip, pwm = make_chip(tmp_path)
    actuator = SysfsPwmActuator(chip_path=chip, channel=0, frequency=25000)
    actuator.connect()
    assert actuator.connected
    assert actuator.mode == "sysfs"
    assert actuator.frequency == 25000
    assert (pwm / "period").read_text().strip() == "40000"
    assert (pwm / "duty_cycle").read_text().strip() == "0"
    assert (pwm / "enable").read_text().strip() == "1"


def test_set_and_read_duty(tmp_path: Path) -> None:
    chip, pwm = make_chip(tmp_path)
    actuator = SysfsPwmActuator(chip_path=chip, channel=0, frequency=25000)
    actuator.connect()
    actuator.set_duty(50)
    assert (pwm / "duty_cycle").read_text().strip() == "20000"
    assert actuator.read_duty() == 50.0
    actuator.set_duty(20)
    assert (pwm / "duty_cycle").read_text().strip() == "8000"
    assert actuator.read_duty() == 20.0


def test_missing_chip_raises(tmp_path: Path) -> None:
    actuator = SysfsPwmActuator(
        chip_path=tmp_path / "missing",
        channel=0,
        frequency=25000,
    )
    with pytest.raises(ActuatorError, match="not found"):
        actuator.connect()


def test_export_creates_the_channel(tmp_path: Path, monkeypatch) -> None:
    chip = tmp_path / "pwmchip0"
    chip.mkdir()
    (chip / "export").write_text("")
    (chip / "unexport").write_text("")
    pwm = chip / "pwm0"

    def fake_write(self, path, value) -> None:  # noqa: ANN001
        if path == chip / "export":
            pwm.mkdir(exist_ok=True)
            for name in ("period", "duty_cycle", "enable"):
                (pwm / name).write_text("0\n")
            (pwm / "polarity").write_text("normal\n")
        path.write_text(str(value))

    monkeypatch.setattr(SysfsPwmActuator, "_write", fake_write)
    actuator = SysfsPwmActuator(chip_path=chip, channel=0, frequency=25000)
    actuator.connect()
    assert pwm.is_dir()
    assert (pwm / "period").read_text().strip() == "40000"
    assert (pwm / "enable").read_text().strip() == "1"


def test_configure_error_unexports_the_channel(tmp_path: Path, monkeypatch) -> None:
    chip = tmp_path / "pwmchip0"
    chip.mkdir()
    (chip / "export").write_text("")
    (chip / "unexport").write_text("")
    pwm = chip / "pwm0"
    writes: list[tuple[str, object]] = []

    def fake_write(self, path, value) -> None:  # noqa: ANN001
        writes.append((path.name, value))
        if path == chip / "export":
            pwm.mkdir(exist_ok=True)
            for name in ("period", "duty_cycle", "enable"):
                (pwm / name).write_text("0\n")
            (pwm / "polarity").write_text("normal\n")
        if path.name == "period":
            raise OSError("permission denied")
        path.write_text(str(value))

    monkeypatch.setattr(SysfsPwmActuator, "_write", fake_write)
    actuator = SysfsPwmActuator(chip_path=chip, channel=0, frequency=25000)
    with pytest.raises(ActuatorError, match="Cannot configure"):
        actuator.connect()
    assert ("unexport", 0) in writes


def test_close_leaves_the_pwm_enabled(tmp_path: Path) -> None:
    chip, pwm = make_chip(tmp_path)
    actuator = SysfsPwmActuator(chip_path=chip, channel=0, frequency=25000)
    actuator.connect()
    actuator.set_duty(40)
    actuator.close()
    assert not actuator.connected
    assert (pwm / "enable").read_text().strip() == "1"
    assert (pwm / "duty_cycle").read_text().strip() == "16000"
