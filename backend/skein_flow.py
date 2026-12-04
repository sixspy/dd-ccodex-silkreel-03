"""丝绞入库。"""
from __future__ import annotations

from datetime import datetime, timezone

from backend import store
from backend.policy import PolicyError, assert_formal_cohesion, cert_ok


def list_lots(conn) -> list[dict]:
    rows = store.fetchall(
        conn,
        """
        SELECT l.*, ch.check_code, ch.cert_grade, ch.qualified, ch.is_formal, ch.is_shadow
        FROM skein_lots l
        JOIN cohesion_checks ch ON ch.id=l.check_id
        ORDER BY l.id DESC
        """,
    )
    for row in rows:
        # 检证栏口径：无合格正式检一律拒扣绞，分屏同源
        row["cert_ok"] = 1 if cert_ok(row) else 0
    return rows


def get_lot(conn, lot_id: int) -> dict | None:
    return store.fetchone(conn, "SELECT * FROM skein_lots WHERE id=?", (lot_id,))


def store_skein(
    conn,
    *,
    lot_code: str,
    check_id: int,
    gross_kg: float,
    net_kg: float,
    remaining_m: float,
    warehouse_slot: str,
    actor: str,
) -> dict:
    check = store.fetchone(conn, "SELECT * FROM cohesion_checks WHERE id=?", (check_id,))
    if not check:
        raise LookupError("抱合检不存在")
    # 台账闸：无合格正式抱合检的绞不得建档入库
    assert_formal_cohesion(check)
    if gross_kg < net_kg:
        raise PolicyError("净重不能大于毛重")
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """INSERT INTO skein_lots(
             lot_code, check_id, gross_kg, net_kg, remaining_m,
             warehouse_slot, status, stored_at, operator)
           VALUES (?,?,?,?,?,?, '在库', ?, ?)""",
        (lot_code, check_id, gross_kg, net_kg, remaining_m, warehouse_slot, now, actor),
    )
    lid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    store.write_journal(
        conn,
        actor,
        "skein.store",
        f"lot:{lid}",
        {"lot_code": lot_code, "slot": warehouse_slot, "remaining_m": remaining_m},
    )
    conn.commit()
    return get_lot(conn, lid)


def lot_board(conn) -> dict:
    rows = list_lots(conn)
    # 在库可发只计持合格正式检的绞；无证绞冻结待补证，不得刷绿
    in_stock = sum(1 for r in rows if r["status"] == "在库" and r["cert_ok"])
    held = sum(1 for r in rows if r["status"] == "在库" and not r["cert_ok"])
    return {"in_stock": in_stock, "held": held, "total": len(rows), "rows": rows[:40]}