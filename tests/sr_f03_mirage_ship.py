"""silkreel-03 测乙：总览页把无检刷成可出库假绿。

事故指纹：丙班已扣绞余长却无合格正式抱合检。
夹具：「无正式检仍扣OT-春-02」的事故账（无合格正式检却在架）。
本测断言的事故：总览页把无检刷成可出库假绿。
口径：检证号与扣减列分屏，发运席不得单独亮绿；无合格正式检一律拒扣绞。
"""
from __future__ import annotations

from conftest import (
    build_chain_to_spool,
    post_check,
    seed_incident_lot,
    store_lot,
)


def test_overview_no_fake_green_for_certless_lot(client, auth):
    _, curve_id, spool_id = build_chain_to_spool(client, auth, "春-02")
    shadow = post_check(client, auth, "影-春-02", spool_id, curve_id, shadow=True)
    assert shadow.status_code == 200, shadow.text
    # 事故账：无合格正式抱合检的 OT-春-02 却在库在架
    seed_incident_lot("春-02", shadow.json()["id"])

    dash = client.get("/api/dashboard", headers=auth).json()
    # 在库可发不得计入无证绞（假绿），须冻结待补证
    assert dash["skein"]["in_stock"] == 0, "总览把无检绞计入在库可发（假绿）"
    assert dash["skein"]["held"] == 1, "无检绞未冻结待补证"
    skein_step = next(p for p in dash["pipeline"] if p["key"] == "skein")
    assert skein_step["count"] == 0, "主链路步进把无检绞刷绿"

    # 分屏口径：检证栏须能判定该绞拒扣
    lots = client.get("/api/skein-lots", headers=auth).json()
    row = next(l for l in lots if l["lot_code"] == "OT-春-02")
    assert row["cert_ok"] == 0, "检证栏未标无检绞为拒扣"


def test_ship_manifest_carries_cert_column(client, auth):
    """分屏口径：发运席扣减列必须同源带出检证号，不得单独亮绿。"""
    _, curve_id, spool_id = build_chain_to_spool(client, auth, "春-02屏")
    chk = post_check(client, auth, "屏-春-02", spool_id, curve_id, shadow=False)
    assert chk.status_code == 200, chk.text
    lot = store_lot(client, auth, "春-02屏", chk.json()["id"])
    assert lot.status_code == 200, lot.text
    r = client.post(
        "/api/ship-manifests",
        headers=auth,
        json={"manifest_code": "运-春-02屏", "lot_id": lot.json()["id"], "ship_kg": 0.5, "consignee": "杭纺丝绸厂"},
    )
    assert r.status_code == 200, r.text

    ships = client.get("/api/ship-manifests", headers=auth).json()
    row = next(s for s in ships if s["manifest_code"] == "运-春-02屏")
    assert row["check_code"] == "检-屏-春-02", "扣减列未同源带出检证号"
    assert row["is_formal"] == 1 and row["qualified"] == 1

    lots = client.get("/api/skein-lots", headers=auth).json()
    lot_row = next(l for l in lots if l["lot_code"] == "OT-春-02屏")
    assert lot_row["cert_ok"] == 1
