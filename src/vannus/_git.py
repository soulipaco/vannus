"""Minimal Git plumbing for the knowledge repository and the estate repository.

Every commit passes its author on the command line and never reads or
changes the user's Git configuration (global and system files are skipped).
Commit dates come from the caller's clock, so a run with a fixed clock gives
the same commit ids.
"""

from __future__ import annotations

import os
import subprocess
from datetime import datetime
from pathlib import Path

AUTHOR = ["-c", "user.name=vannus-publisher", "-c", "user.email=publisher@vannus.invalid"]
_SAFE = ["-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", "-c", "init.defaultBranch=main",
         "-c", "safe.directory=*"]  # Unity Catalog volumes are owned by another uid on serverless


def _env(when: datetime | None) -> dict[str, str]:
    env = dict(os.environ)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_TERMINAL_PROMPT"] = "0"
    if when is not None:
        stamp = when.strftime("%Y-%m-%dT%H:%M:%S") + "+0000"
        env["GIT_AUTHOR_DATE"] = stamp
        env["GIT_COMMITTER_DATE"] = stamp
    return env


def git(repo: Path, *args: str, when: datetime | None = None) -> str:
    proc = subprocess.run(
        ["git", *_SAFE, *AUTHOR, *args],
        cwd=str(repo),
        env=_env(when),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    if not (repo / ".git").exists():
        git(repo, "init", "-q")


def commit_all(repo: Path, message: str, when: datetime | None = None) -> str:
    """Stage everything in ``repo`` and commit (empty commits allowed).
    Returns the new commit id."""
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, when=when)
    return git(repo, "rev-parse", "HEAD")


def head(repo: Path) -> str | None:
    try:
        return git(repo, "rev-parse", "HEAD")
    except RuntimeError:
        return None


def commit_exists(repo: Path, commit: str) -> bool:
    try:
        git(repo, "cat-file", "-e", f"{commit}^{{commit}}")
        return True
    except RuntimeError:
        return False


def files_in_commit(repo: Path, commit: str) -> list[str]:
    out = git(repo, "ls-tree", "-r", "--name-only", commit)
    return [line for line in out.splitlines() if line]
