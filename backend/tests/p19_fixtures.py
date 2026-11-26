"""Shared pytest fixtures for the P19 suites: a no-network guard and the composed synthetic world."""
from __future__ import annotations

import hashlib
import socket
from pathlib import Path

import pytest

from tests.p19_world import make_world

URL = "/api/v2/assistant"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    attempts = []

    def blocked(*args, **kwargs):
        attempts.append(1)
        raise AssertionError("P19 tests must never open a network connection")

    for name in ("connect", "connect_ex", "bind", "listen"):
        monkeypatch.setattr(socket.socket, name, blocked, raising=True)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    yield attempts
    assert attempts == []


@pytest.fixture
def world(tmp_path, monkeypatch):
    return make_world(tmp_path, monkeypatch)


def digest_files(root: Path, *names: str) -> dict[str, str]:
    """SHA-256 of the given files (a read-only proof: a byte of the source databases may not change)."""
    return {n: hashlib.sha256((root / n).read_bytes()).hexdigest() for n in names if (root / n).exists()}


SOURCE_STATE = ("serving.sqlite", "context.db", "monitor.db")


def claims(answer: dict) -> list[dict]:
    return answer["answer"]["claims"]


def texts(answer: dict) -> str:
    return " ".join(c["text"] for c in claims(answer))
