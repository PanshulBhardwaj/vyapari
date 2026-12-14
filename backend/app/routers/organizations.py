import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import OrgContext, audit, client_ip, get_current_user, require, resolve_org_access
from app.models import BusinessType, CAClientRelationship, Membership, Organization, Role, User
from app.permissions import ASSIGNABLE_ROLES, ROLE_PERMISSIONS
from app.schemas import DeleteOrgIn, CAGrantIn, CARelOut, MemberIn, MemberOut, MemberUpdate, MyOrgOut, OrgIn, OrgOut, OrgUpdate

router = APIRouter(prefix="/organizations", tags=["organizations"])

ALLOWED_SETTINGS = {"default_currency", "fiscal_year_start_month", "opening_cash_balance", "review_threshold", "categories",
                    "document_retention_months", "tally_purchase_ledger", "tally_cgst_ledger", "tally_sgst_ledger", "tally_igst_ledger",
                    "tally_cess_ledger", "tally_round_off_ledger"}
TALLY_KEYS = {k for k in ALLOWED_SETTINGS if k.startswith("tally_")}


def _check_setting(key, value):
    if value is None:
        return
    if key == "document_retention_months" and not (isinstance(value, int) and 1 <= value <= 120):
        raise HTTPException(422, "Document retention must be a whole number of months from 1 to 120")
    if key in TALLY_KEYS and not (isinstance(value, str) and 0 < len(value) <= 100 and not any(c in value for c in "<>&")):
        raise HTTPException(422, "Tally ledger names must be 1–100 characters without < > &")
    if key == "opening_cash_balance" and not isinstance(value, (int, float)):
        raise HTTPException(422, "Opening cash balance must be a number")


def _org_out(org: Organization, role: str, perms: set[str], access="member") -> MyOrgOut:
    return MyOrgOut(**OrgOut.model_validate(org).model_dump(), role=role, access=access, permissions=sorted(perms))


