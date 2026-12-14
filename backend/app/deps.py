"""Request dependencies: authentication, organisation scoping and permission checks."""
import uuid
from dataclasses import dataclass

import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuditLog, CAClientRelationship, Membership, Organization, User
from app.permissions import CA_SCOPE_PERMISSIONS, ROLE_PERMISSIONS
from app.security import decode_token


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    try:
        data = decode_token(auth[7:], "access")
        user_id = uuid.UUID(data["sub"])
    except (jwt.PyJWTError, ValueError, KeyError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    user = db.get(User, user_id)
    if not user or user.deleted_at:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    return user


@dataclass
class OrgContext:
    user: User
    org: Organization
    role: str  # membership role, or "ca:<scope>" for CA access
    permissions: set[str]
    via_ca: uuid.UUID | None = None  # CA organisation id when access comes through a CA relationship

    @property
    def org_id(self) -> uuid.UUID:
        return self.org.id

    def can(self, perm: str) -> bool:
        return perm in self.permissions


def resolve_org_access(db: Session, user: User, org_id: uuid.UUID) -> OrgContext | None:
    org = db.get(Organization, org_id)
    if not org:
        return None
    m = db.scalar(select(Membership).where(Membership.user_id == user.id, Membership.organization_id == org_id, Membership.status == "active"))
    if m:
        return OrgContext(user, org, m.role.value, set(ROLE_PERMISSIONS[m.role]))
    # CA access: the user must be an active CA member of a firm that the client has authorised.
    rows = db.execute(
        select(CAClientRelationship, Membership)
        .join(Membership, Membership.organization_id == CAClientRelationship.ca_organization_id)
        .where(
            CAClientRelationship.client_organization_id == org_id,
            CAClientRelationship.authorisation_status == "active",
            Membership.user_id == user.id,
            Membership.status == "active",
        )
    ).all()
    for rel, mem in rows:
        if mem.role.value in ("ca_admin", "ca_staff"):
            # Access is the intersection of what the client granted and what the CA member's role allows.
            perms = set(CA_SCOPE_PERMISSIONS.get(rel.permission_scope, set())) & set(ROLE_PERMISSIONS[mem.role])
            return OrgContext(user, org, f"ca:{rel.permission_scope}", perms, via_ca=rel.ca_organization_id)
    return None


def get_org_context(
    x_org_id: str | None = Header(default=None, alias="X-Org-Id"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrgContext:
    if not x_org_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "X-Org-Id header is required")
    try:
        org_id = uuid.UUID(x_org_id)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid organisation id")
    ctx = resolve_org_access(db, user, org_id)
    if ctx is None:
        # Same response whether the org exists or not: no enumeration.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organisation not found")
    return ctx


def require(perm: str):
    def checker(ctx: OrgContext = Depends(get_org_context)) -> OrgContext:
        if not ctx.can(perm):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission for this action")
        return ctx

    return checker


def require_platform_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_platform_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access required")
    return user


def audit(db: Session, action: str, *, user_id=None, org_id=None, entity_type=None, entity_id=None, ip=None, details=None) -> None:
    """Add an audit record to the current transaction. Never put secrets or document contents in details."""
    db.add(AuditLog(user_id=user_id, organization_id=org_id, action=action, entity_type=entity_type,
                    entity_id=str(entity_id) if entity_id else None, ip_address=ip, details=details or {}))
