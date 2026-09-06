"""Role rules shared by the API and mirrored by the console (docs/07-security/access-control.md).

Roles are cumulative in trust: owner > admin > agent_manager > analyst > viewer. Two
rules keep a workspace from being taken over from below:

* You may only grant a role at or below your own, and only an owner may grant
  ``owner`` - so an admin can never create an owner they control.
* You may only manage (remove) members at or below your own rank, and only an owner
  may manage other owners. Changing roles is owner-only, and the last owner can never
  be demoted or removed (enforced in the members router).
"""
from __future__ import annotations

from app.models import Role

ROLE_ORDER: tuple[str, ...] = (
    Role.OWNER.value,
    Role.ADMIN.value,
    Role.AGENT_MANAGER.value,
    Role.ANALYST.value,
    Role.VIEWER.value,
)
ROLE_RANK: dict[str, int] = {"viewer": 0, "analyst": 1, "agent_manager": 2, "admin": 3, "owner": 4}
MEMBER_MANAGER_ROLES: tuple[str, ...] = (Role.OWNER.value, Role.ADMIN.value)


def role_rank(role: str | None) -> int:
    return ROLE_RANK.get(role or "", -1)


def assignable_roles(actor_role: str | None) -> list[str]:
    """Roles the actor may hand out when inviting or (for owners) changing a role."""
    if actor_role == Role.OWNER.value:
        return list(ROLE_ORDER)
    if actor_role == Role.ADMIN.value:
        return [r for r in ROLE_ORDER if r != Role.OWNER.value]
    return []


def can_assign(actor_role: str | None, target_role: str) -> bool:
    return target_role in assignable_roles(actor_role)


def can_manage(actor_role: str | None, member_role: str) -> bool:
    """May the actor remove (or, if an owner, re-role) a member holding ``member_role``?"""
    if actor_role not in MEMBER_MANAGER_ROLES:
        return False
    if member_role == Role.OWNER.value:
        return actor_role == Role.OWNER.value
    return role_rank(member_role) <= role_rank(actor_role)
