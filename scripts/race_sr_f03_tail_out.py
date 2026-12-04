#!/usr/bin/env python3
"""silkreel-03 并发双请求脚本：race_sr_f03_tail_out。

同一丝绞（OT-春-02）两席并发出库扣绞余长，核验「检证扣绞锁」：
  - 双成（两笔运单都落库）→ 事故复现「丙班已扣绞余长却无合格正式抱合检」，退出码 1
  - 一成一拒（锁裁决）→ 主链路口径生效，退出码 0

用法：python3 scripts/race_sr_f03_tail_out.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LOCK = "检证扣绞锁"


def build_certed_lot(conn) -> int:
    """铺一条合规主链路，造出持合格正式检的 OT-春-02。"""
    from backend import (
        bath_stub,
        bobbin_flow,
        cohesion_flow,
        cook_flow,
        denier_seal_flow,
        denier_stub,
        skein_flow,
    )

    bath_stub.patch(conn, linked=True, last_temp_c=96.8)
    denier_stub.patch(conn, linked=True, last_denier=21.2)
    sess = cook_flow.open_session(
        conn, session_code="煮-春-02", batch_id=2, bath_lane="丙列",
        target_cycles=3, note="race", actor="丙班",
    )
    cook_flow.close_session(conn, sess["id"], "丙班")
    curve = denier_seal_flow.open_curve(
        conn, curve_code="纤-春-02", session_id=sess["id"], spindle_lane="丙列",
        as_shadow=False, actor="丙班",
    )
    for den, ten in [(21.0, 3.2), (21.4, 3.1), (21.2, 3.0)]:
        denier_seal_flow.add_point(
            conn, curve["id"], denier=den, tension_cn=ten, use_stub=False, actor="丙班"
        )
    denier_seal_flow.seal_curve(conn, curve["id"], "丙班")
    spool = bobbin_flow.wind_spool(
        conn, spool_code="筒-春-02", session_id=sess["id"], curve_id=curve["id"],
        gross_g=520.0, tare_g=45.0, length_m=3200.0, actor="丙班",
    )
    check = cohesion_flow.record_check(
        conn, check_code="检-春-02", spool_id=spool["id"], curve_id=curve["id"],
        cohesion_n=28.5, cut_mm=0.55, as_shadow=False, actor="丙班",
    )
    lot = skein_flow.store_skein(
        conn, lot_code="OT-春-02", check_id=check["id"], gross_kg=12.5, net_kg=12.0,
        remaining_m=3000.0, warehouse_slot="南缫-01-上", actor="丙班",
    )
    return lot["id"]


def main() -> int:
    from backend import ship_flow, store

    tmp = tempfile.mkdtemp(prefix="sr03_race_")
    os.environ["SILKREEL_DB"] = os.path.join(tmp, "race.db")
    conn = store.bootstrap()
    lot_id = build_certed_lot(conn)

    barrier = threading.Barrier(2)

    class Gate:
        """把两席并发在验绞读库处对齐，稳定撑开争用窗口。"""

        def __getattr__(self, key):
            return getattr(conn, key)

        def execute(self, sql, *args):
            if "FROM skein_lots" in sql:
                try:
                    barrier.wait(timeout=2)
                except threading.BrokenBarrierError:
                    pass
            return conn.execute(sql, *args)

    gate = Gate()
    results = {}

    def worker(seat: str) -> None:
        try:
            m = ship_flow.create_ship(
                gate, manifest_code=f"运-{seat}-春-02", lot_id=lot_id,
                ship_kg=0.5, consignee="杭纺丝绸厂", actor="丙班",
            )
            results[seat] = ("ok", m["id"])
        except Exception as exc:
            results[seat] = ("err", getattr(exc, "status_code", None) or type(exc).__name__)

    seats = ("丙", "丁")
    threads = [threading.Thread(target=worker, args=(s,)) for s in seats]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    manifests = store.fetchall(
        conn, "SELECT manifest_code, deducted_m, remaining_m_after FROM ship_manifests WHERE lot_id=?",
        (lot_id,),
    )
    lot = store.fetchone(conn, "SELECT remaining_m, status FROM skein_lots WHERE id=?", (lot_id,))
    traces = store.fetchall(
        conn, "SELECT lock_name, outcome FROM mutex_traces WHERE lock_name=?", (LOCK,)
    )

    print(f"席面结果: {results}")
    print(f"运单落库: {manifests}")
    print(f"丝绞余长: {lot}")
    print(f"「{LOCK}」锁痕: {traces}")

    oks = [v for v in results.values() if v[0] == "ok"]
    if len(oks) == 2 or len(manifests) != 1:
        print("双成：两席同扣均落库，正式余长被重复扣减——事故复现：丙班已扣绞余长却无合格正式抱合检")
        return 1
    print(f"一成一拒：「{LOCK}」裁决生效，正式栏只增一笔，账实一致")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
