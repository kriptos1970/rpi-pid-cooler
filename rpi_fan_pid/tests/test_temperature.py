"""CPU temperature reader tests."""

from __future__ import annotations

import io
import urllib.request

from controller.temperature import read_cpu_temperature


def test_reads_thermal_zone(tmp_path) -> None:
    path = tmp_path / "temp"
    path.write_text("48200\n", encoding="utf-8")
    assert read_cpu_temperature(str(path)) == 48.2


def test_missing_file_returns_none(tmp_path) -> None:
    assert read_cpu_temperature(str(tmp_path / "missing")) is None


def test_invalid_content_returns_none(tmp_path) -> None:
    path = tmp_path / "temp"
    path.write_text("not-a-number", encoding="utf-8")
    assert read_cpu_temperature(str(path)) is None


def test_supervisor_fallback(monkeypatch, tmp_path) -> None:
    response = io.BytesIO(b'{"state": "47.5"}')

    def fake_urlopen(request, timeout):  # noqa: ANN001, ARG001
        assert "sensor.processor_temperature" in request.full_url
        assert request.headers["Authorization"] == "Bearer token"
        return response

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    value = read_cpu_temperature(
        str(tmp_path / "missing"),
        fallback_entity="sensor.processor_temperature",
        supervisor_token="token",
    )
    assert value == 47.5


def test_supervisor_fallback_requires_token(tmp_path, monkeypatch) -> None:
    def fake_urlopen(*args, **kwargs):  # noqa: ANN002, ANN003, ARG001
        raise AssertionError("urlopen must not be called without a token")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert (
        read_cpu_temperature(
            str(tmp_path / "missing"),
            fallback_entity="sensor.processor_temperature",
            supervisor_token=None,
        )
        is None
    )
