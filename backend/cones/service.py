"""纱批络筒核心业务：查询、时间线、米数登记、捻度维护。"""
from __future__ import annotations

from typing import Any

from backend.cones import seats as seat_store
from backend.db import row_to_dict, session, utc_now, write_session
from backend.pending_cuts import archived_lot_blocks_twist_edit
from backend.pending_cuts import bobbin_misalign_blocks_meters
from backend.pending_cuts import finished_missing_dual_stamp
from backend.pending_cuts import lot_cross_vat_wrong_hang
from backend.pending_cuts import moisture_over_limit_blocks_winding
from backend.pending_cuts import up_down_meters_same_transaction


MOISTURE_WINDING_CAP = 7.5
PULSE_JUMP_LIMIT = seat_store.PULSE_JUMP_LIMIT


def list_lots(
    *,
    status: str | None = None,
    search: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if search:
        clauses.append("(lot_code LIKE ? OR color_name LIKE ?)")
        params.extend([f"%{search}%", f"%{search}%"])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        "SELECT id, lot_code, color_name, fiber_blend, target_twist_cpm, moisture_pct, "
        "colorfast_pending, archived, sale_grade, upper_meters, lower_meters, vat_code, "
        "dye_case_closed, status, created_at FROM yarn_lots "
        f"{where} ORDER BY created_at DESC LIMIT ?"
    )
    params.append(limit)
    with session() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def get_lot(lot_id: int) -> dict[str, Any] | None:
    with session() as conn:
        row = conn.execute("SELECT * FROM yarn_lots WHERE id=?", (lot_id,)).fetchone()
    return row_to_dict(row)


def get_lot_by_code(lot_code: str) -> dict[str, Any] | None:
    with session() as conn:
        row = conn.execute("SELECT * FROM yarn_lots WHERE lot_code=?", (lot_code,)).fetchone()
    return row_to_dict(row)


def timeline_for_lot(lot_id: int) -> list[dict[str, Any]]:
    with session() as conn:
        rows = conn.execute(
            "SELECT id, lot_id, seq, event_kind, title, detail, occurred_at, actor "
            "FROM dye_timeline WHERE lot_id=? ORDER BY seq ASC, id ASC",
            (lot_id,),
        ).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def append_timeline_event(
    conn,
    lot_id: int,
    event_kind: str,
    title: str,
    detail: str,
    actor: str,
) -> None:
    seq_row = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) + 1 AS n FROM dye_timeline WHERE lot_id=?",
        (lot_id,),
    ).fetchone()
    seq = int(seq_row["n"])
    conn.execute(
        "INSERT INTO dye_timeline(lot_id,seq,event_kind,title,detail,occurred_at,actor) "
        "VALUES(?,?,?,?,?,?,?)",
        (lot_id, seq, event_kind, title, detail, utc_now(), actor),
    )


def preview_winding_gate(lot_id: int) -> dict[str, Any]:
    lot = get_lot(lot_id)
    if not lot:
        return {"allowed": False, "reason": "纱批不存在"}
    moisture_check = moisture_over_limit_blocks_winding.check({"lot": lot})
    if lot["moisture_pct"] > MOISTURE_WINDING_CAP:
        return {
            "allowed": False,
            "reason": moisture_over_limit_blocks_winding.RULE_LABEL,
            "moisture_pct": lot["moisture_pct"],
            "pending_stub": moisture_check,
        }
    return {"allowed": True, "moisture_pct": lot["moisture_pct"]}


