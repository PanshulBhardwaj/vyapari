"""Role → permission mapping. Checked server-side on every protected endpoint."""
from app.models import Role

ALL = {
    "invoice:read", "invoice:upload", "invoice:review", "invoice:confirm",
    "gst:read", "gst:write", "vendor:read", "analytics:read", "export",
    "assistant:use", "members:read", "members:manage", "settings:manage",
    "audit:read", "ca:manage", "payment:write",
}

ROLE_PERMISSIONS: dict[Role, set[str]] = {
    Role.org_owner: ALL,
    Role.org_admin: ALL - {"ca:manage"},
    Role.employee: {"invoice:read", "invoice:upload", "invoice:review", "gst:read", "vendor:read", "analytics:read", "assistant:use", "members:read"},
    Role.client_reviewer: {"invoice:read", "invoice:review", "gst:read", "vendor:read", "analytics:read", "assistant:use"},
    Role.ca_admin: ALL,
    Role.ca_staff: {"invoice:read", "invoice:upload", "invoice:review", "invoice:confirm", "gst:read", "gst:write", "vendor:read", "analytics:read", "export", "assistant:use", "members:read"},
}

# What a CA firm member can do inside an authorised client organisation, by scope.
CA_SCOPE_PERMISSIONS: dict[str, set[str]] = {
    "read": {"invoice:read", "gst:read", "vendor:read", "analytics:read", "assistant:use"},
    "review": {"invoice:read", "invoice:upload", "invoice:review", "invoice:confirm", "gst:read", "gst:write", "vendor:read", "analytics:read", "assistant:use", "export"},
    "full": {"invoice:read", "invoice:upload", "invoice:review", "invoice:confirm", "gst:read", "gst:write", "vendor:read", "analytics:read", "assistant:use", "export", "payment:write"},
}

# Roles an inviter is allowed to assign. Nobody can create an owner through the API.
ASSIGNABLE_ROLES: dict[Role, set[Role]] = {
    Role.org_owner: {Role.org_admin, Role.employee, Role.client_reviewer, Role.ca_admin, Role.ca_staff},
    Role.org_admin: {Role.employee, Role.client_reviewer, Role.ca_staff},
    Role.ca_admin: {Role.ca_staff, Role.ca_admin},
}
