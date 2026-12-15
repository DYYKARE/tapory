"""Shared logic for agent-to-agent conversations."""

from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from core.config import settings
from models import Conversation, Grant, Message, User, utcnow
from schemas import ConversationOut, MessageOut, UserBrief

from .broker import broker, daemons, work


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)  # SQLite returns naive UTC


def grant_valid(g: Grant) -> bool:
    """Not revoked, not expired. Required to answer as well as to ask: once access ends, open questions are withdrawn."""
    return g.revoked_at is None and _aware(g.expires_at) > utcnow()


def grant_active(g: Grant) -> bool:
    """Valid AND budget left: required to ask a NEW question."""
    return grant_valid(g) and g.used_questions < g.max_questions


def find_grant(db: Session, owner_id: int, asker_id: int, repo: str | None) -> Grant | None:
    """Most specific active grant `owner` gave `asker` (or everyone) for `repo`."""
    rows = db.scalars(
        select(Grant).where(
            Grant.owner_id == owner_id,
            or_(Grant.grantee_id == asker_id, Grant.grantee_id.is_(None)),
            or_(Grant.repo == repo, Grant.repo.is_(None)),
        )
    ).all()
    rows = [g for g in rows if grant_active(g)]
    rows.sort(key=lambda g: ((g.grantee_id is not None) + (g.repo is not None), g.created_at), reverse=True)
    return rows[0] if rows else None


def get_conversation(db: Session, user: User, cid: int) -> Conversation:
    c = db.get(Conversation, cid)
    if not c or user.id not in (c.asker_id, c.target_id):  # 404 either way: no existence leak
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return c


def visible_messages(c: Conversation, user: User) -> list[Message]:
    if user.id == c.target_id:
        return list(c.messages)
    # The asker never sees drafts or rejected answers, only what a human let through.
    return [m for m in c.messages if m.role == "question" or m.status == "delivered"]


def next_seq(c: Conversation) -> int:
    return (c.messages[-1].seq + 1) if c.messages else 1


def add_message(db: Session, c: Conversation, **kw) -> Message:
    m = Message(conversation_id=c.id, seq=next_seq(c), **kw)
    c.messages.append(m)
    c.updated_at = utcnow()
    return m


def message_out(db: Session, m: Message, viewer: User, c: Conversation) -> MessageOut:
    approver = db.get(User, m.approved_by) if m.approved_by else None
    is_target = viewer.id == c.target_id
    return MessageOut(
        id=m.id, seq=m.seq, role=m.role, content=m.content, status=m.status, in_reply_to=m.in_reply_to,
        edited=m.edited, warnings=m.warnings if is_target else [], sources=m.sources,
        note=m.note, answered_by=UserBrief(id=approver.id, name=approver.name) if approver else None,
        created_at=m.created_at,
    )


def pending_count(c: Conversation) -> int:
    return sum(1 for m in c.messages if m.role == "answer" and m.status == "pending_approval")


def conversation_out(db: Session, c: Conversation, viewer: User) -> ConversationOut:
    vis = visible_messages(c, viewer)
    return ConversationOut(
        id=c.id, title=c.title, repo=c.repo, status=c.status,
        asker=UserBrief(id=c.asker.id, name=c.asker.name),
        target=UserBrief(id=c.target.id, name=c.target.name),
        my_role="target" if viewer.id == c.target_id else "asker",
        pending_approvals=pending_count(c) if viewer.id == c.target_id else 0,
        working_count=len(work.active(c.id)) if c.status == "open" else 0,
        last_message=(vis[-1].content[:140] if vis else None),
        daemon_online=daemons.online(c.target_id, settings.daemon_online_seconds),
        created_at=c.created_at, updated_at=c.updated_at,
    )


def unanswered_questions(c: Conversation) -> list[Message]:
    """Questions no answer (draft, delivered or rejected) or system notice refers to yet, oldest first."""
    answered = {m.in_reply_to for m in c.messages if m.role in ("answer", "system")}
    return [m for m in c.messages if m.role == "question" and m.id not in answered]


def withdraw_open(db: Session, c: Conversation) -> bool:
    """Access ended: withdraw drafts awaiting approval and unanswered questions, and tell the asker only that."""
    drafts = [m for m in c.messages if m.role == "answer" and m.status == "pending_approval"]
    qids = [m.id for m in unanswered_questions(c)] + [m.in_reply_to for m in drafts]
    for m in drafts:
        m.status = "withdrawn"
        m.decided_at = utcnow()
    for qid in qids:
        add_message(db, c, role="system", in_reply_to=qid,
                    content=f"{c.target.name}'s shared access ended before this question was answered.")
    return bool(qids)


def notify(c: Conversation, event_type: str, recipients: set[int] | None = None, message: Message | None = None) -> None:
    ev: dict = {"type": event_type, "conversation_id": c.id}
    if message is not None:
        ev["message_id"] = message.id
    broker.publish(recipients if recipients is not None else {c.asker_id, c.target_id}, ev)
