"""Optional bearer tokens with roles. Off unless `SENTINEL_TOKENS` is set.

    SENTINEL_TOKENS="<token>:<viewer|operator|approver>:<name>,..."

Tokens are static shared secrets: enough to stop anonymous changes, not a replacement for
single sign-on. They must travel over TLS or stay on the local machine.
"""

import hmac
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request

ROLES = ("viewer", "operator", "approver")  # each may do everything the ones before it may


@dataclass(frozen=True)
class Caller:
    role: str
    name: str


def parse_tokens(value: str) -> dict[str, Caller]:
    """Errors name the entry by position: the value itself is a secret."""
    tokens: dict[str, Caller] = {}
    for number, entry in enumerate(filter(None, (e.strip() for e in value.split(","))), start=1):
        parts = [p.strip() for p in entry.split(":")]
        if len(parts) != 3 or not all(parts) or parts[1] not in ROLES or parts[0] in tokens:
            raise ValueError(f"SENTINEL_TOKENS entry {number} must be a unique token:role:name "
                             f"with role one of {', '.join(ROLES)}.")
        tokens[parts[0]] = Caller(parts[1], parts[2])
    if value.strip() and not tokens:  # asked for sign-in, so never start without it
        raise ValueError("SENTINEL_TOKENS is set but holds no token:role:name entry.")
    return tokens


def guard(tokens: dict[str, Caller], role: str):
    """A dependency that yields the caller, or None when tokens are off."""

    def check(request: Request) -> Caller | None:
        if not tokens:
            return None
        scheme, _, given = request.headers.get("authorization", "").partition(" ")
        caller = None
        for token, candidate in tokens.items():  # compare them all, in constant time each
            if hmac.compare_digest(token.encode(), given.strip().encode()):
                caller = candidate
        if scheme.lower() != "bearer" or caller is None:
            raise HTTPException(401, "A valid bearer token is required.",
                                headers={"WWW-Authenticate": "Bearer"})
        if ROLES.index(caller.role) < ROLES.index(role):
            raise HTTPException(403, f"This needs the {role} role.")
        return caller

    return Depends(check)
