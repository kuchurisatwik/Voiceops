"""Authentication endpoints: signup and login.

Signup creates a user, a workspace (organization), and an owner membership in one
step, then returns an access token scoped to that organization. Auth events are
audited and login is rate-limited to resist brute force.
"""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.db import get_db
from app.models import Organization, OrganizationMember, Role, User
from app.ratelimit import client_ip, enforce_login_rate_limit
from app.schemas import LoginRequest, SignupRequest, TokenResponse
from app.security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/v1/auth", tags=["auth"])


@router.post("/signup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def signup(payload: SignupRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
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
    token = create_access_token(user_id=user.id, organization_id=org.id, role=Role.OWNER.value)
    return TokenResponse(access_token=token, organization_id=org.id)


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

    membership = (
        db.query(OrganizationMember).filter(OrganizationMember.user_id == user.id).first()
    )
    if membership is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No organization membership")

    record_audit(
        db, action="user.login", outcome="success",
        organization_id=membership.organization_id, actor_id=user.id, source_ip=client_ip(request),
    )
    token = create_access_token(
        user_id=user.id, organization_id=membership.organization_id, role=membership.role
    )
    return TokenResponse(access_token=token, organization_id=membership.organization_id)
