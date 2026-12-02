"""Startup readiness tests for pigpiod."""

from __future__ import annotations

import socket

from controller.main import wait_for_pigpiod


def test_wait_returns_when_the_port_accepts_connections() -> None:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    try:
        port = server.getsockname()[1]
        wait_for_pigpiod("127.0.0.1", port, timeout=2.0)
    finally:
        server.close()


def test_wait_returns_when_the_timeout_expires() -> None:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    port = server.getsockname()[1]
    server.close()
    wait_for_pigpiod("127.0.0.1", port, timeout=0.15)