def record_winding_meters(
    lot_id: int,
    *,
    upper_meters: float,
    lower_meters: float,
    bobbin_aligned: bool,
    actor: str,
    creel_side: str = "right",
    bobbin_barcode: str | None = None,
) -> dict[str, Any]:
    """甲口径：正式米数行与筒管对位旗锁进同一 BEGIN IMMEDIATE 事务。

    任一门（销子 / 对位 / 条码 / 空座 / 跳数 / 含水）不通过，正式米数行不增、
    批总米数不动；筒座只留拒绝原因。拒绝记录与“不插入米数行”同笔提交，
    因此不会出现“米数行已落、对位旗未落”的半截状态。
    """
    if creel_side not in {"left", "right"}:
        raise ValueError("筒架侧位只能是 left 或 right")
    lot = get_lot(lot_id)
    if not lot:
        raise ValueError("纱批不存在")
    gate = preview_winding_gate(lot_id)
    if not gate.get("allowed"):
        raise ValueError(gate.get("reason", "禁上络筒"))

    expected = seat_store.expected_barcode(lot["lot_code"], creel_side)
    reject_reason: str | None = None

    # 先取写锁：左右两路并发申报对位时，校验与落库必须在同一临界区内完成。
    with write_session() as conn:
        seat = conn.execute(
            "SELECT * FROM bobbin_seats WHERE lot_id=? AND creel_side=?", (lot_id, creel_side)
        ).fetchone()
        seat_missing = seat is None or not seat["barcode"]
        pin_seated = bool(seat["pin_seated"]) if seat is not None else True
        aligned_flag = (
            bool(seat["aligned"]) and bool(bobbin_aligned)
            if seat is not None
            else bool(bobbin_aligned)
        )
        barcode = (
            bobbin_barcode
            if bobbin_barcode is not None
            else (seat["barcode"] if seat is not None else None)
        )

        context = {
            "lot_id": lot_id,
            "creel_side": creel_side,
            "bobbin_barcode": barcode,
            "expected_barcode": expected,
            "aligned": aligned_flag,
            "pin_seated": pin_seated,
            "seat_missing": seat_missing,
        }
        rule = bobbin_misalign_blocks_meters.check(context)
        last = conn.execute(
            "SELECT upper_meters, lower_meters FROM winding_meter_rows "
            "WHERE lot_id=? AND creel_side=? ORDER BY id DESC LIMIT 1",
            (lot_id, creel_side),
        ).fetchone()

        if rule["status"] != "pass":
            reject_reason = str(rule["reason"] or bobbin_misalign_blocks_meters.RULE_LABEL)
        elif last is not None and (
            float(last["upper_meters"]) == upper_meters
            and float(last["lower_meters"]) == lower_meters
        ):
            reject_reason = "同一路重复计数脉冲，已停记"
        elif last is not None and (
            abs(upper_meters - float(last["upper_meters"])) > PULSE_JUMP_LIMIT
            or abs(lower_meters - float(last["lower_meters"])) > PULSE_JUMP_LIMIT
        ):
            reject_reason = "上下跳数超过半米，先停记"

        if reject_reason is not None:
            # 拒绝：不插正式米数行、不动批总米数，仅留筒座拒绝原因。
            seat_store.record_reject(
                conn, lot_id, creel_side, reject_reason, empty=seat_missing
            )
            meter_row_id: int | None = None
            txn_id: str | None = None
        else:
            txn_id = f"MET-{lot_id}-{creel_side}-{utc_now()}"
            cur = conn.execute(
                "INSERT INTO winding_meter_rows(lot_id,creel_side,upper_meters,lower_meters,"
                "txn_id,bobbin_barcode,created_at) VALUES(?,?,?,?,?,?,?)",
                (lot_id, creel_side, upper_meters, lower_meters, txn_id, barcode, utc_now()),
            )
            meter_row_id = int(cur.lastrowid)
            lot_totals = conn.execute(
                "SELECT "
                "COALESCE((SELECT SUM(upper_meters) FROM winding_meter_rows WHERE lot_id=?),0) AS u, "
                "COALESCE((SELECT SUM(lower_meters) FROM winding_meter_rows WHERE lot_id=?),0) AS l",
                (lot_id, lot_id),
            ).fetchone()
            # 对位旗与米数行同笔：米数成功即对位落定，二者一起成败。
            conn.execute(
                "UPDATE bobbin_seats SET aligned=1, pin_seated=1, barcode=?, reject_reason=NULL, "
                "last_meter_row_id=?, updated_at=? WHERE lot_id=? AND creel_side=?",
                (barcode, meter_row_id, utc_now(), lot_id, creel_side),
            )
            # 只有两路筒座全部对位且各有米数行，才允许把批推到已络筒。
            seats_now = conn.execute(
                "SELECT creel_side, barcode, pin_seated, aligned FROM bobbin_seats WHERE lot_id=?",
                (lot_id,),
            ).fetchall()
            settled = bool(seats_now) and all(
                s["barcode"] and s["pin_seated"] and s["aligned"] for s in seats_now
            ) and all(
                conn.execute(
                    "SELECT 1 FROM winding_meter_rows WHERE lot_id=? AND creel_side=? LIMIT 1",
                    (lot_id, s["creel_side"]),
                ).fetchone()
                is not None
                for s in seats_now
            )
            new_status = "wound" if settled else lot.get("status")
            conn.execute(
                "UPDATE yarn_lots SET upper_meters=?, lower_meters=?, meters_txn_id=?, status=? "
                "WHERE id=?",
                (float(lot_totals["u"]), float(lot_totals["l"]), txn_id, new_status, lot_id),
            )
            append_timeline_event(
                conn,
                lot_id,
                "winding",
                "络筒米数入账",
                f"{creel_side} 路上筒 {upper_meters:.1f} m / 下筒 {lower_meters:.1f} m 同笔 {txn_id}",
                actor,
            )

    if reject_reason is not None:
        # 事务已提交“拒绝且未入册”，此处抛错让调用方看到明确失败。
        raise ValueError(reject_reason)
    alignment_stub = up_down_meters_same_transaction.check(
        {"txn_id": txn_id, "upper": upper_meters, "lower": lower_meters}
    )
    return {
        "ok": True,
        "meters_txn_id": txn_id,
        "meter_row_id": meter_row_id,
        "creel_side": creel_side,
        "alignment_stub": alignment_stub,
    }


