"""Print proposed public registration entries without modifying either service."""

import argparse
import json
from pathlib import Path

from app.infrastructure.db.material_provider import MaterialsClient, ProviderConfig


def registration(path: Path) -> list[dict]:
    config = ProviderConfig.model_validate_json(path.read_bytes(), strict=True)
    subjects = {(c.actor_id, c.workspace) for c in config.clients}
    if not path.is_absolute() or not subjects or len(subjects) != len(config.clients):
        raise ValueError("unique material clients and an absolute configuration path required")
    return [MaterialsClient(binding, config).public_grant for binding in config.clients]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    try:
        grants = registration(parser.parse_args().config)
    except (OSError, ValueError, TypeError):
        parser.error("请检查选材授权配置、客户端证书和签名密钥")
    print(json.dumps(grants, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
