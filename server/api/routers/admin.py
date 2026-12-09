from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...services.audit import record
from ...core.db import get_db
from ..deps import admin_user, super_admin_user
from ...models import User
from ...schemas import AdminUserOut, RoleIn

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/users", response_model=list[AdminUserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(admin_user)):
    return db.scalars(select(User).order_by(User.name)).all()


@router.put("/users/{user_id}/role", response_model=AdminUserOut)
def set_role(
    user_id: int,
    body: RoleIn,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(super_admin_user),
):
    """Promote to admin / demote to developer. Super admin only; admins cannot."""
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if target.role == "super_admin":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Super admins are defined by the server configuration, not the API"
        )
    before = target.role
    if before != body.role:
        target.role = body.role
        db.commit()
        record(db, request, actor, "user.role_change", "user", target.id, {"from": before, "to": body.role})
    return target
