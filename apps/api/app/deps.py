"""Request dependencies: authentication and tenant resolution.

This module is the single place where the tenant boundary is established. The
``organization_id`` is read from the signed token claims — it is NEVER accepted
from the request body, query string, or a client-supplied header.
"""
from dataclasses import dataclass

import jwt
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.db import get_db, set_tenant_context
from app.models import OrganizationMember, User
from app.security import decode_access_token


@dataclass
class Principal:
    """The authenticated caller and their active tenant."""

    user_id: str
    organization_id: str
    role: str


def _extract_bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return authorization.split(" ", 1)[1].strip()


def get_principal(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> Principal:
    token = _extract_bearer(authorization)
    try:
        claims = decode_access_token(token)
    except jwt.PyJWTError as err:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from err

    user_id = claims.get("sub")
    organization_id = claims.get("org")
    if not user_id or not organization_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Malformed token")

    # Defence in depth: confirm the user still exists and is still a member of the
    # organization named in the token. This blocks stale tokens after removal.
    membership = (
        db.query(OrganizationMember)
        .join(User, User.id == OrganizationMember.user_id)
        .filter(
            OrganizationMember.user_id == user_id,
            OrganizationMember.organization_id == organization_id,
            User.status == "active",
        )
        .first()
    )
    if membership is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a member of this organization")

    # Bind the tenant for RLS enforcement on all subsequent tenant-table queries.
    set_tenant_context(db, organization_id)
    return Principal(user_id=user_id, organization_id=organization_id, role=membership.role)


# Role hierarchy for RBAC checks (higher number = more privilege). Shared with the
# member-management rules in app.rbac so both sides agree on the ordering.
from app.rbac import ROLE_RANK as _ROLE_RANK  # noqa: E402


def require_role(*allowed: str):
    """Dependency factory enforcing that the caller holds one of ``allowed`` roles.

    Backend authorization is authoritative (UI visibility is not a security
    boundary). Use for privileged actions, e.g. recording download, deploys.
    """
    allowed_set = set(allowed)

    def _dep(principal: Principal = Depends(get_principal)) -> Principal:
        if principal.role not in allowed_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role for this action",
            )
        return principal

    return _dep


def require_min_role(minimum: str):
    """Dependency factory enforcing a minimum role by hierarchy rank."""
    threshold = _ROLE_RANK[minimum]

    def _dep(principal: Principal = Depends(get_principal)) -> Principal:
        if _ROLE_RANK.get(principal.role, -1) < threshold:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role for this action",
            )
        return principal

    return _dep
