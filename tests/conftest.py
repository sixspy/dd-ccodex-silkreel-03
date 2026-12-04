"""测试：独立临时库。"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "test_silkreel.db"
    monkeypatch.setenv("SILKREEL_DB", str(db_path))
    import app as app_mod
    import backend.identity as identity

    app_mod._CONN = None
    identity._TOKENS.clear()
    with TestClient(app_mod.app) as c:
        yield c
    app_mod._CONN = None
    identity._TOKENS.clear()


@pytest.fixture()
def auth(client):
    r = client.post("/api/login", json={"login_name": "reeler", "password": "silk-demo"})
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    return {"Authorization": f"Bearer {token}"}


# ---------- silkreel-03 事故链夹具「无正式检仍扣OT-春-02」 ----------
from datetime import datetime, timezone

import app as app_mod


def live_conn():
    """当前测试库连接（与应用同一条，便于断言落库边界）。"""
    return app_mod._CONN


def fetchone(sql, args=()):
    return dict(live_conn().execute(sql, args).fetchone())


def fetchall(sql, args=()):
    return [dict(r) for r in live_conn().execute(sql, args).fetchall()]


def link_stubs(client, auth):
    assert client.patch(
        "/api/stubs/bath", headers=auth, json={"linked": True, "last_temp_c": 96.8}
    ).status_code == 200
    assert client.patch(
        "/api/stubs/denier", headers=auth, json={"linked": True, "last_denier": 21.2}
    ).status_code == 200


def build_chain_to_spool(client, auth, tag):
    """煮茧 → 收锅 → 纤度封存 → 落丝筒管，返回 (session_id, curve_id, spool_id)。"""
    link_stubs(client, auth)
    r = client.post(
        "/api/cook-sessions",
        headers=auth,
        json={
            "session_code": f"煮-{tag}",
            "batch_id": 2,
            "bath_lane": "丙列",
            "target_cycles": 3,
            "note": "silkreel-03",
        },
    )
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    assert client.post(f"/api/cook-sessions/{sid}/close", headers=auth).status_code == 200
    r = client.post(
        "/api/curves",
        headers=auth,
        json={"curve_code": f"纤-{tag}", "session_id": sid, "spindle_lane": "丙列", "as_shadow": False},
    )
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    for den, ten in [(21.0, 3.2), (21.4, 3.1), (21.2, 3.0)]:
        assert client.post(
            f"/api/curves/{cid}/points",
            headers=auth,
            json={"denier": den, "tension_cn": ten, "use_stub": False},
        ).status_code == 200
    assert client.post(f"/api/curves/{cid}/seal", headers=auth).status_code == 200
    r = client.post(
        "/api/spools",
        headers=auth,
        json={
            "spool_code": f"筒-{tag}",
            "session_id": sid,
            "curve_id": cid,
            "gross_g": 520.0,
            "tare_g": 45.0,
            "length_m": 3200.0,
        },
    )
    assert r.status_code == 200, r.text
    return sid, cid, r.json()["id"]


def post_check(client, auth, tag, spool_id, curve_id, *, shadow, cohesion_n=28.5, cut_mm=0.55):
    return client.post(
        "/api/cohesion-checks",
        headers=auth,
        json={
            "check_code": f"检-{tag}",
            "spool_id": spool_id,
            "curve_id": curve_id,
            "cohesion_n": cohesion_n,
            "cut_mm": cut_mm,
            "as_shadow": shadow,
        },
    )


def store_lot(client, auth, tag, check_id, remaining_m=3000.0):
    return client.post(
        "/api/skein-lots",
        headers=auth,
        json={
            "lot_code": f"OT-{tag}",
            "check_id": check_id,
            "gross_kg": 12.5,
            "net_kg": 12.0,
            "remaining_m": remaining_m,
            "warehouse_slot": "南缫-01-上",
        },
    )


def seed_incident_lot(tag, check_id, remaining_m=3000.0):
    """直插丙班旧账：无合格正式抱合检的 OT-春-02 却已入库在架（事故复现）。"""
    now = datetime.now(timezone.utc).isoformat()
    live_conn().execute(
        """INSERT INTO skein_lots(
             lot_code, check_id, gross_kg, net_kg, remaining_m,
             warehouse_slot, status, stored_at, operator)
           VALUES (?,?,?,?,?,?, '在库', ?, ?)""",
        (f"OT-{tag}", check_id, 12.5, 12.0, remaining_m, "南缫-01-上", now, "丙班"),
    )
    live_conn().commit()
    return live_conn().execute("SELECT last_insert_rowid()").fetchone()[0]