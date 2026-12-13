from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import and_, cast, exists, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from api.deps import current_user, human_user
from api.routers.audit import to_out
from core.config import settings
from core.db import get_db
from core.ratelimit import enforce
from models import AuditLog, Entry, EntryShare, Group, GroupMember, User
from schemas import AuditOut, EntryIn, EntryOut, LookupHit, SharesIn, SharesOut, VisibilityIn
from services.audit import record
from services.lookup import keywords, rank
from services.secret_scan import find_secrets

router = APIRouter(prefix="/entries", tags=["entries"])


def visible_to(user: User):
    """SQL filter: entries this user may read."""
    my_groups = select(GroupMember.group_id).where(GroupMember.user_id == user.id)
    shared_ids = select(EntryShare.entry_id).where(
        or_(EntryShare.user_id == user.id, EntryShare.group_id.in_(my_groups))
    )
    return or_(
        Entry.author_id == user.id,
        Entry.visibility == "team",
        and_(Entry.visibility == "shared", Entry.id.in_(shared_ids)),
    )


def has_tag(tag: str, dialect: str):
    """SQL filter: entries whose tags include exactly `tag` (no wildcards, case-sensitive)."""
    if dialect == "postgresql":
        # tags::jsonb @> '["<tag>"]', with the array sent as a bound JSON value
        return cast(Entry.tags, JSONB).contains([tag])
    if dialect == "sqlite":
        values = func.json_each(Entry.tags).table_valued("value")
        return exists(select(1).select_from(values).where(values.c.value == tag))
    raise NotImplementedError(f"Tag filtering is not implemented for the {dialect} database")


def get_visible_entry(db: Session, user: User, entry_id: int) -> Entry:
    entry = db.scalar(select(Entry).where(Entry.id == entry_id, visible_to(user)))
    if not entry:  # 404 for hidden entries too, so existence doesn't leak
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entry not found")
    return entry


def apply_shares(db: Session, entry: Entry, shares: SharesIn) -> None:
    for uid in shares.user_ids:
        if not db.get(User, uid):
            raise HTTPException(getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422), f"Unknown user {uid}")
    for gid in shares.group_ids:
        if not db.get(Group, gid):
            raise HTTPException(getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422), f"Unknown group {gid}")
    entry.shares.clear()
    entry.shares.extend(
        [EntryShare(user_id=uid) for uid in set(shares.user_ids)]
        + [EntryShare(group_id=gid) for gid in set(shares.group_ids)]
    )


@router.post("", response_model=EntryOut, status_code=status.HTTP_201_CREATED)
def publish(
    request: Request, body: EntryIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    enforce(f"publish:{user.id}", settings.publish_per_hour, 3600)
    findings = find_secrets(body.title, body.summary, body.decision, *body.files)
    if findings:
        record(db, request, user, "entry.secret_blocked", detail={"kinds": findings})
        raise HTTPException(
            getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422),
            f"Possible secrets detected ({', '.join(findings)}). Remove them and retry.",
        )
    entry = Entry(
        author_id=user.id,
        title=body.title,
        summary=body.summary,
        decision=body.decision,
        repo=body.repo,
        files=body.files,
        tags=body.tags,
        visibility=body.visibility,
    )
    if body.visibility == "shared":
        apply_shares(db, entry, body.shares)
    db.add(entry)
    db.commit()
    record(db, request, user, "entry.publish", "entry", entry.id, {"visibility": entry.visibility})
    return entry


@router.get("", response_model=list[EntryOut])
def search(
    request: Request,
    q: str | None = None,
    repo: str | None = None,
    tag: str | None = None,
    author_id: int | None = None,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    stmt = select(Entry).where(visible_to(user))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            or_(Entry.title.ilike(like), Entry.summary.ilike(like), Entry.decision.ilike(like))
        )
    if repo:
        stmt = stmt.where(Entry.repo == repo)
    if author_id:
        stmt = stmt.where(Entry.author_id == author_id)
    if tag:
        stmt = stmt.where(has_tag(tag, db.get_bind().dialect.name))
    stmt = stmt.order_by(Entry.created_at.desc(), Entry.id.desc())
    rows = db.scalars(stmt.limit(limit).offset(offset)).all()
    # The search text itself is deliberately not logged.
    record(
        db, request, user, "entry.search",
        detail={"results": len(rows), "has_query": bool(q), "repo": repo, "tag": tag, "author_id": author_id},
    )
    return rows


