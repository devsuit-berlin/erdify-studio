"""erdify's notes and warnings: each one once, also while the canvas reloads the project."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from erdify_studio import _server
from erdify_studio.cli import _load, _Messages, main

MODELS = """\
from sqlmodel import Field, SQLModel


class User(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
"""


def _configure(root: Path, *unknown: str, studio: str = "") -> None:
    """Write a config with ``unknown`` erdify keys: erdify warns about each one."""
    keys = "".join(f"{key} = 1\n" for key in unknown)
    (root / "pyproject.toml").write_text(f"[tool.erdify]\n{keys}[tool.erdify-studio]\n{studio}")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "models.py").write_text(MODELS)
    _configure(tmp_path, "first", studio='export_dir = "erd"\n')
    return tmp_path


@pytest.fixture
def server(project: Path, capsys: pytest.CaptureFixture[str]) -> Iterator[_server.StudioServer]:
    """A canvas server for ``project``, loaded once; ``refresh`` is the watcher's tick.

    ``capsys`` is requested so that it captures the first load's messages too.
    """
    messages = _Messages()
    server = _server.start_server(lambda: _load(project, messages), display=str, min_interval=3600)
    yield server
    server.server_close()


def _count(err: str, key: str) -> int:
    return sum(f"'{key}'" in line for line in err.splitlines())


def test_the_canvas_prints_a_lasting_message_once(
    server: _server.StudioServer, capsys: pytest.CaptureFixture[str]
) -> None:
    for _ in range(3):
        server.refresh()
    assert _count(capsys.readouterr().err, "first") == 1


def test_the_canvas_prints_only_the_new_message(
    server: _server.StudioServer, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    _configure(project, "first", "second")
    server.refresh()
    server.refresh()
    err = capsys.readouterr().err
    assert (_count(err, "first"), _count(err, "second")) == (0, 1)


def test_the_canvas_prints_a_message_that_comes_back(
    server: _server.StudioServer, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _configure(project)
    server.refresh()
    capsys.readouterr()
    _configure(project, "first")
    server.refresh()
    assert _count(capsys.readouterr().err, "first") == 1


def test_a_failed_load_does_not_repeat_the_messages(
    server: _server.StudioServer, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    (project / "models.py").write_text("class User(")
    server.refresh()
    assert server.snapshot().error is not None
    (project / "models.py").write_text(MODELS)
    server.refresh()
    assert server.snapshot().error is None
    assert _count(capsys.readouterr().err, "first") == 0


def test_open_reports_through_one_memory(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    static = project / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    monkeypatch.setattr(_server, "STATIC_DIR", static)
    monkeypatch.setattr(
        _server.StudioServer, "serve_forever", lambda server: [server.refresh() for _ in range(3)]
    )
    assert main(["open", "--no-browser", str(project)]) == 0
    assert _count(capsys.readouterr().err, "first") == 1


def test_one_shot_commands_print_every_message_once(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _configure(project, "first", "second", studio='export_dir = "erd"\n')
    for command in (["place", "--auto"], ["export"], ["check"]):
        assert main([*command, str(project)]) == 0
        out, err = capsys.readouterr()
        assert (_count(err, "first"), _count(err, "second")) == (1, 1)
        assert (_count(out, "first"), _count(out, "second")) == (0, 0)


def test_messages_are_printed_before_a_config_error(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _configure(project, "first", studio='group_by = "nope"\n')
    assert main(["check", str(project)]) == 2
    *messages, error = capsys.readouterr().err.splitlines()
    assert _count("\n".join(messages), "first") == 1
    assert error.startswith("erdify-studio: error: ")
