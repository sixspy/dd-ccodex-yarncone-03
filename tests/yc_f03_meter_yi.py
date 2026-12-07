"""YC-F03 乙口径测试：影子米数条与米数灯、班次摘要的联动。

**本文件按乙口径书写，但项目最终采用甲口径（同笔事务），故这里主要作为
“不得混用”的回归护栏**：空座脉冲只能产生拒绝记录，不得产出影子米数条，
更不得把米数正栏零改或把空座画成已络完。

先写测试、先见红，再改生产代码。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.db import init_db, session
from backend.main import app
from backend.seed_loader import load_seed

client = TestClient(app)


@pytest.fixture(autouse=True)
def _fresh_seed():
    init_db()
    load_seed()


def _login(username: str = "yarn01", password: str = "yarn01") -> None:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text


def _lot_by_code(code: str) -> dict:
    r = client.get("/api/cones")
    assert r.status_code == 200
    for item in r.json()["items"]:
        if item["lot_code"] == code:
            return item
    raise AssertionError(f"未找到纱批 {code}")


def _totals(lot_id: int) -> tuple[float | None, float | None]:
    r = client.get(f"/api/cones/{lot_id}")
    assert r.status_code == 200
    lot = r.json()["lot"]
    return lot.get("upper_meters"), lot.get("lower_meters")


def _table_exists(conn, name: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def _shadow_bar_count(lot_id: int) -> int:
    with session() as conn:
        if not _table_exists(conn, "winding_meter_bars"):
            return 0
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM winding_meter_bars WHERE lot_id=?", (lot_id,)
        ).fetchone()
    return int(row["c"])


def _official_row_count(lot_id: int) -> int:
    with session() as conn:
        if not _table_exists(conn, "winding_meter_rows"):
            return 0
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM winding_meter_rows WHERE lot_id=?", (lot_id,)
        ).fetchone()
    return int(row["c"])


def _seat_leds(lot_id: int) -> list[dict]:
    r = client.get(f"/api/cones/{lot_id}/seat-leds")
    assert r.status_code == 200, r.text
    return r.json()["seats"]


def test_empty_seat_creates_no_official_row_and_no_shadow_bar():
    """空座脉冲只留拒绝记录：不插米数行、不产生影子米数条、正栏不零改。"""
    _login()
    lot = _lot_by_code("YC-2604-01")
    lot_id = lot["id"]
    before_u, before_l = _totals(lot_id)
    before_rows = _official_row_count(lot_id)
    before_bars = _shadow_bar_count(lot_id)

    r = client.post(
        f"/api/cones/{lot_id}/meters",
        json={
            "upper_meters": (before_u or 0.0) + 0.4,
            "lower_meters": (before_l or 0.0) + 0.4,
            "creel_side": "right",
            "bobbin_barcode": "BB-YC-2604-01-L",
            "bobbin_aligned": True,
        },
    )
    assert r.status_code == 400, r.text
    assert "空座" in r.json()["detail"] or "条码" in r.json()["detail"]

    assert _official_row_count(lot_id) == before_rows
    assert _shadow_bar_count(lot_id) == before_bars
    # 米数正栏在未升正前不许零改，也不许被空座脉冲挪动
    assert _totals(lot_id) == (before_u, before_l)


def test_meter_led_does_not_paint_empty_seat_as_wound():
    """纱批工作台米数灯：空座必须画成待对位，不得画成已络完。"""
    _login()
    lot = _lot_by_code("YC-2604-01")
    seats = _seat_leds(lot["id"])
    right = next((s for s in seats if s["side"] == "right"), None)
    assert right is not None
    assert "空座" in right["led"] or "待对位" in right["led"]
    assert right["led"] != "已络完"
    assert right["wound"] is False


def test_shift_digest_does_not_count_this_lot_as_wound_complete():
    """班次看板的已络完摘要不得把空座批算作已络完。"""
    _login()
    lot = _lot_by_code("YC-2604-01")
    board = client.get("/api/shift-board").json()
    digest = board["digest"]
    assert lot["lot_code"] not in digest["wound_settled_codes"]
    assert lot["lot_code"] in digest["winding_unsettled_codes"]


def test_shift_empty_row_keeps_reject_reason_and_red_tension():
    """空座行保留拒绝原因；张力台空锭读数须把该行标红，不许抹平。"""
    _login()
    lot = _lot_by_code("YC-2604-01")
    r = client.post(
        "/api/tension/readings",
        json={"lot_id": lot["id"], "creel_side": "right", "reading_cn": None},
    )
    assert r.status_code == 200, r.text
    r = client.post(
        f"/api/cones/{lot['id']}/meters",
        json={
            "upper_meters": 12400.4,
            "lower_meters": 12380.4,
            "creel_side": "right",
            "bobbin_barcode": "BB-YC-2604-01-R",
            "bobbin_aligned": True,
        },
    )
    assert r.status_code == 400, r.text

    board = client.get("/api/shift-board").json()
    rows = [x for x in board["empty_seat_rows"] if x["lot_code"] == lot["lot_code"]]
    assert rows, "空座行不得被抹平消失"
    right = next(x for x in rows if x["side"] == "right")
    assert right["reject_reason"]
    assert right["tension_red"] is True
    # 不得改成“零米已完成”
    assert right["meters_label"] != "0 m"
    assert right["wound"] is False


def test_workbench_timeline_has_no_winding_complete():
    """纱批工作台时间线上不得出现络筒完成。"""
    _login()
    lot = _lot_by_code("YC-2604-01")
    events = client.get(f"/api/cones/{lot['id']}/timeline").json()["events"]
    assert not any("络筒完成" in ev["title"] for ev in events)


def test_outbound_sign_blocked_before_meters_settled():
    """出库在米数未落稳前不得预盖签。"""
    _login()
    lot = _lot_by_code("YC-2604-01")
    r = client.post("/api/outbound/sign", json={"lot_id": lot["id"]})
    assert r.status_code == 400, r.text
    assert "米数" in r.json()["detail"]


def test_vat_page_reads_vat_state_only_and_cannot_backfill_meters():
    """染缸页只许看缸态，不得回填米数。"""
    _login()
    r = client.get("/api/vats/VAT-B2")
    assert r.status_code == 200, r.text
    item = r.json()
    occupied = item.get("occupied_lot") or {}
    assert "upper_meters" not in occupied
    assert "lower_meters" not in occupied

    r = client.post("/api/vats/VAT-B2/meters", json={"lot_id": 1, "upper_meters": 1})
    assert r.status_code in (404, 405), r.text


def test_readonly_account_cannot_record_and_ledger_untouched():
    """只读账号误触记米：鉴权拒绝且米数册保持原样。"""
    _login("viewer01", "viewer01")
    lot = _lot_by_code("YC-2603-99")
    lot_id = lot["id"]
    before_u, before_l = _totals(lot_id)
    before_rows = _official_row_count(lot_id)
    r = client.post(
        f"/api/cones/{lot_id}/meters",
        json={
            "upper_meters": 800.4,
            "lower_meters": 800.4,
            "creel_side": "left",
            "bobbin_barcode": "BB-YC-2603-99-L",
            "bobbin_aligned": True,
        },
    )
    assert r.status_code == 403, r.text
    assert _official_row_count(lot_id) == before_rows
    assert _totals(lot_id) == (before_u, before_l)


def test_single_meter_series_at_shift_end():
    """米数行与米数条不得各写一截：班末只认一套长度。"""
    _login()
    board = client.get("/api/shift-board").json()
    for row in board.get("lots", []):
        assert "shadow_meters" not in row
        assert "shadow_upper_meters" not in row
