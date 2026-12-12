# Phase 1a contract

Run from the product root with Python 3.11 or later. Collection needs pytest. Execution also needs the installed Vannus package and Git.

```sh
python tests/contract/check_fixtures.py
python -m pytest tests/contract --collect-only -q
uv run pytest tests/contract
```

Each behaviour builds its own temporary estate and store. B26 builds two. The task values in `fixtures/expected.json` are fixed at scale 1. The tests issue each numbered work reference once per store. The unissued receipt deliberately carries a literal reference. Only B01 scans source files, during execution.

The learning sequence publishes the key correction before replacing the dimension. The competing sales claim is submitted after the sales unit has been published, so the gate can check it against an approved fact. B25 edits a valid plan into another valid plan. The fixture checker separately verifies that `invalid-plan.toml` parses but violates the minimum run count.

## Negative controls

| Behaviour | Test | Wrong implementation caught |
| --- | --- | --- |
| B01 | `test_b01_catalog_is_configuration` | Creates some tables under the default catalog, hard-codes it outside configuration, or accepts an invalid name. |
| B02 | `test_b02_baseline_is_wrong` | Scores its own incorrect answers as passes or counts the duplicated green orders only once at genesis. |
| B03 | `test_b03_extraction_is_observed_and_idempotent` | Skips a measure edge, labels an observed column as asserted, or closes and recreates rows on repeat extraction. |
| B04 | `test_b04_linking_without_guessing` | Matches a receipt by check ID alone, counts duplicate lines as accepted, or creates another row on replay. |
| B05 | `test_b05_verified_correction_drafts_a_fact` | Infers an unqualified join rewrite from the reviewed correction or attaches it to the table instead of the join. |
| B06 | `test_b06_draft_is_invisible` | Leaks an unpublished draft into asset facts, search results or P4 execution. |
| B07 | `test_b07_gate_replays_with_controls` | Passes a candidate without replaying C1, changes unrelated SQL or uses held-out cases in the gate. |
| B08 | `test_b08_gate_rejects_harmful_candidate` | Reuses a fact ID after dropping its metric qualifier or misses the resulting C1 change from 4 to 2. |
| B09 | `test_b09_rejection_has_no_effect` | Moves stable or applies a gated proposal despite an explicit rejection. |
| B10 | `test_b10_approval_binds_to_digest` | Records a decision for a different digest or lets an earlier approval authorize a revised bundle. |
| B11 | `test_b11_publish_changes_next_task` | Records a commit without the fact file or fixes P4 without applying the same fact to H4. |
| B12 | `test_b12_stale_base_refuses` | Publishes from an obsolete base, mutates state during refusal or refuses a newly approved rebase. |
| B13 | `test_b13_unrelated_fact_changes_nothing` | Rewrites sales SQL in response to an inventory-only fact, even when values happen to agree. |
| B14 | `test_b14_every_trap_can_be_learned` | Learns each trap in isolation but loses a prior fix, mishandles zero on P2 or misses the combined H6 correction. |
| B15 | `test_b15_support_thresholds_hold` | Promotes one unchecked note to eligible or silently drops weak evidence. |
| B16 | `test_b16_rollback_restores` | Rolls back to genesis and discards T5 along with T4. |
| B17 | `test_b17_stop_is_immediate_and_separate` | Caches a stopped fact, creates a release to stop it or fails to restore it on lift. |
| B18 | `test_b18_change_makes_facts_stale` | Continues serving a key after its column is renamed or keeps joining on the old column. |
| B19 | `test_b19_failed_check_makes_facts_stale` | Checks only schema existence and leaves a fact approved after its data check turns false. |
| B20 | `test_b20_denied_equals_absent` | Distinguishes blocked from missing assets, leaks finance IDs via search or denies a granted reader. |
| B21 | `test_b21_no_caller_chosen_identity_or_channel` | Accepts an identity or channel override on even one of the four tools. |
| B22 | `test_b22_disagreement_is_data` | Treats units as global, applies the finance unit to sales or approves conflicting units within sales. |
| B23 | `test_b23_level_one_stores_no_content` | Stores part of a rejected request, copies raw content to another table or exposes a requester in a shared schema. |
| B24 | `test_b24_secrets_never_land` | Redacts the note response but logs the original statement, query or connection password. |
| B25 | `test_b25_held_out_discipline` | Permits an unplanned run, ignores an edited plan or reuses a consumed task after the original plan is restored. |
| B26 | `test_b26_determinism` | Derives fact IDs from random work references or varies SQL or values between otherwise identical fresh runs. |
