"""silkreel-03 争用测：检证扣绞锁双成须红。

事故指纹：丙班已扣绞余长却无合格正式抱合检。
并发双请求（对照脚本 scripts/race_sr_f03_tail_out.py）：同一丝绞两席同扣，
无「检证扣绞锁」时双双写正式余长扣减（双成），账实不符。
本测断言：双成须红——一成一拒、正式栏只增一笔、锁痕一赢一输。
"""
from __future__ import annotations

import threading

import app as app_mod
from backend import ship_flow
from conftest import build_chain_to_spool, fetchall, fetchone, post_check, store_lot

LOCK = "检证扣绞锁"


def _gate_conn(real, barrier):
    """代理连接：把两把并发在验绞读库处对齐，稳定复现争用窗口。"""

    class Gate:
        def __getattr__(self, key):
            return getattr(real, key)

        def execute(self, sql, *args):
            if "FROM skein_lots" in sql:
                try:
                    barrier.wait(timeout=2)
                except threading.BrokenBarrierError:
                    pass
            return real.execute(sql, *args)

    return Gate()


def test_race_double_deduction_must_not_double_succeed(client, auth):
    _, curve_id, spool_id = build_chain_to_spool(client, auth, "春-02争")
    chk = post_check(client, auth, "争-春-02", spool_id, curve_id, shadow=False)
    assert chk.status_code == 200, chk.text
    lot = store_lot(client, auth, "春-02争", chk.json()["id"])
    assert lot.status_code == 200, lot.text
    lot_id = lot.json()["id"]

    barrier = threading.Barrier(2)
    gate = _gate_conn(app_mod._CONN, barrier)
    results = {}
    # 夹具铺链的锁痕不计入争用裁决
    base_id = fetchone("SELECT COALESCE(MAX(id),0) AS mx FROM mutex_traces")["mx"]

    def worker(seat):
        try:
            m = ship_flow.create_ship(
                gate,
                manifest_code=f"运-{seat}-春-02争",
                lot_id=lot_id,
                ship_kg=0.5,
                consignee="杭纺丝绸厂",
                actor="reeler",
            )
            results[seat] = ("ok", m["id"])
        except Exception as exc:  # 一席须被拒（409 锁占用 / 400 状态闸）
            results[seat] = ("err", getattr(exc, "status_code", None) or type(exc).__name__)

    threads = [threading.Thread(target=worker, args=(seat,)) for seat in ("丙", "丁")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    oks = [v for v in results.values() if v[0] == "ok"]
    assert len(oks) == 1, f"检证扣绞锁双成：{results}"
    assert len([v for v in results.values() if v[0] == "err"]) == 1

    # 正式栏只增一笔，余长只扣一次，账实一致
    manifests = fetchall("SELECT * FROM ship_manifests WHERE lot_id=?", (lot_id,))
    assert len(manifests) == 1, f"双扣落库：{manifests}"
    lot_row = fetchone("SELECT * FROM skein_lots WHERE id=?", (lot_id,))
    assert lot_row["remaining_m"] == manifests[0]["remaining_m_after"]
    assert round(3000.0 - manifests[0]["deducted_m"], 2) == lot_row["remaining_m"]

    # 检证扣绞锁留痕：一赢一输
    traces = fetchall("SELECT * FROM mutex_traces WHERE lock_name=? AND id>?", (LOCK, base_id))
    outcomes = sorted(t["outcome"] for t in traces)
    assert outcomes == ["lost", "won"], f"检证扣绞锁未裁决争用：{traces}"
