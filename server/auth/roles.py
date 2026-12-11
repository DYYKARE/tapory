"""Roles: developer (default) < admin < super_admin.

- admin: everything an admin can do (groups, audit log, user list) except change roles.
- super_admin: additionally promotes/demotes admins. Super admins are defined only by
  TAP_SUPER_ADMIN_EMAILS; no endpoint can create one, so nobody can escalate to it.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.config import settings
from models import User

DEVELOPER, ADMIN, SUPER_ADMIN = "developer", "admin", "super_admin"


def initial_role(email: str) -> str:
    if email.lower() in settings.super_admins:
        return SUPER_ADMIN
    return DEVELOPER


def sync_super_admins(db: Session) -> None:
    """Make the config the source of truth for super admins (no-op if none configured)."""
    emails = settings.super_admins
    if not emails:
        return
    for u in db.scalars(select(User)):
        if u.email in emails and u.role != SUPER_ADMIN:
            u.role = SUPER_ADMIN
        elif u.email not in emails and u.role == SUPER_ADMIN:
            u.role = ADMIN
    db.commit()
