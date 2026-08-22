"""Workspace member management (R5): list, invite, change role, remove.

Tenant-scoped and privileged. Guards protect the workspace from lockout: the last
owner cannot be demoted or removed. All changes are audited.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.db import get_db
from app.deps import Principal, get_principal, require_role
from app.models import OrganizationMember, Role, User
from app.schemas import MemberInvite, MemberOut, MemberRoleUpdate
from app.security import hash_password

router = APIRouter(prefix="/v1/members", tags=["members"])

_MANAGE = ("owner", "admin")


def _owner_count(db: Session, organization_id: str) -> int:
    return (
        db.query(OrganizationMember)
        .filter(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.role == Role.OWNER.value,
        )
        .count()
    )


def _to_out(member: OrganizationMember, email: str) -> MemberOut:
    return MemberOut(
        id=member.id, user_id=member.user_id, email=email,
        role=member.role, created_at=member.created_at,
    )


@router.get("", response_model=list[MemberOut])
def list_members(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[MemberOut]:
    rows = (
        db.query(OrganizationMember, User.email)
        .join(User, User.id == OrganizationMember.user_id)
        .filter(OrganizationMember.organization_id == principal.organization_id)
        .order_by(OrganizationMember.created_at.asc())
        .all()
    )
    return [_to_out(m, email) for m, email in rows]


@router.post("", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
def invite_member(
    payload: MemberInvite,
    principal: Principal = Depends(require_role(*_MANAGE)),
    db: Session = Depends(get_db),
) -> MemberOut:
    """Add a member to the workspace, creating the user if needed.

    (A production build sends an invite email; here the caller sets an initial
    password so the flow is testable end to end.)
    """
    email = payload.email.lower()
    user = db.query(User).filter(User.email == email).first()
    if user is None:
        user = User(email=email, password_hash=hash_password(payload.password))
        db.add(user)
        db.flush()

    existing = (
        db.query(OrganizationMember)
        .filter(
            OrganizationMember.organization_id == principal.organization_id,
            OrganizationMember.user_id == user.id,
        )
        .first()
    )
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Already a member")

    member = OrganizationMember(
        organization_id=principal.organization_id, user_id=user.id, role=payload.role
    )
    db.add(member)
    db.commit()
    db.refresh(member)
    record_audit(
        db, action="member.invite", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="member", resource_id=member.id, metadata={"role": payload.role},
    )
    return _to_out(member, email)


def _get_owned_member(db: Session, organization_id: str, member_id: str) -> OrganizationMember:
    member = (
        db.query(OrganizationMember)
        .filter(
            OrganizationMember.id == member_id,
            OrganizationMember.organization_id == organization_id,
        )
        .first()
    )
    if member is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    return member


@router.patch("/{member_id}", response_model=MemberOut)
def update_member_role(
    member_id: str,
    payload: MemberRoleUpdate,
    principal: Principal = Depends(require_role("owner")),
    db: Session = Depends(get_db),
) -> MemberOut:
    """Change a member's role (owner only). Cannot demote the last owner."""
    member = _get_owned_member(db, principal.organization_id, member_id)
    if (
        member.role == Role.OWNER.value
        and payload.role != Role.OWNER.value
        and _owner_count(db, principal.organization_id) <= 1
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot demote the last owner")

    member.role = payload.role
    db.commit()
    db.refresh(member)
    user = db.query(User).filter(User.id == member.user_id).first()
    record_audit(
        db, action="member.role_update", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="member", resource_id=member.id, metadata={"role": payload.role},
    )
    return _to_out(member, user.email if user else "")


@router.delete("/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    member_id: str,
    principal: Principal = Depends(require_role(*_MANAGE)),
    db: Session = Depends(get_db),
) -> None:
    """Remove a member. Cannot remove the last owner."""
    member = _get_owned_member(db, principal.organization_id, member_id)
    if member.role == Role.OWNER.value and _owner_count(db, principal.organization_id) <= 1:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot remove the last owner")
    db.delete(member)
    db.commit()
    record_audit(
        db, action="member.remove", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="member", resource_id=member_id,
    )
