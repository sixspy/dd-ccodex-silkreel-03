"""silkreel-03 测甲：无合格正式检禁出库扣绞余长（甲路径·同事务落库）。

事故指纹：丙班已扣绞余长却无合格正式抱合检。
夹具：「无正式检仍扣OT-春-02」。
甲路径口径：合格正式抱合检核验与出库扣绞余长同事务落库，失败则正式栏零增。
本测断言的事故：无检仍写正式余长扣减。
"""
from __future__ import annotations

from conftest import (
    build_chain_to_spool,
    fetchall,
    fetchone,
    post_check,
    seed_incident_lot,
    store_lot,
)

LOCK = "检证扣绞锁"


def test_no_formal_cert_no_deduction(client, auth):
    _, curve_id, spool_id = build_chain_to_spool(client, auth, "春-02")
    # 影子检数值再好也不是合格正式检
    shadow = post_check(client, auth, "影-春-02", spool_id, curve_id, shadow=True)
    assert shadow.status_code == 200, shadow.text
    shadow_id = shadow.json()["id"]

    # 台账闸：无合格正式抱合检，OT-春-02 不得建档入库
    r = store_lot(client, auth, "春-02", shadow_id)
    assert r.status_code == 400, f"无正式检仍建档入库：{r.status_code} {r.text}"
    assert fetchall("SELECT * FROM skein_lots") == []

    # 事故账复现：丙班旧账里 OT-春-02 无合格正式检却在架
    lot_id = seed_incident_lot("春-02", shadow_id)

    # 出库闸：无合格正式检禁出库扣绞余长
    r = client.post(
        "/api/ship-manifests",
        headers=auth,
        json={"manifest_code": "运-春-02", "lot_id": lot_id, "ship_kg": 2.0, "consignee": "杭纺丝绸厂"},
    )
    assert r.status_code == 400, f"无检仍写正式余长扣减：{r.status_code} {r.text}"

    # 落库边界：失败则正式栏零增
    assert fetchall("SELECT * FROM ship_manifests") == [], "无检仍写正式余长扣减"
    lot = fetchone("SELECT * FROM skein_lots WHERE id=?", (lot_id,))
    assert lot["remaining_m"] == 3000.0, "拒扣后余长被改"
    assert lot["status"] == "在库"
    assert fetchall("SELECT * FROM event_journal WHERE verb='ship.out'") == []

    # 锁边界：本次出库裁决须经「检证扣绞锁」留痕
    traces = fetchall("SELECT * FROM mutex_traces WHERE lock_name=?", (LOCK,))
    assert traces, "出库裁决未见检证扣绞锁留痕"


def test_certed_lot_deducts_exactly_once(client, auth):
    """正面对照：持合格正式检的绞可扣，且一绞只扣一笔、账实一致。"""
    _, curve_id, spool_id = build_chain_to_spool(client, auth, "春-02证")
    chk = post_check(client, auth, "证-春-02", spool_id, curve_id, shadow=False)
    assert chk.status_code == 200, chk.text
    assert chk.json()["qualified"] == 1

    lot = store_lot(client, auth, "春-02证", chk.json()["id"])
    assert lot.status_code == 200, lot.text
    lot_id = lot.json()["id"]

    r = client.post(
        "/api/ship-manifests",
        headers=auth,
        json={"manifest_code": "运-春-02证", "lot_id": lot_id, "ship_kg": 0.5, "consignee": "杭纺丝绸厂"},
    )
    assert r.status_code == 200, r.text
    manifests = fetchall("SELECT * FROM ship_manifests WHERE lot_id=?", (lot_id,))
    assert len(manifests) == 1
    m = manifests[0]
    lot_row = fetchone("SELECT * FROM skein_lots WHERE id=?", (lot_id,))
    # 账实一致：运单扣减、运单剩余、丝绞余长三处同源
    assert m["deducted_m"] > 0
    assert m["remaining_m_after"] == lot_row["remaining_m"]
    assert round(3000.0 - m["deducted_m"], 2) == lot_row["remaining_m"]

    # 同一绞第二笔扣减须被状态闸拒，正式栏不再增
    r = client.post(
        "/api/ship-manifests",
        headers=auth,
        json={"manifest_code": "运-春-02证二", "lot_id": lot_id, "ship_kg": 0.5, "consignee": "杭纺丝绸厂"},
    )
    assert r.status_code == 400
    assert len(fetchall("SELECT * FROM ship_manifests WHERE lot_id=?", (lot_id,))) == 1
