from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from backend.config import db_path

_SCHEMA = '''
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'operator'
);

CREATE TABLE IF NOT EXISTS yarn_lots (
    id INTEGER PRIMARY KEY,
    lot_code TEXT UNIQUE NOT NULL,
    color_name TEXT NOT NULL,
    fiber_blend TEXT NOT NULL,
    target_twist_cpm REAL NOT NULL,
    moisture_pct REAL NOT NULL,
    colorfast_pending INTEGER NOT NULL DEFAULT 1,
    archived INTEGER NOT NULL DEFAULT 0,
    sale_grade TEXT NOT NULL DEFAULT 'mass',
    upper_meters REAL,
    lower_meters REAL,
    meters_txn_id TEXT,
    vat_code TEXT,
    dye_case_closed INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dye_timeline (
    id INTEGER PRIMARY KEY,
    lot_id INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    event_kind TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    actor TEXT NOT NULL,
    FOREIGN KEY (lot_id) REFERENCES yarn_lots(id)
);

CREATE TABLE IF NOT EXISTS vat_registry (
    vat_code TEXT PRIMARY KEY,
    capacity_kg REAL NOT NULL,
    valve_feedback_ok INTEGER NOT NULL DEFAULT 1,
    occupied_lot_id INTEGER,
  occupied_since TEXT
);

CREATE TABLE IF NOT EXISTS tension_readings (
    id INTEGER PRIMARY KEY,
    lot_id INTEGER NOT NULL,
    creel_side TEXT NOT NULL,
    reading_cn REAL,
    captured_at TEXT NOT NULL,
    shift_estimate_used INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS outbound_slips (
    id INTEGER PRIMARY KEY,
    lot_id INTEGER NOT NULL,
    slip_code TEXT UNIQUE NOT NULL,
    twist_printed INTEGER NOT NULL DEFAULT 0,
    twist_value REAL,
    dye_stamp_ok INTEGER NOT NULL DEFAULT 0,
    cone_stamp_ok INTEGER NOT NULL DEFAULT 0,
    signed_at TEXT,
    released INTEGER NOT NULL DEFAULT 0
);

-- 筒架侧位对位旗：与正式米数行同一事务维护。
CREATE TABLE IF NOT EXISTS bobbin_seats (
    lot_id INTEGER NOT NULL,
    creel_side TEXT NOT NULL,
    barcode TEXT,
    pin_seated INTEGER NOT NULL DEFAULT 1,
    aligned INTEGER NOT NULL DEFAULT 0,
    empty_pulse_count INTEGER NOT NULL DEFAULT 0,
    reject_reason TEXT,
    last_meter_row_id INTEGER,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (lot_id, creel_side),
    FOREIGN KEY (lot_id) REFERENCES yarn_lots(id)
);

-- 正式米数册：空座跳数不得入此表。
CREATE TABLE IF NOT EXISTS winding_meter_rows (
    id INTEGER PRIMARY KEY,
    lot_id INTEGER NOT NULL,
    creel_side TEXT NOT NULL,
    upper_meters REAL NOT NULL,
    lower_meters REAL NOT NULL,
    txn_id TEXT UNIQUE NOT NULL,
    bobbin_barcode TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (lot_id) REFERENCES yarn_lots(id)
);
'''


def _connect(path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or db_path(), check_same_thread=False, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def session(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = _connect(path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def write_session(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """写事务：BEGIN IMMEDIATE 先取写锁，防左右两路并发抢记米时互相越过校验。"""
    conn = _connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def init_db(path: Path | None = None) -> None:
    with session(path) as conn:
        conn.executescript(_SCHEMA)
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
        if "role" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'operator'")


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {k: row[k] for k in row.keys()}
