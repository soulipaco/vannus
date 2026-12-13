"""Local identity (DESIGN §7.6): a bearer token maps to a principal and roles
(``estate/principals.yml``); roles map to visible estate schemas
(``estate/grants.yml``). Both files are synthetic package data.
"""

from __future__ import annotations

import hmac
import hashlib
from dataclasses import dataclass, field

import yaml

from vannus.config import Config
from vannus.store import read_package_text


@dataclass(frozen=True)
class Principal:
    name: str
    roles: list[str] = field(default_factory=list)
    team: str | None = None


EVAL_TEAM = "evaluation"  # the team of the evaluation principal (gate and measurement traffic)


class LocalAuth:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        raw = yaml.safe_load(read_package_text(cfg.estate_package, "principals.yml")) or {}
        self._principals = {
            token: Principal(entry["principal"], list(entry.get("roles") or []), entry.get("team"))
            for token, entry in raw.items()
        }
        grants = yaml.safe_load(read_package_text(cfg.estate_package, "grants.yml")) or {}
        self._grants = {role: list(schemas or []) for role, schemas in grants.items()}

    def resolve(self, token: str | None) -> Principal | None:
        if not isinstance(token, str) or not token:
            return None
        for known, principal in self._principals.items():
            if hmac.compare_digest(known.encode(), token.encode()):
                return principal
        return None

    def schemas(self, principal: Principal) -> set[str]:
        out: set[str] = set()
        for role in principal.roles:
            out.update(self._grants.get(role, []))
        return out

    def team(self, principal: Principal) -> str:
        """The smallest unit stored with usage and notes: the principal's
        ``team`` from ``principals.yml``, else its first role. No person is
        ever stored in ``harvest``."""
        if principal.team:
            return principal.team
        return principal.roles[0] if principal.roles else "unassigned"

    def principal_names(self) -> set[str]:
        return {p.name for p in self._principals.values()}

    def principal_by_name(self, name: str) -> Principal | None:
        for p in self._principals.values():
            if p.name == name:
                return p
        return None


def pseudonym(key: bytes, *parts: str) -> str:
    return hmac.new(key, "|".join(parts).encode("utf-8"), hashlib.sha256).hexdigest()[:16]


__all__ = ["LocalAuth", "Principal", "pseudonym", "EVAL_TEAM"]
