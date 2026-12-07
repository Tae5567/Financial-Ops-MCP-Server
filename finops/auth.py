# Authentication and authorisation 
import hashlib
import json
import secrets
from dataclasses import dataclass

from finops.db import PROJECT_ROOT
from finops.errors import PermissionDenied, Unauthenticated

PRINCIPALS_PATH = PROJECT_ROOT / "data" / "principals.json"

# Role -> permissions. Each role includes everything the role before it can do.
ROLE_PERMISSIONS: dict[str, frozenset[str]] = {}
ROLE_PERMISSIONS["viewer"] = frozenset({"transactions:read", "settlements:read", "merchants:read"})
ROLE_PERMISSIONS["analyst"] = ROLE_PERMISSIONS["viewer"] | {"reconciliation:run", "cases:propose"}
ROLE_PERMISSIONS["ops_manager"] = ROLE_PERMISSIONS["analyst"] | {"cases:approve"}


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: str
    merchant_scope: frozenset[str] | None  # None = all merchants

    @property
    def permissions(self) -> frozenset[str]:
        return ROLE_PERMISSIONS[self.role]

    def can(self, permission: str) -> bool:
        return permission in self.permissions


def hash_key(api_key: str) -> str:
    # SHA-256 is fine here because keys are long random tokens. Human-chosen
    # passwords would need a slow hash (bcrypt/argon2) instead.
    return hashlib.sha256(api_key.encode()).hexdigest()


def _load() -> dict:
    if not PRINCIPALS_PATH.exists():
        return {}
    return json.loads(PRINCIPALS_PATH.read_text(encoding="utf-8"))


def authenticate(api_key: str | None) -> Principal:
    """Turn an API key into a Principal, or refuse. Re-read every call, so revoking works instantly."""
    if not api_key:
        raise Unauthenticated("No API key provided. Set FINOPS_API_KEY in the MCP client's "
                              "server configuration.")
    record = _load().get(hash_key(api_key))
    if record is None or not record.get("active", False):
        raise Unauthenticated("API key is not recognised or has been revoked.")
    scope = record.get("merchant_scope")
    return Principal(user_id=record["user_id"], role=record["role"],
                     merchant_scope=frozenset(scope) if scope else None)


def authorize(principal: Principal, permission: str, merchant_id: str | None) -> None:
    """Raise PermissionDenied unless the principal may use `permission` on `merchant_id`."""
    if not principal.can(permission):
        raise PermissionDenied(f"Role '{principal.role}' does not have permission '{permission}'.")
    if principal.merchant_scope is not None:
        allowed = ", ".join(sorted(principal.merchant_scope))
        if merchant_id is None:
            raise PermissionDenied(f"Your access is limited to merchants {allowed}; "
                                   "pass merchant_id explicitly.")
        if merchant_id not in principal.merchant_scope:
            raise PermissionDenied(f"Your access is limited to merchants {allowed}; "
                                   f"{merchant_id} is outside your scope.")


def create_key(user_id: str, role: str, merchant_scope: list[str] | None = None) -> str:
    """Create a new API key. Returns the plain key ONCE; only its hash is stored."""
    if role not in ROLE_PERMISSIONS:
        raise ValueError(f"Unknown role '{role}'. Choose from {sorted(ROLE_PERMISSIONS)}")
    api_key = "fo_" + secrets.token_urlsafe(32)
    data = _load()
    data[hash_key(api_key)] = {"user_id": user_id, "role": role,
                               "merchant_scope": merchant_scope, "active": True}
    PRINCIPALS_PATH.parent.mkdir(exist_ok=True)
    PRINCIPALS_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return api_key


def revoke_user(user_id: str) -> int:
    """Deactivate every key belonging to user_id. Returns how many were revoked."""
    data = _load()
    n = 0
    for record in data.values():
        if record["user_id"] == user_id and record["active"]:
            record["active"] = False
            n += 1
    PRINCIPALS_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return n