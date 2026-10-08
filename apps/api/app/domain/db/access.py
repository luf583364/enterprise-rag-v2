"""Server-owned current authorization check for one registered DB query."""

from typing import Protocol


def supports_governed_database_execution(driver: str) -> bool:
    """Only adapters with verified catalog/read-only/time/byte guards may execute."""
    return driver == "oracle+oracledb"


class DatabaseQueryAccess(Protocol):
    def require_current(
        self,
        *,
        query_id: str,
        db_slot: str,
        role: str,
        request_id: str,
        catalog_fingerprint: str,
    ) -> None: ...
