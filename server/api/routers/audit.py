from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...core.db import get_db
from ..deps import admin_user, human_user
from ...models import AuditLog, User
from ...schemas import AuditOut, UserBrief

router = APIRouter(prefix="/audit", tags=["audit"])


def to_out(db: Session, rows: list[AuditLog]) -> list[AuditOut]:
    ids = {r.actor_id for r in rows if r.actor_id}
    names = {u.id: u.name for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    return [
        AuditOut(
            id=r.id,
            ts=r.ts,
            actor=UserBrief(id=r.actor_id, name=names.get(r.actor_id, "(deleted)")) if r.actor_id else None,
            agent_id=r.agent_id,
            action=r.action,
            target_type=r.target_type,
            target_id=r.target_id,
            ip=r.ip,
            detail=r.detail or {},
        )
        for r in rows
    ]


def _utc(dt: datetime | None) -> datetime | None:
    # SQLite stores naive UTC; normalise so comparisons work on every backend.
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt and dt.tzinfo else dt


@router.get("", response_model=list[AuditOut])
def all_events(
    actor_id: int | None = None,
    action: str | None = None,
    target_type: str | None = None,
    target_id: int | None = None,
    since: datetime | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(admin_user),
):
    """Instance-wide audit log. Admin only."""
    stmt = select(AuditLog)
    if actor_id:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if target_type:
        stmt = stmt.where(AuditLog.target_type == target_type)
    if target_id:
        stmt = stmt.where(AuditLog.target_id == target_id)
    if since:
        stmt = stmt.where(AuditLog.ts >= _utc(since))
    rows = db.scalars(stmt.order_by(AuditLog.id.desc()).limit(limit).offset(offset)).all()
    return to_out(db, rows)


@router.get("/me", response_model=list[AuditOut])
def my_events(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(human_user),
):
    """Everything done under your account, including by your agents."""
    rows = db.scalars(
        select(AuditLog)
        .where(AuditLog.actor_id == user.id)
        .order_by(AuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return to_out(db, rows)
