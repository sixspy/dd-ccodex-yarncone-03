"""筒管座与米数行：甲口径（正式米数行与对位旗同笔事务）。

空座脉冲只留拒绝记录，不做影子米数条；正式米数行与 bobbin_seats 对位旗
必须在同一 `write_session`（BEGIN IMMEDIATE）内一起成败。
"""
from __future__ import annotations

import sqlite3
from typing import Any

from backend.db import row_to_dict, session, utc_now

PULSE_JUMP_LIMIT = 0.5


def expected_barcode(lot_code: str, side: str) -> str:
    return f"BB-{lot_code}-{'L' if side == 'left' else 'R'}"


def _seat_row(conn: sqlite3.Connection, lot_id: int, side: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM bobbin_seats WHERE lot_id=? AND creel_side=?", (lot_id, side)
    ).fetchone()
    return row_to_dict(row)


def get_seat(lot_id: int, side: str) -> dict[str, Any] | None:
    with session() as conn:
        return _seat_row(conn, lot_id, side)


def seats_for_lot(lot_id: int) -> list[dict[str, Any]]:
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM bobbin_seats WHERE lot_id=? ORDER BY creel_side", (lot_id,)
        ).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def upsert_seat(
    conn: sqlite3.Connection,
    lot_id: int,
    side: str,
    *,
    barcode: str | None,
    aligned: bool,
    pin_seated: bool = True,
    empty_pulse_count: int = 0,
    reject_reason: str | None = None,
) -> dict[str, Any]:
    """对位旗登记。空座（barcode 为空）不得置 aligned；只读/换班写座位不产米数。"""
    now = utc_now()
    existing = _seat_row(conn, lot_id, side)
    if not barcode:
        aligned = False
        reject_reason = reject_reason or "筒座空座，脉冲作废"
    conn.execute(
        "INSERT INTO bobbin_seats(lot_id,creel_side,barcode,pin_seated,aligned,empty_pulse_count,"
        "reject_reason,last_meter_row_id,updated_at) VALUES(?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(lot_id,creel_side) DO UPDATE SET barcode=excluded.barcode, "
        "pin_seated=excluded.pin_seated, aligned=excluded.aligned, "
        "empty_pulse_count=excluded.empty_pulse_count, reject_reason=excluded.reject_reason, "
        "updated_at=excluded.updated_at",
        (
            lot_id,
            side,
            barcode or None,
            1 if pin_seated else 0,
            1 if aligned else 0,
            int(empty_pulse_count),
            reject_reason,
            existing.get("last_meter_row_id") if existing else None,
            now,
        ),
    )
    return _seat_row(conn, lot_id, side) or {}


def clear_empty_pulses(lot_id: int, side: str) -> dict[str, Any]:
    """换班清零空座脉冲；清零本身不产生米数。"""
    with session() as conn:
        row = _seat_row(conn, lot_id, side)
        if not row:
            raise ValueError("筒座未登记")
        conn.execute(
            "UPDATE bobbin_seats SET empty_pulse_count=0, updated_at=? "
            "WHERE lot_id=? AND creel_side=?",
            (utc_now(), lot_id, side),
        )
        row = _seat_row(conn, lot_id, side) or {}
    return {"ok": True, "lot_id": lot_id, "side": side, "empty_pulse_count": 0, "seat": row}


def register_empty_pulse(conn: sqlite3.Connection, lot_id: int, side: str, reason: str) -> None:
    row = _seat_row(conn, lot_id, side)
    count = (int(row["empty_pulse_count"]) if row else 0) + 1
    conn.execute(
        "INSERT INTO bobbin_seats(lot_id,creel_side,barcode,pin_seated,aligned,empty_pulse_count,"
        "reject_reason,last_meter_row_id,updated_at) VALUES(?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(lot_id,creel_side) DO UPDATE SET aligned=0, "
        "empty_pulse_count=excluded.empty_pulse_count, reject_reason=excluded.reject_reason, "
        "updated_at=excluded.updated_at",
        (lot_id, side, row.get("barcode") if row else None, 0, 0, count, reason, None, utc_now()),
    )


