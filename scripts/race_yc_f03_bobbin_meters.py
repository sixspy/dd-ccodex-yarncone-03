#!/usr/bin/env python3
"""YC-F03 并发抢记米脚本：左右两路同时申报对位并记米。

用法（先启动服务）：
    uvicorn backend.main:app --port 13611
    python scripts/race_yc_f03_bobbin_meters.py --base-url http://127.0.0.1:13611

脚本只做并发双请求与结果汇总，不改库、不建表；退出码 1 表示断言未通过。
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
from typing import Any

import httpx


def login(client: httpx.Client, username: str, password: str) -> None:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    r.raise_for_status()


def find_lot(client: httpx.Client, lot_code: str) -> dict[str, Any]:
    r = client.get("/api/cones")
    r.raise_for_status()
    for item in r.json()["items"]:
        if item["lot_code"] == lot_code:
            return item
    raise SystemExit(f"未找到纱批 {lot_code}")


def set_seat(
    client: httpx.Client,
    lot_id: int,
    side: str,
    *,
    barcode: str,
    aligned: bool,
    pin_seated: bool = True,
) -> dict[str, Any]:
    r = client.post(
        f"/api/cones/{lot_id}/seats/{side}",
        json={
            "barcode": barcode,
            "pin_seated": pin_seated,
            "aligned": aligned,
            "empty_pulse_count": 0,
        },
    )
    return {"status": r.status_code, "body": r.json() if r.content else None}


def _worker(
    base_url: str,
    cookie: str,
    lot_id: int,
    side: str,
    barcode: str,
    meters: float,
    results: dict[str, Any],
) -> None:
    headers = {"Cookie": cookie}
    with httpx.Client(base_url=base_url, headers=headers, timeout=10.0) as c:
        r = c.post(
            f"/api/cones/{lot_id}/meters",
            json={
                "upper_meters": meters,
                "lower_meters": meters,
                "creel_side": side,
                "bobbin_barcode": barcode,
                "bobbin_aligned": True,
            },
        )
    results[side] = {
        "status": r.status_code,
        "body": r.json() if r.content else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="YC-F03 并发双路记米")
    ap.add_argument("--base-url", default="http://127.0.0.1:13611")
    ap.add_argument("--lot-code", default="YC-2603-99")
    ap.add_argument("--user", default="yarn01")
    ap.add_argument("--password", default="yarn01")
    ap.add_argument("--left-aligned", action="store_true", default=True)
    ap.add_argument("--right-misaligned", action="store_true")
    ap.add_argument("--meters", type=float, default=800.4)
    args = ap.parse_args()

    with httpx.Client(base_url=args.base_url, timeout=10.0) as client:
        login(client, args.user, args.password)
        cookie = "; ".join(f"{k}={v}" for k, v in client.cookies.items())
        lot = find_lot(client, args.lot_code)
        lot_id = int(lot["id"])
        left = set_seat(
            client,
            lot_id,
            "left",
            barcode=f"BB-{args.lot_code}-L",
            aligned=args.left_aligned,
        )
        right = set_seat(
            client,
            lot_id,
            "right",
            barcode=f"BB-{args.lot_code}-R",
            aligned=not args.right_misaligned,
        )

    results: dict[str, Any] = {}
    t_left = threading.Thread(
        target=_worker,
        args=(args.base_url, cookie, lot_id, "left", f"BB-{args.lot_code}-L", args.meters, results),
    )
    t_right = threading.Thread(
        target=_worker,
        args=(args.base_url, cookie, lot_id, "right", f"BB-{args.lot_code}-R", args.meters, results),
    )
    t_left.start()
    t_right.start()
    t_left.join()
    t_right.join()

    report = {
        "lot_code": args.lot_code,
        "lot_id": lot_id,
        "seats": {"left": left, "right": right},
        "concurrent_meters": results,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))

    right_status = results["right"]["status"]
    if args.right_misaligned:
        ok = results["left"]["status"] == 200 and right_status == 400
    else:
        ok = results["left"]["status"] == 200 and right_status == 200
    if not ok:
        print("断言失败：并发记米结果不符合口径", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
