"""Loopback mTLS client for the independent read-only materials v1 API."""

import hashlib
import json
import ssl
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import Field, ValidationError

from app.domain.agent_run.material_lookup import (
    BASES,
    PROPERTIES,
    CatalogVersion,
    Key,
    MaterialFailure,
    MaterialReceipt,
    MaterialScope,
    MaterialSelection,
)
from app.domain.query_routing.query_envelope import ContractModel, QueryEnvelope


class ClientBinding(ContractModel):
    actor_id: Key
    workspace: Literal["knowledge", "auto"]
    directory: Path
    bases: tuple[str, ...]
    fields: tuple[Key, ...]


class ProviderConfig(ContractModel):
    resource_id: Key
    data_profile_version: str
    clients: tuple[ClientBinding, ...]
    port: int = Field(default=8867, ge=1, le=65535)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json(data) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


class MaterialsClient:
    def __init__(self, binding: ClientBinding, config: ProviderConfig):
        path = binding.directory
        if (
            not path.is_absolute()
            or not binding.bases
            or not binding.fields
            or len(set(binding.fields)) != len(binding.fields)
            or len(set(binding.bases)) != len(binding.bases)
            or not set(binding.bases).issubset(BASES)
            or not set(binding.fields).issubset(PROPERTIES)
        ):
            raise ValueError("invalid materials binding")
        self.tls = ssl.create_default_context(cafile=str(path / "ca.pem"))
        self.tls.load_cert_chain(path / "client.pem", path / "client.key")
        cert = x509.load_pem_x509_certificate((path / "client.pem").read_bytes())
        key = serialization.load_pem_private_key((path / "signing.key").read_bytes(), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise ValueError("invalid signing key")
        self.signer = key
        self.endpoint = f"https://127.0.0.1:{config.port}"
        self.public_grant = dict(
            subject=binding.actor_id,
            workspace=binding.workspace,
            peer_sha256=cert.fingerprint(hashes.SHA256()).hex(),
            public_key=key.public_key().public_bytes_raw().hex(),
            fields=binding.fields,
            bases=binding.bases,
        )
        self.scope = MaterialScope(
            scope_ref=_sha(_json(self.public_grant)),
            bases=binding.bases,
            fields=binding.fields,
            resource_id=config.resource_id,
            binding_hash=_sha(_json(config.model_dump(mode="json"))),
        )

    async def catalog(self, request_id: str, trace_id: str) -> CatalogVersion:
        return await self._send(
            "GET", "/v1/materials/catalog", b"", request_id, trace_id, CatalogVersion
        )

    async def query(
        self, selection: MaterialSelection, request_id: str, trace_id: str
    ) -> MaterialReceipt:
        body = _json(selection.model_dump(mode="json", exclude_none=True))
        return await self._send(
            "POST", "/v1/materials/query", body, request_id, trace_id, MaterialReceipt
        )

    async def _send(self, method, path, body, request_id, trace_id, schema):
        now = datetime.now(UTC)
        issued = str(int(now.timestamp()))
        deadline = (now + timedelta(seconds=8)).isoformat()
        scope = self.scope.scope_ref
        signature = self.signer.sign(
            _json(
                [
                    "materials/v1",
                    scope,
                    issued,
                    method,
                    path,
                    request_id,
                    trace_id,
                    deadline,
                    _sha(body),
                ]
            )
        ).hex()
        headers = {
            "X-Request-ID": request_id,
            "X-Trace-ID": trace_id,
            "X-Deadline-At": deadline,
            "Authorization": f"Bearer {scope}.{issued}.{signature}",
            "Content-Type": "application/json",
            "Accept-Encoding": "identity",
        }
        try:
            async with httpx.AsyncClient(
                verify=self.tls, trust_env=False, follow_redirects=False, timeout=4
            ) as client:
                async with client.stream(
                    method, self.endpoint + path, content=body, headers=headers
                ) as resp:
                    if resp.status_code != 200:
                        code = {
                            401: "DENIED",
                            403: "DENIED",
                            409: "CHANGED",
                            422: "INVALID",
                            504: "TIMEOUT",
                        }
                        raise MaterialFailure(code.get(resp.status_code, "UNAVAILABLE"))
                    if resp.headers.get("content-type", "").split(";")[0] != "application/json":
                        raise MaterialFailure("INVALID", "evidence")
                    data = bytearray()
                    async for chunk in resp.aiter_raw():
                        if len(data) + len(chunk) > 512_000:
                            raise MaterialFailure("INVALID", "evidence")
                        data.extend(chunk)
                    return schema.model_validate_json(data, strict=True)
        except httpx.TimeoutException as exc:
            raise MaterialFailure("TIMEOUT") from exc
        except httpx.HTTPError as exc:
            raise MaterialFailure("UNAVAILABLE") from exc
        except ValidationError as exc:
            raise MaterialFailure("INVALID", "evidence") from exc


def connect_materials(path: Path | None, envelope: QueryEnvelope) -> MaterialsClient:
    if not path or not path.is_absolute():
        raise MaterialFailure("UNAVAILABLE", "authorization")
    config = ProviderConfig.model_validate_json(path.read_bytes(), strict=True)
    matches = [
        row
        for row in config.clients
        if row.actor_id == envelope.actor_context.actor_id
        and row.workspace == envelope.workspace_preference
    ]
    if (
        config.data_profile_version != envelope.runtime_snapshot.data_profile_version
        or len(matches) != 1
    ):
        raise MaterialFailure("DENIED", "authorization")
    return MaterialsClient(matches[0], config)