def record_reject(conn: sqlite3.Connection, lot_id: int, side: str, reason: str, empty: bool) -> None:
    if empty:
        register_empty_pulse(conn, lot_id, side, reason)
    else:
        row = _seat_row(conn, lot_id, side)
        conn.execute(
            "INSERT INTO bobbin_seats(lot_id,creel_side,barcode,pin_seated,aligned,empty_pulse_count,"
            "reject_reason,last_meter_row_id,updated_at) VALUES(?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(lot_id,creel_side) DO UPDATE SET reject_reason=excluded.reject_reason, "
            "updated_at=excluded.updated_at",
            (
                lot_id,
                side,
                row.get("barcode") if row else None,
                int(row["pin_seated"]) if row else 0,
                int(row["aligned"]) if row else 0,
                int(row["empty_pulse_count"]) if row else 0,
                reason,
                row.get("last_meter_row_id") if row else None,
                utc_now(),
            ),
        )


def meter_rows_for_lot(lot_id: int) -> list[dict[str, Any]]:
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM winding_meter_rows WHERE lot_id=? ORDER BY id", (lot_id,)
        ).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def latest_seat_meter_meters(lot_id: int, side: str) -> tuple[float, float] | None:
    with session() as conn:
        row = conn.execute(
            "SELECT upper_meters, lower_meters FROM winding_meter_rows "
            "WHERE lot_id=? AND creel_side=? ORDER BY id DESC LIMIT 1",
            (lot_id, side),
        ).fetchone()
    if not row:
        return None
    return float(row["upper_meters"]), float(row["lower_meters"])


def seat_led(lot_id: int, side: str) -> dict[str, Any]:
    """纱批工作台米数灯：空座/未对位一律不得显示“已络完”。"""
    with session() as conn:
        seat = _seat_row(conn, lot_id, side)
        meter = conn.execute(
            "SELECT id FROM winding_meter_rows WHERE lot_id=? AND creel_side=? ORDER BY id DESC LIMIT 1",
            (lot_id, side),
        ).fetchone()
    if seat is None:
        return {
            "side": side,
            "led": "待对位",
            "wound": False,
            "reason": "筒座未登记",
            "empty_pulse_count": 0,
        }
    empty = not seat.get("barcode")
    aligned = bool(seat.get("aligned"))
    pin = bool(seat.get("pin_seated"))
    wound = bool(meter) and aligned and pin and not empty
    if empty:
        led = "空座 · 待对位"
    elif not pin:
        led = "销子悬空 · 待对位"
    elif not aligned:
        led = "未对位 · 待对位"
    elif wound:
        led = "已络完"
    else:
        led = "已对位 · 待记米"
    return {
        "side": side,
        "led": led,
        "wound": wound,
        "reason": seat.get("reject_reason"),
        "empty_pulse_count": int(seat.get("empty_pulse_count") or 0),
        "barcode": seat.get("barcode"),
    }


def seat_leds(lot_id: int) -> list[dict[str, Any]]:
    with session() as conn:
        rows = conn.execute(
            "SELECT creel_side FROM bobbin_seats WHERE lot_id=? ORDER BY creel_side", (lot_id,)
        ).fetchall()
    sides = [r["creel_side"] for r in rows] or ["left", "right"]
    return [seat_led(lot_id, side) for side in sides]


def winding_state(lot_id: int) -> dict[str, Any]:
    """批级络筒落稳态：只认筒座对位旗与正式米数行，不认纱批 status。"""
    with session() as conn:
        seats = [
            row_to_dict(r)
            for r in conn.execute(
                "SELECT * FROM bobbin_seats WHERE lot_id=? ORDER BY creel_side", (lot_id,)
            ).fetchall()
        ]
        rows = [
            row_to_dict(r)
            for r in conn.execute(
                "SELECT * FROM winding_meter_rows WHERE lot_id=? ORDER BY id", (lot_id,)
            ).fetchall()
        ]
    empty_sides = [s["creel_side"] for s in seats if not s.get("barcode")]
    misaligned_sides = [
        s["creel_side"] for s in seats if s.get("barcode") and not s.get("aligned")
    ]
    pin_suspended_sides = [
        s["creel_side"] for s in seats if s.get("barcode") and not s.get("pin_seated")
    ]
    sides_with_rows = {r["creel_side"] for r in rows}
    seated_ok = [s for s in seats if s.get("barcode") and s.get("aligned") and s.get("pin_seated")]
    settled = bool(rows) and bool(seats) and not empty_sides and not misaligned_sides and not pin_suspended_sides
    if settled:
        settled = all(s["creel_side"] in sides_with_rows for s in seated_ok)
    return {
        "lot_id": lot_id,
        "seats": seats,
        "rows": rows,
        "empty_sides": empty_sides,
        "misaligned_sides": misaligned_sides,
        "pin_suspended_sides": pin_suspended_sides,
        "settled": settled,
        "empty_pulse_count": sum(int(s.get("empty_pulse_count") or 0) for s in seats),
    }
