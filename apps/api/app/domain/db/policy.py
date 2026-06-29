"""Access policy for governed DB queries."""

from __future__ import annotations

from app.domain.db.catalog import QueryCatalogItem


class QueryPolicyError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def enforce_query_policy(item: QueryCatalogItem, *, role: str) -> None:
    if item.roles and role not in item.roles:
        raise QueryPolicyError("access_denied", f"role {role!r} cannot execute {item.id}")
