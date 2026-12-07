"""YC-F03 甲口径：米数行与筒管对位旗锁进同一事务。

主链路：筒管未对位禁记络筒米数。
夹具：YC-2604-01 右路筒座无管；该批不得因空座跳数新增正式米数行。

本文件先写测试、先见红，再改生产代码。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.db import session
from backend.main import app

client = TestClient(app)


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


def _official_row_count(lot_id: int) -> int:
    with session() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM winding_meter_rows WHERE lot_id=?", (lot_id,)
        ).fetchone()
    return int(row["c"])


def test_empty_right_seat_must_not_insert_official_meter_row():
    """空座跳数不得进米数册：正式米数行不增，批总米数保持原样。"""
    _login()
    lot = _lot_by_code("YC-2604-01")
    lot_id = lot["id"]
    before_u, before_l = _totals(lot_id)
    before_rows = _official_row_count(lot_id)
    base_u = (before_u or 0.0) + 0.4
    base_l = (before_l or 0.0) + 0.4

    r = client.post(
        f"/api/cones/{lot_id}/meters",
        json={
            "upper_meters": base_u,
            "lower_meters": base_l,
            "creel_side": "right",
            "bobbin_barcode": "BB-YC-2604-01-R",
            "bobbin_aligned": True,
        },
    )
    assert r.status_code == 400, r.text
    assert "空座" in r.json()["detail"]

    after_u, after_l = _totals(lot_id)
    assert (after_u, after_l) == (before_u, before_l)
    assert _official_row_count(lot_id) == before_rows


def test_pin_suspended_voids_count_pulse():
    """销子悬空时计数脉冲作废：即使条码正确也不得记米。"""
    _login()
    lot = _lot_by_code("YC-2603-99")
    lot_id = lot["id"]
    seat_payload = {
        "barcode": "BB-YC-2603-99-L",
        "pin_seated": False,
        "aligned": True,
        "empty_pulse_count": 0,
    }
    r = client.post(f"/api/cones/{lot_id}/seats/left", json=seat_payload)
    assert r.status_code == 200, r.text
    before_u, before_l = _totals(lot_id)
    before_rows = _official_row_count(lot_id)
    try:
        r = client.post(
            f"/api/cones/{lot_id}/meters",
            json={
                "upper_meters": (before_u or 800.0) + 0.4,
                "lower_meters": (before_l or 800.0) + 0.4,
                "creel_side": "left",
                "bobbin_barcode": "BB-YC-2603-99-L",
                "bobbin_aligned": True,
            },
        )
        assert r.status_code == 400, r.text
        assert "销子" in r.json()["detail"] or "脉冲" in r.json()["detail"]
        assert _totals(lot_id) == (before_u, before_l)
        assert _official_row_count(lot_id) == before_rows
    finally:
        client.post(
            f"/api/cones/{lot_id}/seats/left",
            json={
                "barcode": "BB-YC-2603-99-L",
                "pin_seated": True,
                "aligned": True,
                "empty_pulse_count": 0,
            },
        )


def test_bobbin_barcode_mismatch_blocks_meter_row():
    """筒管条码对不上该批时，米数行不得出现。"""
    _login()
    lot = _lot_by_code("YC-2603-99")
    lot_id = lot["id"]
    before_u, before_l = _totals(lot_id)
    before_rows = _official_row_count(lot_id)
    r = client.post(
        f"/api/cones/{lot_id}/meters",
        json={
            "upper_meters": (before_u or 800.0) + 0.4,
            "lower_meters": (before_l or 800.0) + 0.4,
            "creel_side": "left",
            "bobbin_barcode": "BB-YC-2604-01-L",
            "bobbin_aligned": True,
        },
    )
    assert r.status_code == 400, r.text
    assert "条码" in r.json()["detail"]
    assert _totals(lot_id) == (before_u, before_l)
    assert _official_row_count(lot_id) == before_rows


def test_jump_over_half_meter_stops_recording():
    """上下跳数超过半米先停记。"""
    _login()
    lot = _lot_by_code("YC-2603-99")
    lot_id = lot["id"]
    before_u, before_l = _totals(lot_id)
    has_rows = _official_row_count(lot_id) > 0
    first_u = (before_u or 0.0) + 0.4 if has_rows else 800.0
    first_l = (before_l or 0.0) + 0.4 if has_rows else 800.0

    r = client.post(
        f"/api/cones/{lot_id}/meters",
        json={
            "upper_meters": first_u,
            "lower_meters": first_l,
            "creel_side": "left",
            "bobbin_barcode": "BB-YC-2603-99-L",
            "bobbin_aligned": True,
        },
    )
    assert r.status_code == 200, r.text
    rows_after_first = _official_row_count(lot_id)
    r = client.post(
        f"/api/cones/{lot_id}/meters",
        json={
            "upper_meters": first_u + 0.8,
            "lower_meters": first_l + 0.8,
            "creel_side": "left",
            "bobbin_barcode": "BB-YC-2603-99-L",
            "bobbin_aligned": True,
        },
    )
    assert r.status_code == 400, r.text
    assert "半米" in r.json()["detail"] or "跳数" in r.json()["detail"]
    assert _official_row_count(lot_id) == rows_after_first


def test_three_empty_jumps_cannot_copy_left_real_bobbin():
    """空座连续三次跳数仍不得借左路实锭抄写。"""
    _login()
    lot = _lot_by_code("YC-2604-01")
    lot_id = lot["id"]
    before_u, before_l = _totals(lot_id)
    before_rows = _official_row_count(lot_id)
    for _ in range(3):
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
    assert _totals(lot_id) == (before_u, before_l)


def test_shift_change_clears_empty_pulses_without_meters():
    """换班清零空座脉冲，清零本身不产生米数。"""
    _login()
    lot = _lot_by_code("YC-2604-01")
    lot_id = lot["id"]
    before_u, before_l = _totals(lot_id)
    before_rows = _official_row_count(lot_id)
    r = client.post(f"/api/cones/{lot_id}/seats/right/clear-pulses")
    assert r.status_code == 200, r.text
    assert r.json()["empty_pulse_count"] == 0
    assert _totals(lot_id) == (before_u, before_l)
    assert _official_row_count(lot_id) == before_rows


def test_lifecycle_does_not_advance_this_lot_to_wound():
    """生命周期服务不得把该批推进到已络筒。"""
    _login()
    lot = _lot_by_code("YC-2604-01")
    h = client.get(f"/api/lots/{lot['id']}/health")
    assert h.status_code == 200
    snap = h.json()
    assert snap["winding_complete"] is False
    assert snap["effective_status"] != "wound"
    assert any("空座" in b for b in snap["blockers"])


def test_readonly_account_cannot_record_meters():
    """只读账号误触记米时，鉴权拒绝且米数册保持原样。"""
    _login("viewer01", "viewer01")
    lot = _lot_by_code("YC-2603-99")
    lot_id = lot["id"]
    before_u, before_l = _totals(lot_id)
    before_rows = _official_row_count(lot_id)
    r = client.post(
        f"/api/cones/{lot_id}/meters",
        json={
            "upper_meters": (before_u or 800.0) + 0.4,
            "lower_meters": (before_l or 800.0) + 0.4,
            "creel_side": "left",
            "bobbin_barcode": "BB-YC-2603-99-L",
            "bobbin_aligned": True,
        },
    )
    assert r.status_code == 403, r.text
    assert _totals(lot_id) == (before_u, before_l)
    assert _official_row_count(lot_id) == before_rows
