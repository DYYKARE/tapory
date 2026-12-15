import asyncio
import time
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from api.deps import current_user, human_user
from core.config import settings
from core.db import SessionLocal, get_db
from core.ratelimit import enforce
from models import Conversation, Grant, Message, User, utcnow
from schemas import (
    ApproveIn,
    ConversationDetail,
    ConversationIn,
    ConversationOut,
    DraftIn,
    QuestionIn,
    RejectIn,
    WorkingOut,
)
from services.audit import record
from services.broker import broker, work
from services.chat import (
    add_message,
    conversation_out,
    find_grant,
    get_conversation,
    grant_active,
    grant_valid,
    message_out,
    notify,
    unanswered_questions,
    visible_messages,
)
from services.secret_scan import find_secrets

router = APIRouter(prefix="/conversations", tags=["conversations"])
UNPROCESSABLE = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)


def _check_text(db: Session, request: Request, user: User, text: str, what: str) -> None:
    if len(text) > settings.max_message_chars:
        raise HTTPException(UNPROCESSABLE, f"{what} is too long (max {settings.max_message_chars} characters).")
    found = find_secrets(text)
    if found:
        record(db, request, user, "chat.secret_blocked", detail={"kinds": found, "what": what})
        raise HTTPException(UNPROCESSABLE, f"Possible secrets detected ({', '.join(found)}). Remove them and retry.")


def _detail(db: Session, c: Conversation, user: User) -> ConversationDetail:
    base = conversation_out(db, c, user)
    working = [WorkingOut(message_id=mid, since=datetime.fromtimestamp(ts, UTC)) for mid, ts in work.active(c.id)] if c.status == "open" else []
    return ConversationDetail(
        **base.model_dump(), messages=[message_out(db, m, user, c) for m in visible_messages(c, user)], working=working
    )


def _grant_for(db: Session, c: Conversation) -> Grant:
    return db.get(Grant, c.grant_id)


def _require_grant(db: Session, c: Conversation) -> None:
    g = _grant_for(db, c)
    if g is None or not grant_valid(g):
        raise HTTPException(status.HTTP_409_CONFLICT, "Shared access has ended (revoked or expired); nothing can be answered.")


@router.post("", response_model=ConversationDetail, status_code=status.HTTP_201_CREATED)
def start(
    body: ConversationIn, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    """Open a conversation: the first question to a teammate's agent."""
    enforce(f"chat-start:{user.id}", settings.chat_conversations_per_hour, 3600)
    target = db.get(User, body.target_id)
    if not target or target.id == user.id:
        raise HTTPException(UNPROCESSABLE, "Pick a teammate other than yourself.")
    grant = find_grant(db, target.id, user.id, body.repo)
    if not grant:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"{target.name} hasn't shared a session with you for this repo, or the access has expired.",
        )
    _check_text(db, request, user, body.question, "Question")
    c = Conversation(
        asker_id=user.id, target_id=target.id, grant_id=grant.id, repo=body.repo,
        title=(body.title or body.question)[:80].strip(),
    )
    db.add(c)
    db.flush()
    q = add_message(db, c, role="question", content=body.question, author_agent_id=getattr(request.state, "agent_id", None))
    grant.used_questions += 1
    db.commit()
    record(db, request, user, "chat.start", "conversation", c.id, {"target": target.id, "repo": c.repo})
    notify(c, "conversation", message=q)
    return _detail(db, c, user)


@router.get("", response_model=list[ConversationOut])
def list_mine(
    limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db), user: User = Depends(current_user)
):
    rows = db.scalars(
        select(Conversation)
        .where(or_(Conversation.asker_id == user.id, Conversation.target_id == user.id))
        .order_by(Conversation.updated_at.desc())
        .limit(limit)
    ).all()
    return [conversation_out(db, c, user) for c in rows]


