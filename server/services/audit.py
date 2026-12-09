from datetime import datetime, timedelta, timezone

from fastapi import Request
from sqlalchemy import delete
from sqlalchemy.orm import Session

from core.config import settings
from models import AuditLog, User


def client_ip(request: Request) -> str:
    if settings.trust_proxy:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def record(
    db: Session,
    request: Request,
    user: User | None,
    action: str,
    target_type: str | None = None,
    target_id: int | None = None,
    detail: dict | None = None,
) -> None:
    """Append an audit event (and commit it). Never put entry text or secrets in `detail`."""
    db.add(
        AuditLog(
            actor_id=user.id if user else None,
            agent_id=getattr(request.state, "agent_id", None),
            action=action,
            target_type=target_type,
            target_id=target_id,
            ip=client_ip(request),
            detail=detail or {},
        )
    )
    db.commit()


def purge_old(db: Session) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.audit_retention_days)
    db.execute(delete(AuditLog).where(AuditLog.ts < cutoff))
    db.commit()
