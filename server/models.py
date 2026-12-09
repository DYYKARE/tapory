from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str | None] = mapped_column(String(255), default=None)
    # developer (default) | admin | super_admin. See roles.py.
    role: Mapped[str] = mapped_column(String(20), default="developer", server_default="developer")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    @property
    def is_admin(self) -> bool:
        return self.role in ("admin", "super_admin")


class Group(Base):
    __tablename__ = "groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)


class GroupMember(Base):
    __tablename__ = "group_members"
    __table_args__ = (UniqueConstraint("group_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))


class Entry(Base):
    """A published session summary / knowledge entry."""

    __tablename__ = "entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str] = mapped_column(Text)
    decision: Mapped[str | None] = mapped_column(Text, default=None)
    repo: Mapped[str | None] = mapped_column(String(200), default=None, index=True)
    files: Mapped[list] = mapped_column(JSON, default=list)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    # private: author only | team: every user on this instance | shared: explicit shares
    visibility: Mapped[str] = mapped_column(String(10), default="private")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    author: Mapped[User] = relationship()
    shares: Mapped[list["EntryShare"]] = relationship(
        cascade="all, delete-orphan", back_populates="entry"
    )


class EntryShare(Base):
    __tablename__ = "entry_shares"

    id: Mapped[int] = mapped_column(primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("entries.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"))

    entry: Mapped[Entry] = relationship(back_populates="shares")


class Agent(Base):
    """An agent a user registers; its daemon authenticates with a token (phase 2)."""

    __tablename__ = "agents"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    repos: Mapped[list] = mapped_column(JSON, default=list)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLog(Base):
    """Who did what, and when. Metadata only: never entry text or search queries.

    actor_id / agent_id are plain integers (no foreign keys) so the log outlives deletions.
    """

    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_target", "target_type", "target_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    actor_id: Mapped[int | None] = mapped_column(index=True, default=None)
    agent_id: Mapped[int | None] = mapped_column(default=None)  # set when an agent token was used
    action: Mapped[str] = mapped_column(String(40), index=True)
    target_type: Mapped[str | None] = mapped_column(String(20), default=None)
    target_id: Mapped[int | None] = mapped_column(default=None)
    ip: Mapped[str | None] = mapped_column(String(64), default=None)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


class Grant(Base):
    """The owner lets teammates' agents ask questions answered from ONE local session.

    The server never learns the session's content, only its id (to tell the owner's daemon
    which session to fork). Only humans can create or revoke grants.
    """

    __tablename__ = "grants"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    grantee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), default=None)  # None = any teammate
    repo: Mapped[str | None] = mapped_column(String(200), default=None)  # None = any repo
    session_id: Mapped[str] = mapped_column(String(64))
    session_title: Mapped[str | None] = mapped_column(String(200), default=None)  # owner's own label
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    max_questions: Mapped[int] = mapped_column(default=20)
    used_questions: Mapped[int] = mapped_column(default=0)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Conversation(Base):
    """A thread in which one developer's agent asks another's agent several questions."""

    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    asker_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    target_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    grant_id: Mapped[int] = mapped_column(ForeignKey("grants.id"))
    repo: Mapped[str | None] = mapped_column(String(200), default=None)
    title: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | closed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    asker: Mapped[User] = relationship(foreign_keys=[asker_id])
    target: Mapped[User] = relationship(foreign_keys=[target_id])
    messages: Mapped[list["Message"]] = relationship(
        cascade="all, delete-orphan", order_by="Message.seq", back_populates="conversation"
    )


class Message(Base):
    """question (from the asker's agent) | answer (drafted by the target's agent, approved by
    the target human) | system (e.g. "declined").

    An answer starts as `pending_approval`, visible only to the target. It reaches the asker
    only once a human approves it (`delivered`).
    """

    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column()
    role: Mapped[str] = mapped_column(String(10))
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="delivered")  # delivered | pending_approval | rejected
    in_reply_to: Mapped[int | None] = mapped_column(default=None)
    author_agent_id: Mapped[int | None] = mapped_column(default=None)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), default=None)
    edited: Mapped[bool] = mapped_column(default=False)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    sources: Mapped[list] = mapped_column(JSON, default=list)
    note: Mapped[str | None] = mapped_column(Text, default=None)  # rejection reason shown to the asker
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")
