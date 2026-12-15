from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

Visibility = Literal["private", "team", "shared"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RegisterIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


Role = Literal["developer", "admin", "super_admin"]


class UserOut(ORM):
    id: int
    email: str
    name: str
    role: Role
    is_admin: bool  # admin or super_admin


class AdminUserOut(ORM):
    id: int
    email: str
    name: str
    role: Role
    created_at: datetime


class RoleIn(BaseModel):
    role: Literal["developer", "admin"]  # super_admin cannot be granted through the API


class OIDCExchangeIn(BaseModel):
    code: str


class UserBrief(ORM):
    id: int
    name: str


class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class GroupOut(ORM):
    id: int
    name: str


class SharesIn(BaseModel):
    user_ids: list[int] = []
    group_ids: list[int] = []


class SharesOut(BaseModel):
    user_ids: list[int]
    group_ids: list[int]


class VisibilityIn(BaseModel):
    visibility: Visibility
    shares: SharesIn = SharesIn()


class EntryIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    summary: str = Field(min_length=1)
    decision: str | None = None
    repo: str | None = None
    files: list[str] = []
    tags: list[str] = []
    visibility: Visibility = "private"
    shares: SharesIn = SharesIn()


class EntryOut(ORM):
    id: int
    title: str
    summary: str
    decision: str | None
    repo: str | None
    files: list[str]
    tags: list[str]
    visibility: Visibility
    author: UserBrief
    created_at: datetime


class LookupHit(BaseModel):
    entry: EntryOut
    score: float
    matched: list[str]


class AgentIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    repos: list[str] = []


class AgentOut(ORM):
    id: int
    name: str
    repos: list[str]
    created_at: datetime


class AgentCreated(AgentOut):
    token: str  # shown once


class AuditOut(BaseModel):
    id: int
    ts: datetime
    actor: UserBrief | None
    agent_id: int | None
    action: str
    target_type: str | None
    target_id: int | None
    ip: str | None
    detail: dict


# ---- agent-to-agent conversations ------------------------------------------------

class GrantIn(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    session_title: str | None = Field(default=None, max_length=200)
    grantee_id: int | None = None  # None = any teammate
    repo: str | None = None        # None = any repo
    hours: int = Field(default=2, ge=1)
    max_questions: int = Field(default=20, ge=1, le=200)


class GrantOut(ORM):
    id: int
    grantee_id: int | None
    repo: str | None
    session_id: str
    session_title: str | None
    expires_at: datetime
    max_questions: int
    used_questions: int
    revoked_at: datetime | None
    created_at: datetime


class ReceivedGrant(BaseModel):
    """What an asker may see: who they can ask, never the session behind it."""
    owner: UserBrief
    repo: str | None
    expires_at: datetime
    questions_left: int
    daemon_online: bool


class ConversationIn(BaseModel):
    target_id: int
    repo: str | None = None
    title: str | None = Field(default=None, max_length=300)
    question: str = Field(min_length=1)


class QuestionIn(BaseModel):
    content: str = Field(min_length=1)


class DraftIn(BaseModel):
    in_reply_to: int
    content: str = Field(min_length=1)
    sources: list[str] = []


class ApproveIn(BaseModel):
    content: str | None = None  # edited text, if the human changed the draft


class RejectIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class MessageOut(BaseModel):
    id: int
    seq: int
    role: Literal["question", "answer", "system"]
    content: str
    status: Literal["delivered", "pending_approval", "rejected", "withdrawn"]
    in_reply_to: int | None
    edited: bool
    warnings: list[str]
    sources: list[str]
    note: str | None
    answered_by: UserBrief | None  # the human who approved it
    created_at: datetime


class WorkingOut(BaseModel):
    message_id: int  # the question the target's agent is answering right now
    since: datetime


class ConversationOut(BaseModel):
    id: int
    title: str
    repo: str | None
    status: Literal["open", "closed"]
    asker: UserBrief
    target: UserBrief
    my_role: Literal["asker", "target"]
    pending_approvals: int
    working_count: int = 0
    last_message: str | None
    daemon_online: bool
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]
    working: list[WorkingOut] = []


class SessionInfo(BaseModel):
    id: str
    title: str | None = None
    cwd: str | None = None
    updated_at: str | None = None


class HeartbeatIn(BaseModel):
    sessions: list[SessionInfo] = []


class HeartbeatOut(BaseModel):
    active_grants: int
    send_sessions: bool


class PendingQuestion(BaseModel):
    conversation_id: int
    message_id: int
    question: str
    repo: str | None
    asker: UserBrief
    session_id: str
    history: list[dict]  # earlier delivered Q&A: [{"role", "content"}]
