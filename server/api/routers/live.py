import asyncio
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.deps import current_user, human_user
from core.config import settings
from core.db import get_db
from models import Conversation, Grant, User
from schemas import HeartbeatIn, HeartbeatOut, PendingQuestion, UserBrief
from services.broker import broker, daemons
from services.chat import grant_valid, unanswered_questions

router = APIRouter(tags=["live"])


@router.get("/events")
async def events(request: Request, user: User = Depends(current_user)):
    """Server-sent events for this user: new questions, drafts awaiting approval, answers.

    Events carry ids only, never content: clients refetch what they are allowed to see.
    """
    q = broker.subscribe(user.id)

    async def stream():
        try:
            yield ": connected\n\n"
            while not await request.is_disconnected():
                try:
                    ev = await asyncio.wait_for(q.get(), 15)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"data: {json.dumps(ev)}\n\n"
        finally:
            broker.unsubscribe(user.id, q)

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@router.post("/daemon/heartbeat", response_model=HeartbeatOut)
def heartbeat(body: HeartbeatIn, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """The local daemon says it is alive. Sessions are kept only while the owner's panel is asking for them."""
    daemons.beat(user.id, getattr(request.state, "agent_id", None), [s.model_dump() for s in body.sessions][:200])
    # a used-up question budget still counts: the last question may be waiting for an answer
    mine = db.scalars(select(Grant).where(Grant.owner_id == user.id, Grant.revoked_at.is_(None))).all()
    return HeartbeatOut(active_grants=sum(1 for g in mine if grant_valid(g)), send_sessions=daemons.wants_sessions(user.id))


@router.delete("/daemon/heartbeat", status_code=204)
def heartbeat_stop(request: Request, user: User = Depends(current_user)):
    """The local daemon is stopping: show it offline at once instead of after the heartbeat window."""
    daemons.stop(user.id, getattr(request.state, "agent_id", None))


@router.get("/daemon/status")
def daemon_status(user: User = Depends(human_user)):
    """For the panel: is my daemon online, and which local sessions can I share?

    Asking also tells the daemon (on its next beat) to send the session list.
    """
    daemons.want_sessions(user.id)
    return {
        "online": daemons.online(user.id, settings.daemon_online_seconds),
        "sessions": daemons.sessions(user.id),
    }


@router.get("/daemon/pending", response_model=list[PendingQuestion])
def pending(db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Questions waiting for my agent to draft an answer (also the catch-up list after a restart)."""
    out = []
    convs = db.scalars(
        select(Conversation).where(Conversation.target_id == user.id, Conversation.status == "open")
    ).all()
    for c in convs:
        grant = db.get(Grant, c.grant_id)
        if not grant_valid(grant):
            continue  # access ended: nothing to answer with
        for m in unanswered_questions(c):
            history = [
                {"role": h.role, "content": h.content}
                for h in c.messages
                if h.seq < m.seq and (h.role == "question" or (h.role == "answer" and h.status == "delivered"))
            ]
            out.append(PendingQuestion(
                conversation_id=c.id, message_id=m.id, question=m.content, repo=c.repo,
                asker=UserBrief(id=c.asker.id, name=c.asker.name), session_id=grant.session_id, history=history,
            ))
    return out
