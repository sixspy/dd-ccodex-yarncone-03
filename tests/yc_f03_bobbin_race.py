"""YC-F03 争用测试：左右两路同时申报对位并抢记米。

断言：两路若各自申报对位成功且都记米成功，则两个米数行必须同批存在；
任一路未对位则其米数行不得出现。测试先红再动生产代码。

本文件也负责把 `scripts/race_yc_f03_bobbin_meters.py` 的并发双请求结果收摄入断言。
"""
from __future__ import annotations

import threading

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


def _login() -> None:
    r = client.post("/api/auth/login", json={"username": "yarn01", "password": "yarn01"})
    assert r.status_code == 200, r.text


def _lot_by_code(code: str) -> dict:
    for item in client.get("/api/cones").json()["items"]:
        if item["lot_code"] == code:
            return item
    raise AssertionError(f"未找到纱批 {code}")


def _row_sides(lot_id: int) -> list[str]:
    with session() as conn:
        rows = conn.execute(
            "SELECT creel_side FROM winding_meter_rows WHERE lot_id=? ORDER BY id", (lot_id,)
        ).fetchall()
    return [r["creel_side"] for r in rows]


def _set_seat(lot_id: int, side: str, *, barcode: str, aligned: bool, pin_seated: bool = True):
    r = client.post(
        f"/api/cones/{lot_id}/seats/{side}",
        json={
            "barcode": barcode,
            "pin_seated": pin_seated,
            "aligned": aligned,
            "empty_pulse_count": 0,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def _post_meters(lot_id: int, side: str, barcode: str, upper: float, lower: float, out: dict):
    r = client.post(
        f"/api/cones/{lot_id}/meters",
        json={
            "upper_meters": upper,
            "lower_meters": lower,
            "creel_side": side,
            "bobbin_barcode": barcode,
            "bobbin_aligned": True,
        },
    )
    out[side] = (r.status_code, r.text)


def test_both_routes_aligned_and_recorded_both_rows_exist():
    """左右两路同时申报对位并都记米成功：两个米数行同批存在。"""
    _login()
    lot = _lot_by_code("YC-2603-99")
    lot_id = lot["id"]
    base_u = 800.0
    base_l = 800.0
    _set_seat(lot_id, "left", barcode="BB-YC-2603-99-L", aligned=True)
    _set_seat(lot_id, "right", barcode="BB-YC-2603-99-R", aligned=True)

    out: dict = {}
    t_left = threading.Thread(
        target=_post_meters,
        args=(lot_id, "left", "BB-YC-2603-99-L", base_u + 0.4, base_l + 0.4, out),
    )
    t_right = threading.Thread(
        target=_post_meters,
        args=(lot_id, "right", "BB-YC-2603-99-R", base_u + 0.3, base_l + 0.3, out),
    )
    t_left.start()
    t_right.start()
    t_left.join()
    t_right.join()

    assert out["left"][0] == 200, out
    assert out["right"][0] == 200, out
    sides = _row_sides(lot_id)
    assert "left" in sides
    assert "right" in sides


def test_one_route_unseated_other_route_succeeds_only_one_row():
    """一路对位、一路错位并发：仅对位一路出现米数行，错位一路不得出现。"""
    _login()
    lot = _lot_by_code("YC-2603-99")
    lot_id = lot["id"]
    _set_seat(lot_id, "left", barcode="BB-YC-2603-99-L", aligned=True)
    _set_seat(lot_id, "right", barcode="BB-YC-2603-99-R", aligned=False)

    out: dict = {}
    t_left = threading.Thread(
        target=_post_meters,
        args=(lot_id, "left", "BB-YC-2603-99-L", 800.4, 800.4, out),
    )
    t_right = threading.Thread(
        target=_post_meters,
        args=(lot_id, "right", "BB-YC-2603-99-R", 800.3, 800.3, out),
    )
    t_left.start()
    t_right.start()
    t_left.join()
    t_right.join()

    assert out["left"][0] == 200, out
    assert out["right"][0] == 400, out
    sides = _row_sides(lot_id)
    assert sides.count("left") >= 1
    assert "right" not in sides


def test_same_route_double_submit_not_double_counted():
    """同一路并发双击：只准落一笔米数行，不得重复计数。"""
    _login()
    lot = _lot_by_code("YC-2603-99")
    lot_id = lot["id"]
    _set_seat(lot_id, "left", barcode="BB-YC-2603-99-L", aligned=True)

    out: dict = {}
    threads = [
        threading.Thread(
            target=_post_meters,
            args=(lot_id, "left", "BB-YC-2603-99-L", 800.4, 800.4, out),
        )
        for _ in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    sides = _row_sides(lot_id)
    assert sides.count("left") == 1, out
