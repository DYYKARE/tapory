from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.config import settings
from core.db import get_db
from core.ratelimit import enforce
from core.security import decode_access_token, hash_token
from models import Agent, User

bearer = HTTPBearer(auto_error=False)
AGENT_PREFIX = "tsha_"


def _unauthorized() -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")


def current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    """A human session (JWT) or one of their registered agents (tsha_ token).

    An agent acts as its owner, but only on endpoints that use this dependency;
    account/admin endpoints use `human_user` below. Also applies the per-principal
    API rate limit and tags the request with the agent id for the audit log.
    """
    if not creds:
        raise _unauthorized()
    token = creds.credentials
    agent = None
    if token.startswith(AGENT_PREFIX):
        agent = db.scalar(select(Agent).where(Agent.token_hash == hash_token(token)))
        user = db.get(User, agent.owner_id) if agent else None
    else:
        user_id = decode_access_token(token)
        user = db.get(User, user_id) if user_id else None
    if user is None:
        raise _unauthorized()
    request.state.agent_id = agent.id if agent else None
    enforce(
        f"api:agent:{agent.id}" if agent else f"api:user:{user.id}",
        settings.api_per_minute,
        60,
    )
    return user


def human_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    user: User = Depends(current_user),
) -> User:
    """Like current_user, but rejects agent tokens."""
    if creds and creds.credentials.startswith(AGENT_PREFIX):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not available to agent tokens")
    return user


def admin_user(user: User = Depends(human_user)) -> User:
    """Admin or super admin, signed in as a human."""
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin only")
    return user


def super_admin_user(user: User = Depends(human_user)) -> User:
    if user.role != "super_admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Super admin only")
    return user
