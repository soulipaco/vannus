"""Storage backends (phase 2).

``duckdb`` (the default) is ``vannus.store.Store``; ``databricks`` is
``vannus.backend.databricks.DatabricksStore``, which runs every statement on a
SQL warehouse through the Statement Execution API. ``vannus.store.open_store``
chooses by ``backend`` in the configuration. Both expose the same methods:
``query``, ``execute``, ``executemany``, ``scalar``, ``transaction``,
``executor``, ``prepare`` and ``close``.
"""

BACKENDS = ("duckdb", "databricks")

__all__ = ["BACKENDS"]
