"""Authentication and session endpoints.

Signup creates a user, a workspace (organization), and an owner membership in one
step, then returns an access token scoped to that organization. Login does the same
for an existing user. Both are rate-limited and audited. ``/me`` describes the current
session (role, workspace, other memberships) so the console can tailor itself;
``/switch-workspace`` re-issues a token for another workspace the user belongs to;
``/change-password`` lets a member rotate their own credential.
"""
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.config import get_settings
from app.db import get_db
from app.deps import Principal, get_principal
from app.models import Organization, OrganizationMember, Role, User, UserStatus
from app.ratelimit import client_ip, enforce_login_rate_limit, enforce_signup_rate_limit
from app.rbac import assignable_roles, role_rank
from app.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    MembershipOut,
    MeOut,
    SignupRequest,
    SwitchWorkspaceRequest,
    TokenResponse,
)
from app.security import create_access_token, decode_access_token, hash_password, verify_password

router = APIRouter(prefix="/v1/auth", tags=["auth"])


def _token_response(user: User, org: Organization, role: str) -> TokenResponse:
    token = create_access_token(user_id=user.id, organization_id=org.id, role=role)
    return TokenResponse(
        access_token=token,
        organization_id=org.id,
        role=role,
        organization_name=org.name,
        expires_in_seconds=get_settings().access_token_ttl_minutes * 60,
    )


@router.post("/signup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def signup(payload: SignupRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    enforce_signup_rate_limit(request)
    existing = db.query(User).filter(User.email == payload.email.lower()).first()
    if existing is not None:
        record_audit(
            db, action="user.signup", outcome="failure",
            source_ip=client_ip(request), metadata={"reason": "email_exists"},
        )
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    user = User(email=payload.email.lower(), password_hash=hash_password(payload.password))
    org = Organization(name=payload.organization_name)
    db.add(user)
    db.add(org)
    db.flush()  # assign IDs

    membership = OrganizationMember(
        organization_id=org.id, user_id=user.id, role=Role.OWNER.value
    )
    db.add(membership)
    db.commit()

    record_audit(
        db, action="user.signup", outcome="success",
        organization_id=org.id, actor_id=user.id, source_ip=client_ip(request),
    )
    return _token_response(user, org, Role.OWNER.value)


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    # Rate limit before any expensive work to blunt brute force (G-4).
    enforce_login_rate_limit(request, payload.email)

    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        record_audit(
            db, action="user.login", outcome="failure",
            actor_id=user.id if user else None, source_ip=client_ip(request),
            metadata={"email": payload.email.lower()},
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if user.status != UserStatus.ACTIVE.value:
        # A disabled account must not receive a token, even with the right password.
        record_audit(
            db, action="user.login", outcome="denied", actor_id=user.id,
            source_ip=client_ip(request), metadata={"reason": "user_disabled"},
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account is disabled")

    # Deterministic: the first workspace the user joined. /switch-workspace changes it.
    membership = (
        db.query(OrganizationMember)
        .filter(OrganizationMember.user_id == user.id)
        .order_by(OrganizationMember.created_at.asc(), OrganizationMember.id.asc())
        .first()
    )
    if membership is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No organization membership")
    org = db.get(Organization, membership.organization_id)

    record_audit(
        db, action="user.login", outcome="success",
        organization_id=membership.organization_id, actor_id=user.id, source_ip=client_ip(request),
    )
    return _token_response(user, org, membership.role)


@router.get("/me", response_model=MeOut)
def me(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
    authorization: str | None = Header(default=None),
) -> MeOut:
    """Who am I, in which workspace, with which role - and which other workspaces I can switch to."""
    user = db.get(User, principal.user_id)
    rows = (
        db.query(OrganizationMember, Organization)
        .join(Organization, Organization.id == OrganizationMember.organization_id)
        .filter(OrganizationMember.user_id == principal.user_id)
        .order_by(OrganizationMember.created_at.asc(), OrganizationMember.id.asc())
        .all()
    )
    memberships = [
        MembershipOut(
            organization_id=org.id, organization_name=org.name, role=m.role,
            is_demo=bool(org.is_demo), current=(org.id == principal.organization_id),
        )
        for m, org in rows
    ]
    current = next((m for m in memberships if m.current), None)
    member_count = (
        db.query(OrganizationMember)
        .filter(OrganizationMember.organization_id == principal.organization_id)
        .count()
    )
    expires_at = None
    try:
        claims = decode_access_token((authorization or "").split(" ", 1)[1].strip())
        expires_at = datetime.fromtimestamp(int(claims["exp"]), tz=UTC)
    except Exception:  # noqa: BLE001 - expiry is informational only
        expires_at = None
    return MeOut(
        user_id=principal.user_id,
        email=user.email if user else "",
        organization_id=principal.organization_id,
        organization_name=current.organization_name if current else "",
        role=principal.role,
        role_rank=role_rank(principal.role),
        assignable_roles=assignable_roles(principal.role),
        memberships=memberships,
        member_count=member_count,
        token_expires_at=expires_at,
    )


@router.post("/switch-workspace", response_model=TokenResponse)
def switch_workspace(
    payload: SwitchWorkspaceRequest,
    request: Request,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Re-issue a token for another workspace the caller is a member of (404 otherwise)."""
    membership = (
        db.query(OrganizationMember)
        .filter(
            OrganizationMember.user_id == principal.user_id,
            OrganizationMember.organization_id == payload.organization_id,
        )
        .first()
    )
    if membership is None:
        # Not a member: answer as if the workspace does not exist (no existence leak).
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    user = db.get(User, principal.user_id)
    org = db.get(Organization, membership.organization_id)
    record_audit(
        db, action="user.switch_workspace", outcome="success",
        organization_id=org.id, actor_id=principal.user_id, source_ip=client_ip(request),
    )
    return _token_response(user, org, membership.role)


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> None:
    """Rotate the caller's own password; the current password is required."""
    user = db.get(User, principal.user_id)
    if user is None or not verify_password(payload.current_password, user.password_hash):
        record_audit(
            db, action="user.password_change", outcome="failure",
            organization_id=principal.organization_id, actor_id=principal.user_id,
            source_ip=client_ip(request),
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    if payload.new_password == payload.current_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Choose a password you have not used")
    user.password_hash = hash_password(payload.new_password)
    db.commit()
    record_audit(
        db, action="user.password_change", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        source_ip=client_ip(request),
    )
