---
name: vannus
description: Use before writing or running SQL against the data estate, or when answering a question about its tables, columns or metrics. Look things up in Vannus first, and leave a note or a gap for the team when you learn something.
---

# Vannus: look it up first, leave what you learned

Vannus holds what your team knows about the data estate: the tables, columns, joins and metric definitions observed on the platform, and the facts reviewers have approved. Every item says whether it is observed or asserted, which release it comes from and when it was last verified. Your identity comes from your connection; never pass a user, role or channel.

## Before you write SQL

1. Call `search_context` with the words of the question: the metric, the tables, the business terms.
2. Call `get_asset` on the metric and on every table you plan to use. Read the approved facts as well as the columns and edges. A fact applies to your work when its domain matches it.
3. Follow approved facts unless the data contradicts them. If it does, say so in a note.
4. If Vannus has nothing approved about something you need, it says so plainly and logs a gap. Do not fill the hole silently: work it out from the data and state what you assumed.

## While you work

- Run SQL only through the SQL tool you were given. Read-only; the estate's tables are named `<schema>.<table>`.
- Check the assumptions your answer depends on against the data. When a result surprises you, find out why before you report it.

## When you learn something

Leave a note with `submit_note` when you learned something about the data that the next person would want to know and Vannus did not tell you.

- One claim per thing learned. `about` holds the Vannus ids it is about (`table:<catalog>.<schema>.<table>`, `column:<catalog>.<schema>.<table>.<column>`, `metric:<name>`, or an edge id `edge:<from id>|<REL>|<to id>` as `get_asset` returns it).
- `predicate` comes from the list in the tool's schema; `value` is its value; `domain` is the business area the claim holds for; `statement` is one plain sentence of at most 300 characters; `how_known` says how you know.
- If a short `SELECT` proves the claim, add it as `check_sql`: it returns true when the claim holds and writes the catalog as `{estate}` (for example `{estate}.<schema>.<table>`).
- Put the work reference you were given in `work_ref`.
- If what you learned fits none of the predicates, leave it as a gap in the note instead.

Each predicate takes one shape. Ids are written as `get_asset` returns them; `<…>` marks a part you fill in.

| Predicate | `about` holds | `value` | Example |
|---|---|---|---|
| `unit` | one or more column ids | the unit the column's numbers are stored in | `about: ["column:<catalog>.<schema>.<table>.<column>"]`, `value: "kg"` |
| `superseded_by` | exactly one table id: the table no longer to use | the id of the table to use instead | `about: ["table:<catalog>.<schema>.<old table>"]`, `value: "table:<catalog>.<schema>.<new table>"` |
| `unique_key` | exactly one table id, optionally with column ids of that same table | the bare name of the column that identifies one row of the table | `about: ["table:<catalog>.<schema>.<table>"]`, `value: "<column>"` |
| `join_role` | exactly one `JOINS_WITH` edge id | `filter_only`: the other table only selects which rows of the edge's source table count, and is not joined in | `about: [<edge id>]`, `value: "filter_only"`, `qualifiers: {"metric": "metric:<name>"}`; the edge id is shown below the table |
| `soft_delete_column` | exactly one table id | the bare name of the column whose set value marks a row as removed | `about: ["table:<catalog>.<schema>.<table>"]`, `value: "<column>"` |
| `fiscal_year_start` | exactly one date column id | the month and day the business year starts on, as `MM-DD` | `about: ["column:<catalog>.<schema>.<table>.<date column>"]`, `value: "07-01"` |
| `excluded_values` | exactly one column id | a JSON array, written as a string, of the column's values whose rows are left out of metrics over its table | `about: ["column:<catalog>.<schema>.<table>.<column>"]`, `value: "[\"A\",\"B\"]"`; add `qualifiers: {"metric": "metric:<name>"}` if it holds for one metric only |
| `value_alias` | exactly one column id | the value in use now; `qualifiers.alias` holds an earlier value that means the same | `about: ["column:<catalog>.<schema>.<table>.<column>"]`, `value: "<value now>"`, `qualifiers: {"alias": "<earlier value>"}` |
| `net_of` | exactly one metric id | the bare name of a column on the metric's measure table whose value is taken off the measure | `about: ["metric:<name>"]`, `value: "<column>"` |

An edge id has the form `edge:table:<catalog>.<schema>.<from table>|JOINS_WITH|table:<catalog>.<schema>.<to table>`; copy it from the `edges` that `get_asset` returns.

`qualifiers` may hold `metric`, a metric id: `join_role` and `excluded_values` use it to limit the claim to one metric. `value_alias` needs `alias` instead. Leave it empty otherwise. A claim that does not fit its shape comes back in `rejected_claims` with reason `invalid_shape` and a hint: correct it and send it again.

Call `report_gap` when you needed something and Vannus did not have it, even if you then worked it out yourself. Include the work reference.

Never put personal data, credentials or query results in a note or a gap. Your client may show you the note before it is sent.
