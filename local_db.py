"""Local (DuckDB) connector for the VDA Data Quality Cockpit.

Used automatically by app.py when DATABRICKS_HOST is not set (i.e. outside the
Databricks deployment). The DuckDB file is attached under the name `workspace`,
so all three-part table references (workspace.vda_dq.findings_c, ...) resolve
unchanged - the app's SQL works on both engines with one addition: a `to_date`
macro (Databricks SQL function that DuckDB lacks).

q / qlive / execute mirror the Databricks variants in app.py, including the
named :parameter placeholders and the streamlit caching behaviour.
"""
import os
import re

import duckdb
import pandas as pd

try:
    import streamlit as st
except Exception:  # usable without streamlit (e.g. tests)
    st = None

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("COCKPIT_DB", os.path.join(HERE, "cockpit_data.duckdb"))

_conn = None


def ensure_db():
    """Create the demo database from the dummy-data generator on first run."""
    if not os.path.exists(DB_PATH):
        import make_dummy_data
        make_dummy_data.build(DB_PATH)


def connection():
    global _conn
    if _conn is None:
        ensure_db()
        _conn = duckdb.connect()
        _conn.execute(f"ATTACH '{DB_PATH.replace(chr(39), chr(39) * 2)}' AS workspace")
        # Databricks SQL function missing in DuckDB: cast strings/timestamps to date
        _conn.execute("CREATE MACRO to_date(x) AS CAST(x AS DATE)")
        # Spark/Databricks aggregate missing in DuckDB: distinct list of values
        _conn.execute("CREATE MACRO collect_set(x) AS list_distinct(list(x))")
    return _conn


# Databricks SQL uses :name placeholders; DuckDB expects $name. The lookbehind
# keeps times ('00:00:00'), URLs ('https://') and '::' casts untouched.
_NAMED = re.compile(r"(?<![:\w]):([a-zA-Z_][a-zA-Z0-9_]*)")


def _sql(statement):
    statement = re.sub(r"current_timestamp\(\s*\)", "now()", statement, flags=re.I)
    return _NAMED.sub(r"$\1", statement)


def _merge(params, kwargs):
    """Callers pass named parameters either as one positional dict or as kwargs."""
    if kwargs:
        return {**(params or {}), **kwargs}
    return params


def qlive(statement, params=None, **kwargs):
    cur = connection().execute(_sql(statement), _merge(params, kwargs))
    try:
        return cur.df()
    except Exception:
        return pd.DataFrame()


def execute(statement, params=None, **kwargs):
    connection().execute(_sql(statement), _merge(params, kwargs))


if st is not None:

    @st.cache_data(ttl=600)
    def q(statement, params=None, **kwargs):
        return qlive(statement, params, **kwargs)

else:

    def q(statement, params=None, **kwargs):
        return qlive(statement, params, **kwargs)
