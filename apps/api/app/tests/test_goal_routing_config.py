from pathlib import Path

import yaml

from app.core.config import FeatureFlags

_FLAGS = {
    "FF_V2_GOAL_ROUTING_V1": "goal_routing_v1",
    "FF_V2_AUTHORIZED_SCOPE_GRANT": "authorized_scope_grant",
    "FF_V2_DYNAMIC_KB_SCOPE_CATALOG": "dynamic_kb_scope_catalog",
    "FF_V2_PENDING_ROUTE_STATE": "pending_route_state",
    "FF_V2_ROUTE_PLAN_SHADOW": "route_plan_shadow",
    "FF_V2_ROUTE_PLAN_V1": "route_plan_v1",
}


def test_query_routing_flags_default_off(monkeypatch) -> None:
    for env_name in _FLAGS:
        monkeypatch.delenv(env_name, raising=False)

    flags = FeatureFlags(_env_file=None)

    assert flags.goal_routing_v1 is False
    assert flags.authorized_scope_grant is False
    assert flags.dynamic_kb_scope_catalog is False
    assert flags.pending_route_state is False
    assert flags.route_plan_shadow is False
    assert flags.route_plan_v1 is False


def test_query_routing_flags_are_on_locally_and_safe_in_every_mirror() -> None:
    root = Path(__file__).resolve().parents[4]
    runtime = _env_flags(root / ".env")
    example = _env_flags(root / ".env.example")
    local_yaml = yaml.safe_load(
        (root / "apps/api/config/application.local.yaml").read_text(encoding="utf-8")
    )["feature_flags"]
    example_yaml = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )["feature_flags"]

    for env_name, field_name in _FLAGS.items():
        assert runtime[env_name] == "true"
        assert example[env_name] == "false"
        assert local_yaml[field_name] is True
        assert example_yaml[field_name] is False
        for path in (root / ".env", root / ".env.example"):
            lines = path.read_text(encoding="utf-8").splitlines()
            index = next(i for i, line in enumerate(lines) if line.startswith(f"{env_name}="))
            comment = lines[index - 1]
            assert comment.startswith("#")
            assert "关闭" in comment
            assert "客户" in comment or "数据" in comment


def _env_flags(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line.startswith("FF_V2_") and "=" in line:
            key, value = line.split("=", 1)
            values[key] = value.strip().lower()
    return values
