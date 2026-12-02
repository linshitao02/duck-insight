# -*- coding: utf-8 -*-
"""数仓工厂 DataAgent 单功能 + 全流程自测。"""
from __future__ import annotations

import sys
import traceback

sys.path.insert(0, r"c:\Users\shita\AI\agent\duck-insight\backend")


def main():
    from services import dw_agent_service, profile_service
    from services.dw_blueprint import PHASES, build_executable_blueprint, enrich_blueprint_with_schema
    from services.dw_sql_compiler import compile_blueprint, static_validate_sql

    dw_agent_service.ensure_tables()
    print("== engine ==")
    print("langgraph:", dw_agent_service._HAS_LANGGRAPH)
    print("phases:", PHASES)

    reports = profile_service.list_reports(10)
    assert reports, "无探查报告，请先跑数据探查"
    rid = reports[0]["id"]
    print(f"== use profile report #{rid} ==")

    rec = profile_service.get_report(rid)
    rpt = rec.get("report") or {}
    assert rpt.get("modeling_advice"), "报告缺少 modeling_advice"

    # 1) 蓝图构建
    bp = build_executable_blueprint(rpt, target_engine="hive", target_database="dw_offline")
    bp = enrich_blueprint_with_schema(bp, rpt)
    print("completeness:", bp.get("completeness"))
    assert bp.get("ods_tables"), "ODS 为空"
    assert bp.get("dwd_tables") or bp.get("dim_tables"), "DWD/DIM 为空"

    # 2) JSON→SQL
    arts = compile_blueprint(bp)
    print(f"artifacts: {len(arts)}")
    assert arts, "编译产物为空"
    for a in arts:
        errs = static_validate_sql(a.get("ddl") or "") + static_validate_sql(a.get("etl") or "")
        assert not errs, errs
    print("sample DDL object:", arts[0].get("layer"), arts[0].get("object"))

    # 3) 预览 API 同构
    prev = dw_agent_service.preview_blueprint(rid, target_engine="hive", target_database="dw_offline")
    assert prev.get("blueprint") and prev.get("artifacts")
    print("preview ok, arts=", len(prev["artifacts"]))

    # 4) 创建作业 → 跑到门禁
    job = dw_agent_service.create_job_from_profile(
        rid,
        {"name": f"e2e_retail_erp_{rid}", "target_engine": "hive", "target_database": "dw_offline", "category": "订单域", "auto_approve": 0},
        username="e2e",
    )
    jid = job["id"]
    print(f"created job #{jid}")
    job = dw_agent_service.run_job(jid, username="e2e")
    print("after run:", job["status"], job["current_phase"])
    assert job["status"] == "pending_approval", job

    audits = dw_agent_service.list_audits(job_id=jid, limit=50)
    print("audits so far:", len(audits), [a["phase"] + "/" + a["event"] for a in audits[:8]])
    assert any(a["phase"] == "await_approval" for a in audits)

    # 5) 批准 → LangGraph/确定性跑通
    job = dw_agent_service.approve_job(jid, username="e2e")
    print("after approve:", job["status"], job["current_phase"], "arts=", len(job.get("artifacts") or []))
    assert job["status"] == "succeeded", job
    assert job.get("artifacts"), "批准后应有 SQL 工件"

    audits2 = dw_agent_service.list_audits(job_id=jid, limit=200)
    phases_hit = {a["phase"] for a in audits2}
    for p in ("load_profile", "extract_schema", "compile_sql", "static_gate", "upsert_drafts", "finish"):
        assert p in phases_hit, f"缺少阶段审计: {p}"
    print("phase audits ok:", sorted(phases_hit))

    # 6) auto_approve 全自动
    job2 = dw_agent_service.create_job_from_profile(
        rid,
        {"name": f"e2e_auto_{rid}", "target_engine": "mysql", "target_database": "dw_offline", "category": "订单域", "auto_approve": 1},
        username="e2e",
    )
    job2 = dw_agent_service.run_job(job2["id"], username="e2e")
    print("auto job:", job2["status"], job2["current_phase"], "arts=", len(job2.get("artifacts") or []))
    assert job2["status"] == "succeeded", job2

    print("\nALL DW AGENT E2E PASSED")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
