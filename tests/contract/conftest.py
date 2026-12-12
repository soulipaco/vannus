"""Independent, fresh phase 1a setup. Collection needs only pytest and Python."""

import json
import re
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import pytest


FIXTURES = Path(__file__).resolve().parent / "fixtures"


@dataclass
class Rig:
    root: Path
    cfg: object
    store: object
    server: object
    refs: dict = field(default_factory=dict)

    @cached_property
    def tasks(self):
        from vannus.bench import load_tasks

        return {task.task_id: task for task in load_tasks()}

    def run(self, task_id):
        from vannus.client.runner import run_task

        return run_task(self.server, "tok-analyst", self.tasks[task_id])

    def query(self, sql, *params):
        return self.store.query(sql.format(catalog=self.cfg.catalog), list(params))

    def asset(self, node_id, token="tok-analyst"):
        return self.server.call("get_asset", {"node_id": node_id}, token)

    def search(self, query):
        return self.server.call("search_context", {"query": query, "limit": 20}, "tok-analyst")

    def submit(self, note):
        return self.server.call("submit_note", note, token="tok-analyst")

    def resolve(self, text):
        from vannus.harvest.workref import issue_work_ref

        def replace(match):
            key = match[1]
            if key not in self.refs:
                self.refs[key] = issue_work_ref(self.store, "analyst1", "analysis")
            return self.refs[key]

        return re.sub(r"\{work_ref:(\d+)\}", replace, text)

    def jsonl(self, name):
        path = self.root / name
        text = (FIXTURES / name).read_text(encoding="utf-8")
        path.write_text(self.resolve(text), encoding="utf-8")
        return path

    def notes(self, name, count=None):
        data = json.loads((FIXTURES / "notes.json").read_text(encoding="utf-8"))
        # Issue references only for notes actually used by this test.
        return json.loads(self.resolve(json.dumps(data[name][:count])))

    def ingest(self, name):
        from vannus.harvest.receipts import ingest_receipts

        if name == "T4":
            return ingest_receipts(self.store, self.jsonl("receipts.jsonl"))
        for note in self.notes(name):
            result = self.submit(note)
            assert result["status"] == "accepted" and not result["rejected_claims"], result

    def current(self):
        from vannus.loop.release import current_release

        return current_release(self.store)

    def show(self, proposal):
        from vannus.loop.review import show

        return show(self.store, proposal)

    def drafts(self, *names):
        """Locate proposals by their contents, independent of proposer order."""
        from vannus.loop.proposer import propose
        from vannus.loop.signals import collect_signals

        for name in names:
            self.ingest(name)
        collect_signals(self.store, self.cfg)
        proposals = propose(self.store, self.cfg)
        found = {}
        for proposal in proposals:
            for fact in self.show(proposal)["bundle"]["facts"]:
                for name in names:
                    if name == "T4":
                        matches = fact["predicate"] == "join_role"
                    else:
                        claim = self.notes(name)[0]["claims"][0]
                        matches = all(fact[k] == claim[k] for k in (
                            "about", "predicate", "value", "qualifiers", "domain"
                        ))
                    if matches:
                        found[name] = proposal
        assert found.keys() == set(names), (names, found, proposals)
        return found

    def draft(self, name):
        return self.drafts(name)[name]

    def gate(self, proposal):
        from vannus.loop.gate import run_gate

        result = run_gate(self.store, self.cfg, proposal)
        assert result.passed, result.reasons
        return result

    def approve(self, proposal):
        from vannus.loop.review import approve

        approve(self.store, proposal, self.show(proposal)["digest"], "reviewer")

    def publish_draft(self, proposal):
        from vannus.loop.release import publish
        from vannus.loop.review import rebase

        if self.show(proposal)["bundle"]["base_release_id"] != self.current():
            rebase(self.store, proposal)
        self.gate(proposal)
        self.approve(proposal)
        release = publish(self.store, self.cfg, proposal)
        assert self.current() == release
        return release

    def publish(self, name):
        proposal = self.draft(name)
        release = self.publish_draft(proposal)
        [fact_id] = self.show(proposal)["fact_ids"]
        return release, fact_id


@pytest.fixture
def make_rig(tmp_path, monkeypatch):
    from vannus.config import load_config
    from vannus.estate.build import build_estate
    from vannus.extract import extract_all
    from vannus.server.auth import LocalAuth
    from vannus.server.tools import ContextServer
    from vannus.store import init_store, open_store

    monkeypatch.chdir(tmp_path)
    for key in ("VANNUS_CONFIG", "VANNUS_CATALOG"):
        monkeypatch.delenv(key, raising=False)

    def create(directory="data", **overrides):
        tmp = tmp_path / directory
        tmp.mkdir()
        cfg = load_config(None, data_dir=tmp, **overrides)
        build_estate(cfg)
        store = open_store(cfg)
        init_store(store, cfg)
        extract_all(store, cfg)
        server = ContextServer(store, cfg, LocalAuth(cfg))
        return Rig(tmp, cfg, store, server)

    return create


@pytest.fixture
def rig(make_rig):
    return make_rig()
