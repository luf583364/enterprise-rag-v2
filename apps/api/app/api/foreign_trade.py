"""Admin-only delivery of precomputed local trade observations; no live queries."""

from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response

from app.api.auth import get_identity_service, require_authenticated, require_session_capability
from app.application.access.effective_capability_service import (
    AuthorizationContext,
    CapabilityDenied,
)
from app.application.data_services.foreign_trade_snapshot import read_foreign_trade_snapshot
from app.application.access.identity_service import IdentityService
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.identity.models import IdentityPrincipal
from app.schemas.foreign_trade import ForeignTradeResponse

router = APIRouter(tags=["foreign-trade"])
trade_admin = require_session_capability("system.platform.manage")


@router.get(
    "/api/data/foreign-trade/snapshot",
    response_model=ForeignTradeResponse,
    dependencies=[Depends(require_flag("foreign_trade_dashboard_v1"))],
)
def snapshot(
    response: Response,
    actor: AuthorizationContext = Depends(trade_admin),
    principal: IdentityPrincipal = Depends(require_authenticated),
    settings: Settings = Depends(get_settings),
    identities: IdentityService = Depends(get_identity_service),
):
    request_id = str(uuid4())
    outcome, version = "failed", None
    try:
        if settings.foreign_trade_data_root is None:
            raise HTTPException(503, detail="foreign_trade_not_preprocessed")
        artifact = read_foreign_trade_snapshot(settings.foreign_trade_data_root)
        current = identities.authorization.resolve(principal)
        identities.authorization.require(current, "system.platform.manage")
        if current.authorization_revision != actor.authorization_revision:
            outcome = "denied"
            raise HTTPException(403, detail="foreign_trade_access_changed")
        version = artifact.snapshot_id
        outcome = "delivered"
        response.headers["Cache-Control"] = "no-store"
        return ForeignTradeResponse(request_id=request_id, trace_id=request_id, snapshot=artifact)
    except HTTPException:
        raise
    except CapabilityDenied:
        outcome = "denied"
        raise HTTPException(403, detail="foreign_trade_access_changed") from None
    except Exception:
        raise HTTPException(503, detail="foreign_trade_snapshot_unavailable") from None
    finally:
        try:
            # Direct store API intentionally fails closed; login's best-effort audit is unsuitable.
            identities.store.record_activity(
                user_id=actor.actor_id,
                username=actor.actor_username,
                action="foreign_trade.snapshot.read",
                module="foreign_trade",
                outcome=outcome,
                detail="",
                ip_address=None,
                now=datetime.now(UTC),
                metadata=dict(
                    request_id=request_id,
                    trace_id=request_id,
                    source_id="foreign_trade_local",
                    snapshot_id=version,
                    authorization_revision=actor.authorization_revision,
                ),
            )
        except Exception:
            raise HTTPException(503, detail="foreign_trade_audit_unavailable") from None
