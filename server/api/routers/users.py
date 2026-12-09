from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...services.audit import record
from ...core.db import get_db
from ..deps import admin_user, current_user
from ...models import Group, GroupMember, User
from ...schemas import GroupIn, GroupOut, UserBrief

router = APIRouter(tags=["directory"])


@router.get("/users", response_model=list[UserBrief])
def list_users(db: Session = Depends(get_db), _: User = Depends(current_user)):
    """Powers the 'who can see this?' picker."""
    return db.scalars(select(User).order_by(User.name)).all()


@router.get("/groups", response_model=list[GroupOut])
def list_groups(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return db.scalars(select(Group).order_by(Group.name)).all()


@router.post("/groups", response_model=GroupOut, status_code=status.HTTP_201_CREATED)
def create_group(
    request: Request, body: GroupIn, db: Session = Depends(get_db), user: User = Depends(admin_user)
):
    if db.scalar(select(Group).where(Group.name == body.name)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Group exists")
    group = Group(name=body.name)
    db.add(group)
    db.commit()
    record(db, request, user, "group.create", "group", group.id)
    return group


@router.put("/groups/{group_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def add_member(
    group_id: int,
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(admin_user),
):
    if not db.get(Group, group_id) or not db.get(User, user_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Group or user not found")
    exists = db.scalar(
        select(GroupMember).where(GroupMember.group_id == group_id, GroupMember.user_id == user_id)
    )
    if not exists:
        db.add(GroupMember(group_id=group_id, user_id=user_id))
        db.commit()
        record(db, request, user, "group.member_add", "group", group_id, {"user_id": user_id})


@router.get("/groups/{group_id}/members", response_model=list[UserBrief])
def group_members(group_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    if not db.get(Group, group_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Group not found")
    return db.scalars(
        select(User)
        .join(GroupMember, GroupMember.user_id == User.id)
        .where(GroupMember.group_id == group_id)
        .order_by(User.name)
    ).all()
