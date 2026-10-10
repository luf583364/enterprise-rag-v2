"""Deployment-owned destination checks; a model form cannot grant network access."""

from __future__ import annotations

import ipaddress
from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.network_policy.errors import EgressPolicyDenied


class DestinationDenied(EgressPolicyDenied, ValueError):
    """Preserve validation compatibility and forbid provider fallback on denial."""

    def __init__(self) -> None:
        super().__init__("egress_destination_denied")


def parse_target(url: str):
    try:
        parts = urlsplit(url)
        if (
            parts.scheme not in {"https", "http"}
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or "#" in url
            or parts.port == 0
            or "\\" in url
            or any(ord(char) < 33 or ord(char) == 127 for char in url)
        ):
            raise DestinationDenied()
        host = parts.hostname.encode("idna").decode("ascii").lower()
        port = parts.port or (443 if parts.scheme == "https" else 80)
        path = unquote(parts.path or "/", errors="strict")
        if (
            host.endswith(".")
            or "%" in host
            or "%" in path
            or "\\" in path
            or any(segment in {".", ".."} for segment in path.split("/"))
            or any(ord(char) < 32 or ord(char) == 127 for char in path)
        ):
            raise DestinationDenied()
        return parts, (parts.scheme, host, port), path
    except (ValueError, UnicodeError):
        raise DestinationDenied() from None


class DestinationPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    destination_id: str = Field(min_length=1, max_length=128)
    destination_revision: int = Field(ge=1)
    display_name: str = Field(min_length=1, max_length=120)
    network_mode: Literal["intranet", "connected"]
    base_url: str = Field(min_length=1, max_length=2048)
    allowed_ip_ranges: tuple[str, ...] = Field(default=(), max_length=32)

    @field_validator("base_url")
    @classmethod
    def valid_base_url(cls, value: str) -> str:
        parts, _, _ = parse_target(value)
        if "?" in value:
            raise ValueError("destination base URL cannot contain a query")
        return value.rstrip("/")

    @field_validator("allowed_ip_ranges")
    @classmethod
    def valid_ip_ranges(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        for value in values:
            ipaddress.ip_network(value, strict=False)
        return values

    def check_url(self, url: str) -> tuple[str, int]:
        _, origin, path = parse_target(url)
        _, approved_origin, prefix = parse_target(self.base_url)
        prefix = prefix.rstrip("/")
        if (
            origin != approved_origin
            or (self.network_mode == "connected" and origin[0] != "https")
            or (prefix and path != prefix and not path.startswith(prefix + "/"))
        ):
            raise DestinationDenied()
        return origin[1], origin[2]

    def check_ip(self, value: str) -> None:
        try:
            if "%" in value:
                raise ValueError()
            address = ipaddress.ip_address(value)
        except ValueError:
            raise DestinationDenied() from None
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        # Platform metadata and non-unicast ranges never become destinations.
        if (
            address.is_link_local
            or address.is_multicast
            or address.is_unspecified
            or (address.is_reserved and not address.is_loopback)
            or str(address) in {"100.100.100.200", "168.63.129.16", "fd00:ec2::254"}
        ):
            raise DestinationDenied()
        if address.is_loopback:
            # A local Ollama endpoint needs an explicit port and exact host
            # address approval; a broad private/loopback CIDR never grants it.
            if (
                self.network_mode != "intranet"
                or urlsplit(self.base_url).port is None
                or not any(
                    network.prefixlen == address.max_prefixlen and address in network
                    for network in (
                        ipaddress.ip_network(value, strict=False)
                        for value in self.allowed_ip_ranges
                    )
                )
            ):
                raise DestinationDenied()
        if self.network_mode == "connected":
            if not address.is_global:
                raise DestinationDenied()
        elif not self.allowed_ip_ranges or not any(
            address in ipaddress.ip_network(network, strict=False)
            for network in self.allowed_ip_ranges
        ):
            raise DestinationDenied()
