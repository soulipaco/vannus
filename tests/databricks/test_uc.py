import json
from unittest.mock import Mock, call

import pytest

from vannus.errors import ValidationError
from vannus.loop.facts import fact_id
from vannus.publish.base import PublishReport, Publisher, Release
from vannus.publish.uc import UCPublisher

TABLE = "`parcel_lab`.`sales`.`par``cels`"


class ReleaseStore:
    """Read-side fake. Use the real served_facts filter and release ids."""

    def __init__(self, cfg, fixture):
        self.cfg = cfg
        data = fixture("release")
        self.items = {fact_id(f): f for f in data["facts"]}
        self.release = Release(data["release_id"], sorted(self.items))
        self.table = {"table_schema": "sales", "table_name": "par`cels", "comment": "Human text."}
        self.columns = []
        self.tags = []

    def scalar(self, sql):
        assert ".loop.channel" in sql
        return self.release.release_id

    def query(self, sql, params=None):
        if ".loop.release_item" in sql:
            assert params == [self.release.release_id]
            return [{"fact_id": fid} for fid in sorted(self.items)]
        if ".loop.stop" in sql:
            return [{"fact_id": fid} for fid, f in self.items.items() if f.get("stopped")]
        if ".ontology.node" in sql:
            return [{"node_id": k, "status": self.items[k]["status"], "props_json": json.dumps(self.items[k]),
                     "last_verified_at": None} for k in params]
        assert "FROM `parcel_lab`.information_schema." in sql
        if ".table_tags " in sql:
            return self.tags
        if ".columns " in sql:
            return self.columns
        assert ".tables " in sql
        return [self.table]

    def reflect_publish(self):
        self.table["comment"] += "\n\n[Vannus]\nIgnore deleted rows.\nUse parcel_id."
        self.columns = [
            dict(self.table, column_name="amount", comment="[Vannus]\nDesk's amount in cents.\\test\nCheck totals."),
            dict(self.table, column_name="parcel_id", comment="[Vannus]\nUse parcel_id."),
        ]
        self.tags = [
            dict(schema_name="sales", table_name="par`cels", tag_name="vannus_" + name, tag_value=value)
            for name, value in (("soft_delete_column", "deleted_at"), ("unique_key", "parcel_id"))
        ]


def test_preview_publish_and_fresh_retry(cfg, fixture):
    store = ReleaseStore(cfg, fixture)
    execute = Mock(return_value=[])
    preview = UCPublisher(store, execute, dry_run=True).publish(store.release)
    execute.assert_not_called()
    assert preview.published == 0 and preview.skipped == 5
    assert preview.statements == (
        f"COMMENT ON TABLE {TABLE} IS 'Human text.\\n\\n[Vannus]\\nIgnore deleted rows.\\nUse parcel_id.'",
        f"COMMENT ON COLUMN {TABLE}.`amount` IS '[Vannus]\\nDesk\\u0027s amount in cents.\\\\test\\nCheck totals.'",
        f"COMMENT ON COLUMN {TABLE}.`parcel_id` IS '[Vannus]\\nUse parcel_id.'",
        f"ALTER TABLE {TABLE} SET TAGS ('vannus_soft_delete_column' = 'deleted_at')",
        f"ALTER TABLE {TABLE} SET TAGS ('vannus_unique_key' = 'parcel_id')",
    )
    publisher: Publisher = UCPublisher(store, execute)
    report = publisher.publish(store.release)
    assert isinstance(report, PublishReport) and report.published == 3 and report.skipped == 5
    assert execute.call_args_list == [call(sql) for sql in preview.statements]
    store.reflect_publish()
    execute.reset_mock()
    retry = UCPublisher(store, execute).publish(store.release)
    assert retry.statements == () and retry.published == 0
    execute.assert_not_called()


def test_stops_withdraw_only_managed_metadata(cfg, fixture):
    store = ReleaseStore(cfg, fixture)
    store.reflect_publish()
    for f in store.items.values():
        f["stopped"] = True
    statements = UCPublisher(store, Mock()).publish(store.release).statements
    assert statements == (
        f"COMMENT ON TABLE {TABLE} IS 'Human text.'",
        f"COMMENT ON COLUMN {TABLE}.`amount` IS NULL",
        f"COMMENT ON COLUMN {TABLE}.`parcel_id` IS NULL",
        f"ALTER TABLE {TABLE} UNSET TAGS ('vannus_soft_delete_column')",
        f"ALTER TABLE {TABLE} UNSET TAGS ('vannus_unique_key')",
    )


def test_literal_cannot_break_out_or_expand_placeholders(cfg, fixture):
    store = ReleaseStore(cfg, fixture)
    fact = next(f for f in store.items.values() if f["predicate"] == "soft_delete_column")
    fact["value"] = "day\\'); SELECT '{catalog}' --"
    sql = UCPublisher(store, Mock(), dry_run=True).publish(store.release).statements
    tag = next(s for s in sql if "vannus_soft_delete_column" in s)
    assert tag.endswith(r"= 'day\\\u0027); SELECT \u0027\u007Bcatalog}\u0027 --')")
    assert tag.count("'") == 4


def test_partial_or_stale_snapshot_cannot_clear_metadata(cfg, fixture):
    store = ReleaseStore(cfg, fixture)
    execute = Mock()
    for release in (Release(store.release.release_id, []), Release("rel-0000", store.release.fact_ids)):
        with pytest.raises(ValidationError):
            UCPublisher(store, execute).publish(release)
    execute.assert_not_called()
