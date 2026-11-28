"""One long-lived ClickHouse connection for the whole process."""

from __future__ import annotations

import re
from functools import lru_cache

import clickhouse_connect

from engine.env import env


@lru_cache(maxsize=1)
def client():
    host = env("CLICKHOUSE_HOST")
    if not host:
        raise RuntimeError("CLICKHOUSE_HOST is not set (see ~/.config/bbh/keys.env).")
    return clickhouse_connect.get_client(
        host=host, port=int(env("CLICKHOUSE_PORT", "8443")), secure=True,
        username=env("CLICKHOUSE_USER", "default"), password=env("CLICKHOUSE_PASSWORD", ""),
        connect_timeout=20, send_receive_timeout=120,
    )


def database_name(dataset: str) -> str:
    return "pt_" + re.sub(r"[^a-z0-9]+", "_", dataset.lower()).strip("_")


def query(sql: str, parameters: dict | None = None) -> list[dict]:
    result = client().query(sql, parameters=parameters)
    return [dict(zip(result.column_names, row)) for row in result.result_rows]
