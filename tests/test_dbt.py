"""dbt manifests (erdify 1.10): layouts that don't depend on a developer's schema, errors."""

import json
import shutil
from pathlib import Path
from typing import Any

import erdify
import pytest

from erdify_studio import DEFAULT_GROUP, _server, entity_groups, entity_keys
from erdify_studio._export import build_studio
from erdify_studio.cli import _load, main

KEYS = {"dim_customer.v1", "dim_customer.v2", "fct_order", "raw.customers"}


def _node(kind: str, name: str, schema: str, **extra: Any) -> dict[str, Any]:
    return {
        "name": name,
        "package_name": "shop",
        "resource_type": kind,
        "schema": schema,
        "columns": {"id": {"name": "id", "data_type": "integer"}},
        **extra,
    }


def _relationship(column: str, to: str, target: str) -> dict[str, Any]:
    return {
        "name": f"relationships_fct_order_{column}",
        "package_name": "shop",
        "resource_type": "test",
        "attached_node": "model.shop.fct_order",
        "column_name": column,
        "depends_on": {"nodes": [target, "model.shop.fct_order"]},
        "test_metadata": {
            "name": "relationships",
            "kwargs": {"column_name": column, "to": to, "field": "id"},
        },
    }


def _manifest(schema: str) -> str:
    """A manifest of a dbt target with ``schema``, cut to what erdify reads."""
    source = "source.shop.raw.customers"
    customer = "model.shop.dim_customer.v2"
    return json.dumps(
        {
            "metadata": {
                "dbt_schema_version": "https://schemas.getdbt.com/dbt/manifest/v12.json",
                "adapter_type": "postgres",
            },
            "nodes": {
                **{
                    f"model.shop.dim_customer.v{v}": _node(
                        "model",
                        "dim_customer",
                        schema,
                        alias=f"dim_customer_v{v}",
                        version=v,
                        latest_version=2,
                    )
                    for v in (1, 2)
                },
                "model.shop.fct_order": _node("model", "fct_order", schema, alias="fct_order"),
                "test.shop.a": _relationship("customer_id", "ref('dim_customer', v=2)", customer),
                "test.shop.b": _relationship("raw_id", "source('raw', 'customers')", source),
            },
            "sources": {
                source: _node(
                    "source", "customers", schema, source_name="raw", identifier="customers"
                )
            },
        }
    )


def _project(root: Path, schema: str = "analytics", studio: str = "") -> Path:
    """Write a dbt project to ``root`` and return its manifest."""
    (root / "target").mkdir(parents=True, exist_ok=True)
    (root / "pyproject.toml").write_text(f"[tool.erdify-studio]\n{studio}")
    manifest = root / "target" / "manifest.json"
    manifest.write_text(_manifest(schema))
    return manifest


# --- layouts and SVGs don't depend on the schema -------------------------------------


def test_keys_are_erdifys_entity_names(tmp_path: Path) -> None:
    project = erdify.load_project(_project(tmp_path), strict=True)
    assert entity_keys(project.entities) == {key: key for key in KEYS}


def test_auto_does_not_group_by_schema(tmp_path: Path) -> None:
    project = erdify.load_project(_project(tmp_path), strict=True)
    assert entity_groups(project.entities, "auto") == dict.fromkeys(KEYS, DEFAULT_GROUP)


def test_an_explicit_group_by_schema_is_kept(tmp_path: Path) -> None:
    project = erdify.load_project(_project(tmp_path), strict=True)
    assert entity_groups(project.entities, "schema") == dict.fromkeys(KEYS, "analytics")


def test_a_layout_and_its_svgs_fit_every_developers_schema(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ours, theirs = tmp_path / "ours", tmp_path / "theirs"
    studio = 'export_dir = "erd"\n'
    manifest = _project(ours, "analytics", studio)
    assert main(["place", "--auto", str(manifest)]) == 0
    assert main(["export", str(manifest)]) == 0
    shutil.copytree(ours, theirs)
    other = _project(theirs, "dbt_jane", studio)

    assert main(["check", str(other)]) == 0, capsys.readouterr().err
    shutil.rmtree(theirs / "erd")
    assert main(["export", str(other)]) == 0
    svgs = {p.relative_to(ours): p.read_bytes() for p in (ours / "erd").rglob("*.svg")}
    assert svgs
    assert {p.relative_to(theirs): p.read_bytes() for p in (theirs / "erd").rglob("*.svg")} == svgs


def test_box_titles_are_erdifys_entity_names(tmp_path: Path) -> None:
    manifest = _project(tmp_path)
    assert main(["place", "--auto", str(manifest)]) == 0
    boxes = build_studio(*_load(manifest), shown_path="erdify-layout.json")["boxes"]
    assert {box["title"] for box in boxes.values()} == KEYS


# --- unreadable manifests -----------------------------------------------------------


@pytest.fixture
def built_frontend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    monkeypatch.setattr(_server, "STATIC_DIR", static)


@pytest.mark.usefixtures("built_frontend")
@pytest.mark.parametrize("content", ["{}", "", '{"metadata": '], ids=["other", "empty", "cut"])
@pytest.mark.parametrize(
    "command", [["check"], ["place", "--auto"], ["export"], ["open", "--no-browser"]]
)
def test_a_json_file_that_is_no_manifest_exits_2_with_one_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], command: list[str], content: str
) -> None:
    bad = tmp_path / "bad.JSON"
    bad.write_text(content)
    assert main([*command, str(bad)]) == 2
    (line,) = capsys.readouterr().err.splitlines()
    assert line.startswith("erdify-studio: error: ")
    assert "bad.JSON is not a dbt manifest" in line


def test_a_manifest_that_becomes_unreadable_keeps_the_last_good_state(tmp_path: Path) -> None:
    manifest = _project(tmp_path)
    server = _server.start_server(lambda: _load(manifest), display=str, min_interval=3600)
    try:
        good = server.snapshot()
        manifest.write_text('{"metadata": ')
        server.refresh()
        broken = server.snapshot()
        assert broken.error is not None
        assert "manifest.json is not a dbt manifest" in broken.error
        assert (broken.project, broken.fingerprint) == (good.project, good.fingerprint)
        manifest.write_text(_manifest("analytics"))
        server.refresh()
        assert server.snapshot().error is None
    finally:
        server.server_close()


def _bug(*args: object, **kwargs: object) -> None:
    raise ValueError("boom")


@pytest.mark.parametrize(
    "target", ["erdify.load_project", "erdify_studio.cli.check_project"], ids=["erdify", "studio"]
)
def test_another_value_error_is_still_an_internal_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    target: str,
) -> None:
    """Only a ``.json`` input has a documented ``ValueError``; the rest are bugs."""
    manifest = _project(tmp_path)
    monkeypatch.setattr(target, _bug)
    path = tmp_path if target == "erdify.load_project" else manifest
    assert main(["check", str(path)]) == 2
    err = capsys.readouterr().err
    assert "Traceback" in err
    assert "internal error" in err
