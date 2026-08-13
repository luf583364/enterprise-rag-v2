from __future__ import annotations

from pathlib import Path

import yaml

from app.core.config import FeatureFlags, Settings
from app.domain.ingestion.parsers.xlsx_parser import XlsxParser
from app.infrastructure.ocr.factory import build_parser_router
from app.tests._configuration_surface_fixtures import (
    environment_surfaces,
    local_application_config,
    local_environment_text,
)


_FLAG_ENV = "FF_V2_ENHANCED_XLSX_NORMALIZATION"
_FLAG_FIELD = "enhanced_xlsx_normalization"


def test_enhanced_xlsx_flag_defaults_off_and_wires_real_parser_boundary(monkeypatch) -> None:
    monkeypatch.delenv(_FLAG_ENV, raising=False)
    assert FeatureFlags(_env_file=None).enhanced_xlsx_normalization is False

    monkeypatch.setenv(_FLAG_ENV, "false")
    legacy = build_parser_router(Settings(_env_file=None)).select(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "source.xlsx",
    )
    assert isinstance(legacy, XlsxParser)
    assert legacy._enhanced_normalization is False

    monkeypatch.setenv(_FLAG_ENV, "true")
    enhanced = build_parser_router(Settings(_env_file=None)).select(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "source.xlsx",
    )
    assert isinstance(enhanced, XlsxParser)
    assert enhanced._enhanced_normalization is True


def test_enhanced_xlsx_flag_and_all_flag_names_are_synchronized() -> None:
    root = Path(__file__).resolve().parents[4]
    example = _env_flags((root / ".env.example").read_text(encoding="utf-8"))
    runtime_text = local_environment_text(root)
    runtime = _env_flags(runtime_text) if runtime_text is not None else None
    local_config = local_application_config(root)
    local_yaml = local_config["feature_flags"] if local_config is not None else None
    example_yaml = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )["feature_flags"]
    expected = {f"FF_V2_{name.upper()}" for name in FeatureFlags.model_fields}

    assert set(example) == expected
    assert set(example_yaml) == set(FeatureFlags.model_fields)
    assert example[_FLAG_ENV] == "false"
    assert example_yaml[_FLAG_FIELD] is False
    if runtime is not None:
        assert set(runtime) == expected
        assert runtime[_FLAG_ENV] == "true"
    if local_yaml is not None:
        assert set(local_yaml) == set(FeatureFlags.model_fields)
        assert local_yaml[_FLAG_FIELD] is True


def test_enhanced_xlsx_switch_has_immediate_chinese_control_comment() -> None:
    root = Path(__file__).resolve().parents[4]
    for path in environment_surfaces(root):
        lines = path.read_text(encoding="utf-8").splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith(f"{_FLAG_ENV}="))
        comment = lines[index - 1]
        assert comment.startswith("#")
        assert "依赖" in comment
        assert "客户数据" in comment
        assert "关闭" in comment


def _env_flags(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("FF_V2_") and "=" in line:
            key, value = line.split("=", 1)
            result[key] = value.strip().lower()
    return result