@router.get("/lookup", response_model=list[LookupHit])
def lookup(
    request: Request,
    q: str = Query(min_length=1, max_length=2000),
    repo: str | None = None,
    limit: int = Query(5, ge=1, le=20),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """Which entries I can see already answer this natural-language question? (asked before bothering a teammate)"""
    terms = keywords(q)
    hits = []
    if terms:
        stmt = select(Entry).where(visible_to(user))
        if repo:  # entries without a repo can still be relevant
            stmt = stmt.where(or_(Entry.repo == repo, Entry.repo.is_(None)))
        candidates = db.scalars(stmt.order_by(Entry.created_at.desc(), Entry.id.desc()).limit(500)).all()
        hits = rank(candidates, terms, limit)
    # Like search, the question text is deliberately not logged.
    record(db, request, user, "entry.lookup", detail={"hits": len(hits), "keywords": len(terms), "repo": repo})
    return [LookupHit(entry=h.entry, score=h.score, matched=h.matched) for h in hits]


@router.get("/{entry_id}", response_model=EntryOut)
def read(
    entry_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    entry = get_visible_entry(db, user, entry_id)
    if entry.author_id != user.id:  # authors reading their own entries is noise
        record(db, request, user, "entry.read", "entry", entry.id)
    return entry


@router.get("/{entry_id}/audit", response_model=list[AuditOut])
def entry_audit(
    entry_id: int,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(human_user),
):
    """Who read or changed this entry. Visible to its author only."""
    entry = get_visible_entry(db, user, entry_id)
    if entry.author_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the author can see this")
    rows = db.scalars(
        select(AuditLog)
        .where(AuditLog.target_type == "entry", AuditLog.target_id == entry_id)
        .order_by(AuditLog.id.desc())
        .limit(limit)
    ).all()
    return to_out(db, rows)


@router.delete("/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete(
    entry_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(human_user)
):
    entry = get_visible_entry(db, user, entry_id)
    if entry.author_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the author can delete")
    db.delete(entry)
    db.commit()
    record(db, request, user, "entry.delete", "entry", entry_id)


@router.get("/{entry_id}/shares", response_model=SharesOut)
def get_shares(entry_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    entry = get_visible_entry(db, user, entry_id)
    if entry.author_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the author can see shares")
    return SharesOut(
        user_ids=[s.user_id for s in entry.shares if s.user_id],
        group_ids=[s.group_id for s in entry.shares if s.group_id],
    )


@router.put("/{entry_id}/shares", response_model=SharesOut)
def set_shares(
    entry_id: int,
    body: SharesIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    entry = get_visible_entry(db, user, entry_id)
    if entry.author_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the author can change sharing")
    apply_shares(db, entry, body)
    entry.visibility = "shared"
    db.commit()
    record(
        db, request, user, "entry.visibility", "entry", entry_id,
        {"to": "shared", "users": len(body.user_ids), "groups": len(body.group_ids)},
    )
    return body


@router.patch("/{entry_id}/visibility", response_model=EntryOut)
def set_visibility(
    entry_id: int,
    body: VisibilityIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    entry = get_visible_entry(db, user, entry_id)
    if entry.author_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the author can change visibility")
    before = entry.visibility
    shares = body.shares if body.visibility == "shared" else SharesIn()
    apply_shares(db, entry, shares)
    entry.visibility = body.visibility
    db.commit()
    record(
        db, request, user, "entry.visibility", "entry", entry_id,
        {"from": before, "to": body.visibility, "users": len(shares.user_ids), "groups": len(shares.group_ids)},
    )
    return entry
