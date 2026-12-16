"""dbt manifests (erdify 1.10): layouts that don't depend on a developer's schema."""

import json
import shutil
from pathlib import Path
from typing import Any

import erdify
import pytest

from erdify_studio import DEFAULT_GROUP, entity_groups, entity_keys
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
