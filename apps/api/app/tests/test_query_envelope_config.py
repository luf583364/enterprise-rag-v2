from __future__ import annotations

from pathlib import Path

import yaml

from app.core.config import FeatureFlags

_FLAG_ENV = "FF_V2_QUERY_ENVELOPE_V1"
_FLAG_FIELD = "query_envelope_v1"


def test_query_envelope_flag_defaults_off(monkeypatch) -> None:
    monkeypatch.delenv(_FLAG_ENV, raising=False)

    assert FeatureFlags(_env_file=None).query_envelope_v1 is False


def test_query_envelope_flag_and_all_flag_names_are_synchronized() -> None:
    root = Path(__file__).resolve().parents[4]
    runtime = _env_flags(root / ".env")
    example = _env_flags(root / ".env.example")
    local_yaml = yaml.safe_load(
        (root / "apps/api/config/application.local.yaml").read_text(encoding="utf-8")
    )["feature_flags"]
    example_yaml = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )["feature_flags"]
    expected = {f"FF_V2_{name.upper()}" for name in FeatureFlags.model_fields}

    assert set(runtime) == expected
    assert set(example) == expected
    assert set(local_yaml) == set(FeatureFlags.model_fields)
    assert set(example_yaml) == set(FeatureFlags.model_fields)
    assert runtime[_FLAG_ENV] == "true"
    assert example[_FLAG_ENV] == "false"
    assert local_yaml[_FLAG_FIELD] is True
    assert example_yaml[_FLAG_FIELD] is False


def test_query_envelope_switch_has_immediate_chinese_control_comment() -> None:
    root = Path(__file__).resolve().parents[4]

    for path in (root / ".env", root / ".env.example"):
        lines = path.read_text(encoding="utf-8").splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith(f"{_FLAG_ENV}="))
        comment = lines[index - 1]

        assert comment.startswith("#")
        assert any("\u4e00" <= char <= "\u9fff" for char in comment)
        assert "依赖" in comment
        assert "客户数据" in comment
        assert "关闭" in comment


def _env_flags(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line.startswith("FF_V2_") and "=" in line:
            key, value = line.split("=", 1)
            result[key] = value.strip().lower()
    return result
