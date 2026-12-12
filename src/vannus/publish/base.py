"""The publisher adapter interface (DESIGN §4.1). Phase 1 defines the
interface only; no adapter writes outside the local knowledge repository.

At work, adapters publish a release's approved facts to Unity Catalog
comments and governed tags first, later to Pages and metric views. Their
implementation is expected to change; the record and this interface do not.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Release:
    release_id: str
    fact_ids: list[str]
    git_commit: str | None = None


@dataclass(frozen=True)
class PublishReport:
    target: str
    published: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


class Publisher(Protocol):
    target: str

    def publish(self, release: Release) -> PublishReport:  # pragma: no cover - interface
        ...


__all__ = ["Publisher", "Release", "PublishReport"]
