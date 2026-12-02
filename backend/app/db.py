"""PostgreSQL connection helpers."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from typing import Any

import psycopg2
from psycopg2.extensions import connection as PgConnection
from psycopg2.extras import RealDictCursor, register_default_jsonb, register_uuid
from fastapi import HTTPException

register_uuid()
register_default_jsonb(globally=True, loads=json.loads)


def database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise HTTPException(status_code=500, detail="DATABASE_URL is not set")
    return url


def connect() -> PgConnection:
    try:
        return psycopg2.connect(
            database_url(),
            connect_timeout=3,
            application_name="nexus_rfid",
        )
    except HTTPException:
        raise
    except psycopg2.Error as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc


def get_conn() -> Iterator[PgConnection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def fetch_all(conn: PgConnection, query: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(query, params)
        return [dict(row) for row in cur.fetchall()]


def fetch_one(conn: PgConnection, query: str, params: tuple | dict = ()) -> dict[str, Any] | None:
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(query, params)
        row = cur.fetchone()
        return dict(row) if row else None


def execute(conn: PgConnection, query: str, params: tuple | dict = ()) -> None:
    with conn.cursor() as cur:
        cur.execute(query, params)


def execute_returning(conn: PgConnection, query: str, params: tuple | dict = ()) -> dict[str, Any]:
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(query, params)
        row = cur.fetchone()
        if row is None:
            raise HTTPException(status_code=500, detail="Database did not return a row")
        return dict(row)
