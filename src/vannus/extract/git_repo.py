"""Build-plane extractor: the estate's Git repository.

Nodes: one ``Repository`` (``repo:estate_repo``), one ``CodeUnit`` per table
the SQL creates (``code:estate_repo/estate.sql#<schema.table>``) and one
``Job`` (``job:estate_build``, the build that runs the file). Edges:
``CodeUnit DEFINED_IN Repository``, ``Job DEFINED_IN Repository``,
``CodeUnit WRITES Table``.
"""

from __future__ import annotations

import re

from vannus import _git
from vannus._util import sha256_hex
from vannus.config import Config
from vannus.extract.model import Observed, ObservedEdge
from vannus.ontology.graph import edge_id, table_id
from vannus.store import split_statements

REPO_ID = "repo:estate_repo"
JOB_ID = "job:estate_build"
_CREATE = re.compile(r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?TABLE\s+\{estate\}\.(\w+\.\w+)", re.I)


def read_estate_sql(cfg: Config) -> tuple[str | None, str | None]:
    """(text of estate.sql, head commit) or (None, None) without a repository."""
    repo = cfg.estate_repo_dir
    path = repo / "estate.sql"
    if not path.exists():
        return None, None
    return path.read_text(encoding="utf-8"), _git.head(repo)


def extract_git(cfg: Config, sql_text: str | None, commit: str | None) -> tuple[list[Observed], list[ObservedEdge]]:
    if sql_text is None:
        return [], []
    ref = f"estate_repo@{commit}"
    nodes = [
        Observed(REPO_ID, "Repository", "estate_repo", {"path": "estate_repo", "head": commit}, "git", ref, "extract.git_repo"),
        Observed(JOB_ID, "Job", "estate_build", {"runs": "estate.sql"}, "git", f"{ref}:estate.sql", "extract.git_repo"),
    ]
    edges = [ObservedEdge(edge_id(JOB_ID, "DEFINED_IN", REPO_ID), JOB_ID, "DEFINED_IN", REPO_ID, None,
                          "git", f"{ref}:estate.sql", "extract.git_repo")]
    for i, stmt in enumerate(split_statements(sql_text)):
        m = _CREATE.match(stmt)
        if not m:
            continue
        st = m.group(1)
        cid = f"code:estate_repo/estate.sql#{st}"
        nodes.append(Observed(cid, "CodeUnit", f"estate.sql#{st}",
                              {"path": "estate.sql", "statement": i, "sha256": sha256_hex(stmt)[:16]},
                              "git", f"{ref}:estate.sql#stmt{i}", "extract.git_repo"))
        edges.append(ObservedEdge(edge_id(cid, "DEFINED_IN", REPO_ID), cid, "DEFINED_IN", REPO_ID, None,
                                  "git", f"{ref}:estate.sql#stmt{i}", "extract.git_repo"))
        tid = table_id(cfg, st)
        edges.append(ObservedEdge(edge_id(cid, "WRITES", tid), cid, "WRITES", tid, None,
                                  "git", f"{ref}:estate.sql#stmt{i}", "extract.git_repo"))
    return nodes, edges
