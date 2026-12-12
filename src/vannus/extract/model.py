"""What an extractor reports: observed nodes and edges with their provenance."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Observed:
    node_id: str
    kind: str
    name: str
    props: dict[str, Any] | None
    source_system: str  # estate_catalog | sql_parse | git | metric_contract
    source_ref: str     # a pointer, never content
    extractor: str


@dataclass(frozen=True)
class ObservedEdge:
    edge_id: str
    src_id: str
    rel: str
    dst_id: str
    props: dict[str, Any] | None
    source_system: str
    source_ref: str
    extractor: str
