# -*- coding: utf-8 -*-
"""修复 Agent 失败任务：重编译 DIM/DWD SQL（去掉 -- 吞逗号问题）并重跑。"""
from __future__ import annotations

import sys

sys.path.insert(0, r"c:\Users\shita\AI\agent\duck-insight")
sys.path.insert(0, r"c:\Users\shita\AI\agent\duck-insight\backend")

from services import data_dev_service, dw_agent_service
from services.dw_sql_compiler import compile_blueprint
from utils.db import query
from utils.jsonx import row_to_dict


def main():
    job = dw_agent_service.get_job(4)
    assert job, "job 4 missing"
    bp = job.get("blueprint") or {}
    arts = {f"{a.get('layer')}.{a.get('object')}": a for a in compile_blueprint(bp)}
    print("recompiled", len(arts))

    # workspace of full_e2e
    ws_id = (bp.get("runtime") or {}).get("workspace_id")
    if not ws_id:
        for w in data_dev_service.list_workspaces() or []:
            if "full_e2e_retail_erp_4" in (w.get("name") or ""):
                ws_id = w["id"]
                break
    print("workspace", ws_id)

    failed_ids = []
    tasks = query(
        "SELECT id, name, workspace_id FROM dev_task WHERE name LIKE '[Agent]%' AND workspace_id=%s",
        (int(ws_id),),
    ) or []
    for t in tasks:
        d = row_to_dict(t)
        run = query(
            "SELECT status, error_msg FROM dev_task_run WHERE task_id=%s ORDER BY id DESC LIMIT 1",
            (d["id"],),
        )
        if not run:
            continue
        r = row_to_dict(run[0])
        if str(r.get("status") or "").upper() == "SUCCESS":
            continue
        failed_ids.append(d["id"])
        # name like [Agent] DIM.dim_erp_store
        key = (d.get("name") or "").replace("[Agent] ", "", 1)
        art = arts.get(key)
        if not art:
            # DICT mapped as DICT.xxx in artifacts
            print("no artifact for", key)
            continue
        sql_parts = []
        if art.get("ddl"):
            sql_parts.append(art["ddl"].rstrip(";"))
        if art.get("etl"):
            sql_parts.append(art["etl"].rstrip(";"))
        sql_text = ";\n\n".join(sql_parts) + ";"
        layer = (art.get("layer") or "DWD").upper()
        save_layer = "DWD" if layer in ("DICT", "DIM") else layer
        if save_layer not in ("ODS", "DWD", "DWS", "ADS"):
            save_layer = "DWD"
        data_dev_service.save_task(
            {
                "workspace_id": int(ws_id),
                "name": d["name"],
                "layer": save_layer,
                "engine": "hive",
                "edit_mode": "sql",
                "target_table": art.get("object"),
                "sql_text": sql_text,
                "description": "repaired: dict JOIN + no line-comment commas",
                "canvas": {"nodes": [], "edges": []},
            },
            user={"username": "admin"},
            task_id=d["id"],
        )
        print("updated", d["id"], d["name"])
        print(sql_text[:400], "...\n")

    # 先跑 DICT，再 DIM
    order = []
    for tid in failed_ids:
        t = data_dev_service.get_task(tid)
        order.append((0 if "DICT." in (t.get("name") or "") else 1, tid, t.get("name")))
    order.sort()
    for _, tid, name in order:
        print("run", tid, name)
        try:
            r = data_dev_service.run_task(tid, trigger_by="repair", dry_run=False)
            print(" ->", r.get("status"), (r.get("error_msg") or "")[:200])
        except Exception as e:
            print(" -> EXC", e)


if __name__ == "__main__":
    main()
