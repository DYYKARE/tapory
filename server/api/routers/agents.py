import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...services.audit import record
from ...core.db import get_db
from ..deps import human_user
from ...models import Agent, User
from ...schemas import AgentCreated, AgentIn, AgentOut
from ...core.security import hash_token

router = APIRouter(prefix="/agents", tags=["agents"])


@router.post("", response_model=AgentCreated, status_code=status.HTTP_201_CREATED)
def register_agent(
    request: Request, body: AgentIn, db: Session = Depends(get_db), user: User = Depends(human_user)
):
    token = "tsha_" + secrets.token_urlsafe(32)
    agent = Agent(owner_id=user.id, name=body.name, repos=body.repos, token_hash=hash_token(token))
    db.add(agent)
    db.commit()
    record(db, request, user, "agent.create", "agent", agent.id)
    return AgentCreated(
        id=agent.id, name=agent.name, repos=agent.repos, created_at=agent.created_at, token=token
    )


@router.get("", response_model=list[AgentOut])
def my_agents(db: Session = Depends(get_db), user: User = Depends(human_user)):
    return db.scalars(select(Agent).where(Agent.owner_id == user.id)).all()


@router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_agent(
    agent_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(human_user)
):
    agent = db.get(Agent, agent_id)
    if not agent or agent.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
    db.delete(agent)
    db.commit()
    record(db, request, user, "agent.delete", "agent", agent_id)