def update_twist_point(lot_id: int, twist_cpm: float, actor: str) -> dict[str, Any]:
    lot = get_lot(lot_id)
    if not lot:
        raise ValueError("纱批不存在")
    if lot.get("archived"):
        archived_lot_blocks_twist_edit.enforce({"lot_id": lot_id})
    with session() as conn:
        conn.execute(
            "UPDATE yarn_lots SET target_twist_cpm=? WHERE id=?",
            (twist_cpm, lot_id),
        )
        append_timeline_event(
            conn,
            lot_id,
            "twist",
            "捻度点调整",
            f"目标捻度改为 {twist_cpm:.2f} cpm",
            actor,
        )
    return {"ok": True, "target_twist_cpm": twist_cpm}


def attach_vat(lot_id: int, vat_code: str, actor: str) -> dict[str, Any]:
    lot = get_lot(lot_id)
    if not lot:
        raise ValueError("纱批不存在")
    cross_stub = lot_cross_vat_wrong_hang.check({"lot": lot, "vat_code": vat_code})
    with session() as conn:
        conn.execute("UPDATE yarn_lots SET vat_code=? WHERE id=?", (vat_code, lot_id))
        append_timeline_event(
            conn,
            lot_id,
            "vat_hang",
            "挂缸登记",
            f"染缸 {vat_code} 挂批 {lot['lot_code']}",
            actor,
        )
    return {"ok": True, "vat_code": vat_code, "cross_vat_stub": cross_stub}


def mark_finished_dual_stamp(lot_id: int, dye_ok: bool, cone_ok: bool, actor: str) -> dict[str, Any]:
    stub = finished_missing_dual_stamp.check({"dye_ok": dye_ok, "cone_ok": cone_ok})
    if not (dye_ok and cone_ok):
        raise ValueError(finished_missing_dual_stamp.RULE_LABEL)
    with session() as conn:
        conn.execute("UPDATE yarn_lots SET status=? WHERE id=?", ("finished", lot_id))
        append_timeline_event(
            conn,
            lot_id,
            "finish",
            "成品双戳齐全",
            "染色戳与络筒戳均已确认",
            actor,
        )
    return {"ok": True, "dual_stamp_stub": stub}


def lot_summary_cards() -> list[dict[str, Any]]:
    with session() as conn:
        rows = conn.execute(
            """
            SELECT status, COUNT(*) AS cnt
            FROM yarn_lots GROUP BY status ORDER BY cnt DESC
            """
        ).fetchall()
    return [{"status": r["status"], "count": r["cnt"]} for r in rows]