@router.get("/{cid}", response_model=ConversationDetail)
def read(cid: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _detail(db, get_conversation(db, user, cid), user)


@router.post("/{cid}/questions", response_model=ConversationDetail, status_code=status.HTTP_201_CREATED)
def ask_more(
    cid: int, body: QuestionIn, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    """A follow-up question in the same conversation (asker only)."""
    c = get_conversation(db, user, cid)
    if user.id != c.asker_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the person who started the conversation can ask.")
    if c.status != "open":
        raise HTTPException(status.HTTP_409_CONFLICT, "This conversation is closed.")
    enforce(f"chat-msg:{user.id}", settings.chat_messages_per_hour, 3600)
    grant = _grant_for(db, c)
    if not grant_active(grant):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"{c.target.name}'s shared access has ended (expired, revoked or out of questions).")
    _check_text(db, request, user, body.content, "Question")
    q = add_message(db, c, role="question", content=body.content, author_agent_id=getattr(request.state, "agent_id", None))
    grant.used_questions += 1
    db.commit()
    record(db, request, user, "chat.question", "conversation", c.id)
    notify(c, "message", message=q)
    return _detail(db, c, user)


@router.post("/{cid}/drafts", response_model=ConversationDetail, status_code=status.HTTP_201_CREATED)
def submit_draft(
    cid: int, body: DraftIn, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    """The target's agent proposes an answer. Nothing reaches the asker until a human approves."""
    c = get_conversation(db, user, cid)
    if user.id != c.target_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the person being asked can answer.")
    if c.status != "open":
        raise HTTPException(status.HTTP_409_CONFLICT, "This conversation is closed.")
    _require_grant(db, c)
    if body.in_reply_to not in {m.id for m in unanswered_questions(c)}:
        raise HTTPException(status.HTTP_409_CONFLICT, "That question is not waiting for an answer.")
    if len(body.content) > settings.max_message_chars:
        raise HTTPException(UNPROCESSABLE, "Draft is too long.")
    m = add_message(
        db, c, role="answer", content=body.content, status="pending_approval", in_reply_to=body.in_reply_to,
        author_agent_id=getattr(request.state, "agent_id", None), warnings=find_secrets(body.content),
        sources=body.sources[:20],
    )
    db.commit()
    work.done(c.id, body.in_reply_to)
    record(db, request, user, "chat.draft", "conversation", c.id, {"warnings": len(m.warnings)})
    notify(c, "draft", recipients={c.target_id}, message=m)  # the asker is NOT told a draft exists...
    notify(c, "working", recipients={c.asker_id})            # ...only that the agent stopped working (no content)
    return _detail(db, c, user)


@router.put("/{cid}/working/{mid}", status_code=status.HTTP_204_NO_CONTENT)
def mark_working(cid: int, mid: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """The target's daemon says it started answering question `mid` (progress signal only)."""
    c = get_conversation(db, user, cid)
    if user.id != c.target_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the person being asked can do this.")
    if c.status != "open" or mid not in {m.id for m in unanswered_questions(c)}:
        raise HTTPException(status.HTTP_409_CONFLICT, "That question is not waiting for an answer.")
    _require_grant(db, c)
    work.start(c.id, mid)
    notify(c, "working")


@router.delete("/{cid}/working/{mid}", status_code=status.HTTP_204_NO_CONTENT)
def clear_working(cid: int, mid: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """The daemon gave up on (or finished) question `mid` without a draft."""
    c = get_conversation(db, user, cid)
    if user.id != c.target_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the person being asked can do this.")
    work.done(c.id, mid)
    notify(c, "working")


def _pending_answer(c: Conversation, mid: int, user: User) -> Message:
    if user.id != c.target_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the person being asked can decide.")
    m = next((x for x in c.messages if x.id == mid), None)
    if not m or m.role != "answer" or m.status != "pending_approval":
        raise HTTPException(status.HTTP_409_CONFLICT, "No draft is waiting for a decision.")
    return m


@router.post("/{cid}/messages/{mid}/approve", response_model=ConversationDetail)
def approve(
    cid: int, mid: int, body: ApproveIn, request: Request,
    db: Session = Depends(get_db), user: User = Depends(human_user),
):
    """A human sends the agent's answer on (optionally after editing it). Agent tokens cannot call this."""
    c = get_conversation(db, user, cid)
    m = _pending_answer(c, mid, user)
    _require_grant(db, c)
    final = body.content if body.content is not None else m.content
    if not final.strip():
        raise HTTPException(UNPROCESSABLE, "The answer is empty.")
    _check_text(db, request, user, final, "Answer")
    m.edited = final != m.content
    m.content = final
    m.warnings = []
    m.status = "delivered"
    m.approved_by = user.id
    m.decided_at = utcnow()
    c.updated_at = utcnow()
    db.commit()
    record(db, request, user, "chat.approve", "conversation", c.id, {"edited": m.edited})
    notify(c, "message", message=m)
    return _detail(db, c, user)


@router.post("/{cid}/messages/{mid}/reject", response_model=ConversationDetail)
def reject(
    cid: int, mid: int, body: RejectIn, request: Request,
    db: Session = Depends(get_db), user: User = Depends(human_user),
):
    """Decline to send the draft. The asker is told you declined, never what the draft said."""
    c = get_conversation(db, user, cid)
    m = _pending_answer(c, mid, user)
    m.status = "rejected"
    m.decided_at = utcnow()
    note = f"{c.target.name} chose not to answer this question." + (f" Reason: {body.reason}" if body.reason else "")
    s = add_message(db, c, role="system", content=note, in_reply_to=m.in_reply_to)
    db.commit()
    record(db, request, user, "chat.reject", "conversation", c.id)
    notify(c, "message", message=s)
    return _detail(db, c, user)


@router.post("/{cid}/close", response_model=ConversationDetail)
def close(cid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(human_user)):
    c = get_conversation(db, user, cid)
    if c.status == "open":
        c.status = "closed"
        c.updated_at = utcnow()
        db.commit()
        work.done(c.id)
        record(db, request, user, "chat.close", "conversation", c.id)
        notify(c, "conversation")
    return _detail(db, c, user)


# ---- long-poll for agents that cannot hold a stream open (the asker's MCP tool) ----------

def _fetch_after(user_id: int, cid: int, after_seq: int):
    with SessionLocal() as db:
        user = db.get(User, user_id)
        c = get_conversation(db, user, cid)
        msgs = [message_out(db, m, user, c) for m in visible_messages(c, user) if m.seq > after_seq]
        return c.status, msgs


@router.get("/{cid}/wait")
async def wait(
    cid: int,
    after_seq: int = Query(0, ge=0),
    timeout: int = Query(30, ge=0, le=120),
    user: User = Depends(current_user),
):
    """Return as soon as something new (that this user may see) arrives, or after `timeout` seconds."""
    q = broker.subscribe(user.id)  # subscribe first so nothing slips between the check and the wait
    try:
        st, msgs = await run_in_threadpool(_fetch_after, user.id, cid, after_seq)
        deadline = time.monotonic() + timeout
        while not msgs and st == "open":
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                ev = await asyncio.wait_for(q.get(), remaining)
            except TimeoutError:
                break
            if ev.get("conversation_id") == cid:
                st, msgs = await run_in_threadpool(_fetch_after, user.id, cid, after_seq)
        return {"status": st, "messages": msgs}
    finally:
        broker.unsubscribe(user.id, q)