@router.post("", response_model=MyOrgOut, status_code=201)
def create_org(body: OrgIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    btype = BusinessType(body.business_type)
    state = body.state_code or (body.gstin[:2] if body.gstin else None)
    org = Organization(name=body.name, gstin=body.gstin, business_type=btype, state_code=state, settings={})
    db.add(org)
    db.flush()
    role = Role.ca_admin if btype == BusinessType.ca_firm else Role.org_owner
    db.add(Membership(user_id=user.id, organization_id=org.id, role=role, status="active"))
    audit(db, "org.create", user_id=user.id, org_id=org.id, entity_type="organization", entity_id=org.id, ip=client_ip(request))
    db.commit()
    return _org_out(org, role.value, ROLE_PERMISSIONS[role])


@router.get("", response_model=list[MyOrgOut])
def my_orgs(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    out: list[MyOrgOut] = []
    seen = set()
    for m in db.scalars(select(Membership).where(Membership.user_id == user.id, Membership.status == "active")).all():
        out.append(_org_out(m.organization, m.role.value, ROLE_PERMISSIONS[m.role]))
        seen.add(m.organization_id)
    # Client organisations reachable through an authorised CA relationship
    ca_org_ids = [m.organization_id for m in db.scalars(select(Membership).where(
        Membership.user_id == user.id, Membership.status == "active", Membership.role.in_([Role.ca_admin, Role.ca_staff]))).all()]
    if ca_org_ids:
        rels = db.scalars(select(CAClientRelationship).where(CAClientRelationship.ca_organization_id.in_(ca_org_ids),
                                                             CAClientRelationship.authorisation_status == "active")).all()
        for rel in rels:
            if rel.client_organization_id in seen:
                continue
            ctx = resolve_org_access(db, user, rel.client_organization_id)
            if ctx:
                out.append(_org_out(ctx.org, ctx.role, ctx.permissions, access="ca_client"))
                seen.add(rel.client_organization_id)
    return out


def _path_ctx(org_id: uuid.UUID, user: User, db: Session, perm: str | None = None) -> OrgContext:
    ctx = resolve_org_access(db, user, org_id)
    if not ctx:
        raise HTTPException(404, "Organisation not found")
    if perm and not ctx.can(perm):
        raise HTTPException(403, "You do not have permission for this action")
    return ctx


@router.get("/{org_id}", response_model=MyOrgOut)
def get_org(org_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ctx = _path_ctx(org_id, user, db)
    return _org_out(ctx.org, ctx.role, ctx.permissions, "ca_client" if ctx.via_ca else "member")


@router.patch("/{org_id}", response_model=OrgOut)
def update_org(org_id: uuid.UUID, body: OrgUpdate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ctx = _path_ctx(org_id, user, db, "settings:manage")
    if body.name:
        ctx.org.name = body.name
    if body.settings is not None:
        unknown = set(body.settings) - ALLOWED_SETTINGS
        if unknown:
            raise HTTPException(422, f"Unknown settings: {', '.join(sorted(unknown))}")
        for k, v in body.settings.items():
            _check_setting(k, v)
        ctx.org.settings = {**(ctx.org.settings or {}), **body.settings}
    audit(db, "org.update", user_id=user.id, org_id=org_id, entity_type="organization", entity_id=org_id, ip=client_ip(request),
          details={"fields": [k for k, v in body.model_dump(exclude_none=True).items()]})
    db.commit()
    return ctx.org


@router.get("/{org_id}/members", response_model=list[MemberOut])
def list_members(org_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _path_ctx(org_id, user, db, "members:read")
    rows = db.scalars(select(Membership).where(Membership.organization_id == org_id).order_by(Membership.created_at)).all()
    return [MemberOut(id=m.id, user_id=m.user_id, name=m.user.name, email=m.user.email, role=m.role.value, status=m.status) for m in rows]


@router.post("/{org_id}/members", response_model=MemberOut, status_code=201)
def add_member(org_id: uuid.UUID, body: MemberIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ctx = _path_ctx(org_id, user, db, "members:manage")
    if ctx.via_ca:
        raise HTTPException(403, "CA access cannot manage client members")
    my_role = Role(ctx.role)
    new_role = Role(body.role)
    if new_role not in ASSIGNABLE_ROLES.get(my_role, set()):
        raise HTTPException(403, "You cannot assign this role")
    is_ca = ctx.org.business_type == BusinessType.ca_firm
    if is_ca != (new_role in (Role.ca_admin, Role.ca_staff)):
        raise HTTPException(422, "Role does not match the organisation type")
    target = db.scalar(select(User).where(User.email == body.email.lower()))
    if not target:
        raise HTTPException(404, "No VyaparAI account uses this email. Ask them to register first.")
    if db.scalar(select(Membership).where(Membership.user_id == target.id, Membership.organization_id == org_id)):
        raise HTTPException(409, "This person is already a member")
    m = Membership(user_id=target.id, organization_id=org_id, role=new_role, status="active")
    db.add(m)
    audit(db, "member.add", user_id=user.id, org_id=org_id, entity_type="membership", entity_id=target.id, ip=client_ip(request), details={"role": new_role.value})
    db.commit()
    return MemberOut(id=m.id, user_id=target.id, name=target.name, email=target.email, role=m.role.value, status=m.status)


@router.patch("/{org_id}/members/{member_id}", response_model=MemberOut)
def update_member(org_id: uuid.UUID, member_id: uuid.UUID, body: MemberUpdate, request: Request,
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ctx = _path_ctx(org_id, user, db, "members:manage")
    m = db.scalar(select(Membership).where(Membership.id == member_id, Membership.organization_id == org_id))
    if not m:
        raise HTTPException(404, "Member not found")
    if m.role == Role.org_owner or m.user_id == user.id:
        raise HTTPException(403, "The owner and your own membership cannot be changed here")
    allowed = ASSIGNABLE_ROLES.get(Role(ctx.role), set())
    if m.role not in allowed:
        raise HTTPException(403, "You cannot change this member")
    if body.role:
        if Role(body.role) not in allowed:
            raise HTTPException(403, "You cannot assign this role")
        m.role = Role(body.role)
    if body.status:
        m.status = body.status
    audit(db, "member.update", user_id=user.id, org_id=org_id, entity_type="membership", entity_id=m.user_id, ip=client_ip(request),
          details=body.model_dump(exclude_none=True))
    db.commit()
    return MemberOut(id=m.id, user_id=m.user_id, name=m.user.name, email=m.user.email, role=m.role.value, status=m.status)


# ---------------------------------------------------------------- CA relationships
@router.get("/{org_id}/ca-relationships", response_model=list[CARelOut])
def list_ca(org_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ctx = _path_ctx(org_id, user, db)
    if ctx.via_ca:
        raise HTTPException(403, "Not available through CA access")
    rels = db.scalars(select(CAClientRelationship).where(
        (CAClientRelationship.client_organization_id == org_id) | (CAClientRelationship.ca_organization_id == org_id))
        .order_by(CAClientRelationship.created_at.desc())).all()
    out = []
    for r in rels:
        ca, cl = db.get(Organization, r.ca_organization_id), db.get(Organization, r.client_organization_id)
        out.append(CARelOut.model_validate(r).model_copy(update={"ca_name": ca.name if ca else None, "client_name": cl.name if cl else None}))
    return out


@router.post("/{org_id}/ca-relationships", response_model=CARelOut, status_code=201)
def grant_ca(org_id: uuid.UUID, body: CAGrantIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The CLIENT organisation's owner authorises a CA firm. A CA cannot grant itself access."""
    ctx = _path_ctx(org_id, user, db, "ca:manage")
    if ctx.via_ca or ctx.org.business_type != BusinessType.business:
        raise HTTPException(403, "Only a business owner can authorise a CA firm")
    ca = db.get(Organization, body.ca_organization_id)
    if not ca or ca.business_type != BusinessType.ca_firm:
        raise HTTPException(404, "CA firm not found")
    rel = db.scalar(select(CAClientRelationship).where(CAClientRelationship.ca_organization_id == ca.id,
                                                       CAClientRelationship.client_organization_id == org_id))
    if rel:
        rel.authorisation_status, rel.revoked_at, rel.permission_scope = "active", None, body.permission_scope
    else:
        rel = CAClientRelationship(ca_organization_id=ca.id, client_organization_id=org_id, permission_scope=body.permission_scope,
                                   authorisation_status="active", granted_by=user.id)
        db.add(rel)
    audit(db, "ca.grant", user_id=user.id, org_id=org_id, entity_type="ca_relationship", entity_id=ca.id, ip=client_ip(request),
          details={"scope": body.permission_scope})
    db.commit()
    return CARelOut.model_validate(rel).model_copy(update={"ca_name": ca.name, "client_name": ctx.org.name})


@router.delete("/{org_id}/ca-relationships/{rel_id}", response_model=CARelOut)
def revoke_ca(org_id: uuid.UUID, rel_id: uuid.UUID, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ctx = _path_ctx(org_id, user, db, "ca:manage")
    if ctx.via_ca:
        raise HTTPException(403, "Not available through CA access")
    rel = db.scalar(select(CAClientRelationship).where(CAClientRelationship.id == rel_id, (CAClientRelationship.client_organization_id == org_id)
                                                       | (CAClientRelationship.ca_organization_id == org_id)))
    if not rel:
        raise HTTPException(404, "Relationship not found")
    rel.authorisation_status, rel.revoked_at = "revoked", datetime.now(timezone.utc)
    audit(db, "ca.revoke", user_id=user.id, org_id=org_id, entity_type="ca_relationship", entity_id=rel.id, ip=client_ip(request))
    db.commit()
    return rel


# ---------------------------------------------------------------- data export and deletion
@router.get("/{org_id}/export")
def export_org(org_id: uuid.UUID, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Everything VyaparAI holds for the organisation, as a zip: one JSON file per table plus the original documents."""
    from fastapi.responses import Response

    from app.services.data_controls import build_export

    ctx = _path_ctx(org_id, user, db, "settings:manage")
    if ctx.via_ca:
        raise HTTPException(403, "Only the organisation itself can export its data")
    data = build_export(db, ctx.org)
    audit(db, "org.export", user_id=user.id, org_id=org_id, ip=client_ip(request), details={"bytes": len(data)})
    db.commit()
    name = "".join(c if c.isalnum() else "-" for c in ctx.org.name)[:40].strip("-") or "organisation"
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="vyaparai-{name}-export.zip"'})


@router.delete("/{org_id}")
def delete_org(org_id: uuid.UUID, body: DeleteOrgIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Permanently delete the organisation, its records and its stored files. The append-only audit
    trail keeps a record that the deletion happened (no document contents)."""
    from app.services.data_controls import delete_organisation

    ctx = _path_ctx(org_id, user, db)
    if ctx.via_ca or ctx.role not in ("org_owner", "ca_admin"):
        raise HTTPException(403, "Only an owner can delete the organisation")
    if body.confirm_name.strip() != ctx.org.name:
        raise HTTPException(422, "Type the organisation's exact name to confirm")
    counts = delete_organisation(db, ctx.org)
    audit(db, "org.deleted", user_id=user.id, org_id=org_id, ip=client_ip(request), details=counts)
    db.commit()
    return {"deleted": True, **counts}
