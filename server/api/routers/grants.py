from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ...services.audit import record
from ...services.broker import daemons
from ...services.chat import grant_active
from ...core.config import settings
from ...core.db import get_db
from ..deps import current_user, human_user
from ...models import Grant, User, utcnow
from ...schemas import GrantIn, GrantOut, ReceivedGrant, UserBrief

router = APIRouter(prefix="/grants", tags=["grants"])


@router.post("", response_model=GrantOut, status_code=status.HTTP_201_CREATED)
def create_grant(
    body: GrantIn, request: Request, db: Session = Depends(get_db), user: User = Depends(human_user)
):
    """Let teammates' agents ask questions answered from one of YOUR local sessions."""
    if body.grantee_id is not None:
        if body.grantee_id == user.id or not db.get(User, body.grantee_id):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown grantee")
    hours = min(body.hours, settings.grant_max_hours)
    g = Grant(
        owner_id=user.id, grantee_id=body.grantee_id, repo=body.repo or None, session_id=body.session_id,
        session_title=body.session_title, max_questions=body.max_questions,
        expires_at=utcnow() + timedelta(hours=hours),
    )
    db.add(g)
    db.commit()
    record(db, request, user, "grant.create", "grant", g.id,
           {"grantee": body.grantee_id or "anyone", "repo": g.repo, "hours": hours, "max_questions": g.max_questions})
    return g


@router.get("", response_model=list[GrantOut])
def my_grants(db: Session = Depends(get_db), user: User = Depends(human_user)):
    """Grants I have given."""
    return db.scalars(select(Grant).where(Grant.owner_id == user.id).order_by(Grant.id.desc())).all()


@router.delete("/{grant_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_grant(grant_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(human_user)):
    g = db.get(Grant, grant_id)
    if not g or g.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Grant not found")
    if g.revoked_at is None:
        g.revoked_at = utcnow()
        db.commit()
        record(db, request, user, "grant.revoke", "grant", g.id)


@router.get("/received", response_model=list[ReceivedGrant])
def received(
    repo: str | None = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """Who can I ask? One row per teammate. Never exposes the session behind the grant."""
    rows = db.scalars(
        select(Grant).where(
            Grant.owner_id != user.id,
            or_(Grant.grantee_id == user.id, Grant.grantee_id.is_(None)),
        )
    ).all()
    best: dict[int, Grant] = {}
    for g in rows:
        if not grant_active(g) or (repo and g.repo not in (None, repo)):
            continue
        if g.owner_id not in best or g.expires_at > best[g.owner_id].expires_at:
            best[g.owner_id] = g
    out = []
    for g in best.values():
        owner = db.get(User, g.owner_id)
        out.append(ReceivedGrant(
            owner=UserBrief(id=owner.id, name=owner.name), repo=g.repo, expires_at=g.expires_at,
            questions_left=g.max_questions - g.used_questions,
            daemon_online=daemons.online(owner.id, settings.daemon_online_seconds),
        ))
    return out
