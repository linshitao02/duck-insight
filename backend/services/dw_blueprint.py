# -*- coding: utf-8 -*-
"""从探查 modeling_advice 生成可执行离线数仓蓝图 JSON（Spec-Driven，非 LLM 自由 YAML）。

蓝图只描述「做什么」：表/字段/码表/汇总粒度/依赖边；
真正 SQL 由 dw_sql_compiler 按引擎方言编译（对标智能问数 Query Plan）。
"""
from __future__ import annotations

from copy import deepcopy
import re

_BIZ_INCR_TIME_RE = re.compile(
    r"(biz_date|business_date|order_date|order_time|pay_time|pay_date|trade_time|trade_date|"
    r"bill_date|bill_time|settle_date|settle_time|event_time|occur_time|txn_time|sale_date|"
    r"stat_date|dt\b|day_id|业务日|交易日|下单|支付|成交)",
    re.I,
)
_CREATE_TIME_RE = re.compile(r"(creat(e|ed)?_?(at|time|date)|gmt_create|insert_time|add_time|创建)", re.I)
_UPDATE_TIME_RE = re.compile(r"(updat(e|ed)?_?(at|time|date)|gmt_modified|modify_time|修改)", re.I)


def pick_biz_incr_time_field(time_cols: list | None, columns: list | None = None) -> str | None:
    """选出日增量业务时间字段。仅从真实时间列候选中挑选；无时间列则返回 None。"""
    cols = [c for c in (time_cols or []) if c]
    if not cols and columns:
        # 注意：必须用 kind==time，禁止把任意字段名塞进候选（否则会误选 PK）
        cols = [c.get("name") for c in columns if c.get("kind") == "time" and c.get("name")]
    if not cols:
        return None
    seen, ordered = set(), []
    for c in cols:
        if c not in seen:
            seen.add(c)
            ordered.append(c)
    for c in ordered:
        if _BIZ_INCR_TIME_RE.search(c) and not _UPDATE_TIME_RE.search(c):
            return c
    for c in ordered:
        if _CREATE_TIME_RE.search(c):
            return c
    non_update = [c for c in ordered if not _UPDATE_TIME_RE.search(c)]
    return (non_update or ordered)[0]


# LangGraph 只负责 L2 配置生成（同步/开发/DAG），不自动执行、不推送 DolphinScheduler
PHASES = [
    "load_profile",
    "extract_schema",
    "build_blueprint",
    "validate_blueprint",
    "await_approval",
    "ensure_infra",
    "upsert_ods_sync",
    "compile_sql",
    "static_gate",
    "upsert_drafts",
    "upsert_dag",
    "finish",
]


def build_executable_blueprint(
    report: dict,
    *,
    target_engine: str = "hive",
    target_database: str = "dw_offline",
    target_source_id: int | None = None,
    target_source_name: str | None = None,
    category: str | None = None,
) -> dict:
    """把探查报告转为 DataAgent 可执行蓝图。"""
    rpt = report or {}
    ma = rpt.get("modeling_advice") or {}
    tables = {t.get("table_name"): t for t in (rpt.get("tables") or [])}
    layers = {L.get("code"): L for L in (ma.get("layers") or []) if L.get("code")}

    def _layer_items(code: str) -> list:
        return list((layers.get(code) or {}).get("items") or [])

    ods_items, dim_items, dwd_items, dws_items = [], [], [], []
    dict_tables = []

    # —— ODS ——
    for it in _layer_items("ODS"):
        src = it.get("source_table")
        src_profile = tables.get(src) or {}
        fields = it.get("fields") or [
            {
                "name": c.get("name"),
                "type": c.get("type"),
                "role": "pk" if c.get("is_pk") else "attr",
                "sync": "keep",
            }
            for c in (src_profile.get("columns") or [])
        ]
        incr = it.get("biz_incr_time_field") or it.get("incremental_col")
        if not incr:
            incr = pick_biz_incr_time_field(src_profile.get("time_columns") or [], src_profile.get("columns") or [])
        ods_items.append({
            "id": it.get("id") or f"ods_{src}",
            "source_table": src,
            "ods_table": (it.get("target_table") or f"ods.ods_{src}").split(".")[-1],
            "ods_full": it.get("target_table") or f"ods.ods_{src}",
            "pk": it.get("pk") or src_profile.get("primary_keys") or [],
            "sync_mode": it.get("sync_mode") or ("incremental" if incr else "overwrite"),
            "biz_incr_time_field": incr,
            "incremental_col": incr,
            "fields": fields,
            "comment": it.get("comment") or src_profile.get("comment") or "",
        })

    # —— DIM + 码表 ——
    seen_dict = set()
    for it in _layer_items("DIM"):
        src = it.get("source_table")
        dim_full = it.get("target_table") or f"dim.dim_{src}"
        fields = it.get("fields") or []
        code_tables = it.get("code_tables") or []
        for ct in code_tables:
            dt = ct.get("dict_table")
            if dt and dt not in seen_dict:
                seen_dict.add(dt)
                dict_tables.append({
                    "dict_table": dt.split(".")[-1],
                    "dict_full": dt,
                    "source_table": ct.get("source_table") or src,
                    "source_field": ct.get("source_field"),
                    "code_field": ct.get("code_field"),
                    "share_scope": ct.get("share_scope") or "table",
                    "values": ct.get("natural_values") or [],
                })
        dim_items.append({
            "id": it.get("id") or f"dim_{src}",
            "source_table": src,
            "upstream_ods": (it.get("upstream") or f"ods.ods_{src}").split(".")[-1],
            "dim_table": dim_full.split(".")[-1],
            "dim_full": dim_full,
            "pk": it.get("pk") or [],
            "fields": fields,
            "code_tables": code_tables,
            "comment": it.get("comment") or "",
        })

    # —— DWD ——
    for it in _layer_items("DWD"):
        src = it.get("source_table")
        dwd_full = it.get("target_table") or f"dwd.dwd_{src}_detail"
        time_cols = list(it.get("time_cols") or [])
        incr = it.get("biz_incr_time_field") or it.get("incremental_col")
        if not incr and time_cols:
            incr = pick_biz_incr_time_field(time_cols)
        if incr and incr in time_cols:
            time_cols = [incr] + [c for c in time_cols if c != incr]
        elif incr:
            time_cols = [incr] + time_cols
        dwd_items.append({
            "id": it.get("id") or f"dwd_{src}",
            "source_table": src,
            "upstream_ods": (it.get("upstream") or f"ods.ods_{src}").split(".")[-1],
            "dwd_table": dwd_full.split(".")[-1],
            "dwd_full": dwd_full,
            "time_cols": time_cols,
            "biz_incr_time_field": incr,
            "incremental_col": incr,
            "measure_cols": it.get("measure_cols") or [],
            "dim_keys": it.get("dim_keys") or [],
            "dim_keys_detail": it.get("dim_keys_detail") or [],
            "fields": it.get("fields") or [],
            "code_tables": it.get("code_tables") or [],
            "clean_rules": it.get("clean_rules") or [],
            "comment": it.get("comment") or "",
        })
        for ct in it.get("code_tables") or []:
            dt = ct.get("dict_table")
            if dt and dt not in seen_dict:
                seen_dict.add(dt)
                dict_tables.append({
                    "dict_table": dt.split(".")[-1],
                    "dict_full": dt,
                    "source_table": ct.get("source_table") or src,
                    "source_field": ct.get("source_field"),
                    "code_field": ct.get("code_field"),
                    "share_scope": ct.get("share_scope") or "table",
                    "values": ct.get("natural_values") or [],
                })

    # —— DWS ——
    for it in _layer_items("DWS"):
        grain = it.get("grain") if isinstance(it.get("grain"), dict) else {}
        dws_full = it.get("target_table") or f"dws.dws_{it.get('source_fact')}_1d"
        incr = it.get("biz_incr_time_field") or it.get("incremental_col")
        grain_out = grain or {
            "time": {"field": "dt", "grain": "day", "alias": "dt"},
            "dimensions": [],
            "label": "dt",
        }
        if incr:
            time_meta = dict((grain_out.get("time") or {}))
            time_meta["field"] = incr
            time_meta["biz_incr_time_field"] = incr
            time_meta.setdefault("grain", "day")
            time_meta.setdefault("alias", "dt")
            grain_out = {**grain_out, "time": time_meta}
        dws_items.append({
            "id": it.get("id") or f"dws_{it.get('source_fact')}_1d",
            "source_fact": it.get("source_fact"),
            "upstream_dwd": (it.get("upstream") or it.get("source_dwd") or "").split(".")[-1],
            "dws_table": dws_full.split(".")[-1],
            "dws_full": dws_full,
            "grain": grain_out,
            "biz_incr_time_field": incr or ((grain_out.get("time") or {}).get("field")),
            "incremental_col": incr or ((grain_out.get("time") or {}).get("field")),
            "core_measures": it.get("core_measures") or [],
            "comment": it.get("action") or "",
        })

    # 依赖边：ODS→DIM/DWD，DIM码表，DWD→DWS
    edges = []
    for d in dim_items:
        edges.append({"from": d["upstream_ods"], "to": d["dim_table"], "kind": "ods_to_dim"})
    for d in dwd_items:
        edges.append({"from": d["upstream_ods"], "to": d["dwd_table"], "kind": "ods_to_dwd"})
    for d in dws_items:
        if d.get("upstream_dwd"):
            edges.append({"from": d["upstream_dwd"], "to": d["dws_table"], "kind": "dwd_to_dws"})

    missing = []
    if not ods_items:
        missing.append("缺少 ODS 规划")
    if not dwd_items and not dim_items:
        missing.append("缺少 DWD/DIM 规划")
    for d in dwd_items:
        if not d.get("fields"):
            missing.append(f"DWD {d.get('dwd_table')} 缺少字段结构（需表结构抽取）")
        if not (d.get("time_cols") or []):
            missing.append(f"DWD {d.get('dwd_table')} 缺少时间列")
    for d in dws_items:
        if not (d.get("core_measures") or []):
            missing.append(f"DWS {d.get('dws_table')} 缺少核心度量")

    biz_domain = (category or "").strip() or None
    blueprint = {
        "version": "1.0",
        "kind": "offline_dw_pipeline",
        "batch_name": f"{rpt.get('database_name') or 'source'}_offline_dw",
        "category": biz_domain,
        "source": {
            "source_id": rpt.get("source_id"),
            "source_name": rpt.get("source_name"),
            "engine": rpt.get("engine"),
            "database_name": rpt.get("database_name"),
        },
        "target": {
            "engine": (target_engine or "hive").lower(),
            "database_name": target_database or "dw_offline",
            "source_id": int(target_source_id) if target_source_id else None,
            "source_name": target_source_name or None,
            "category": biz_domain,
        },
        "profile_meta": {
            "table_count": rpt.get("table_count"),
            "quality_score": rpt.get("quality_score"),
            "relation_count": rpt.get("relation_count"),
            "issue_count": rpt.get("issue_count"),
        },
        "dict_tables": dict_tables,
        "ods_tables": ods_items,
        "dim_tables": dim_items,
        "dwd_tables": dwd_items,
        "dws_tables": dws_items,
        "dag_edges": edges,
        "gates": {
            "require_approval": True,
            "static_sql_check": True,
            "forbid_truncate_external": True,
        },
        "completeness": {
            "ok": len(missing) == 0,
            "missing": missing,
            "ods": len(ods_items),
            "dim": len(dim_items),
            "dwd": len(dwd_items),
            "dws": len(dws_items),
            "dict": len(dict_tables),
        },
    }
    return blueprint


def enrich_blueprint_with_schema(blueprint: dict, report: dict) -> dict:
    """表结构抽取：用探查字段补齐蓝图中空 fields。"""
    bp = deepcopy(blueprint or {})
    tables = {t.get("table_name"): t for t in ((report or {}).get("tables") or [])}

    def _fill(items: list, key_src="source_table"):
        for it in items or []:
            if it.get("fields"):
                continue
            src = tables.get(it.get(key_src)) or {}
            it["fields"] = [
                {
                    "name": c.get("name"),
                    "type": c.get("type"),
                    "role": "pk" if c.get("is_pk") else ("time" if c.get("kind") == "time" else "attr"),
                    "sync": "keep",
                    "kind": c.get("kind"),
                    "nullable": c.get("nullable"),
                    "comment": c.get("comment") or "",
                }
                for c in (src.get("columns") or [])
            ]

    _fill(bp.get("ods_tables"))
    _fill(bp.get("dim_tables"))
    _fill(bp.get("dwd_tables"))

    # 字段抽取后回填 DWD 时间列（若建模未给出）
    for d in bp.get("dwd_tables") or []:
        if d.get("time_cols"):
            continue
        times = [f.get("name") for f in (d.get("fields") or []) if f.get("role") == "time" or f.get("kind") == "time"]
        if times:
            d["time_cols"] = times[:3]

    # 重新评估完整性（含表结构抽取结果）
    missing = []
    if not bp.get("ods_tables"):
        missing.append("缺少 ODS 规划")
    if not bp.get("dwd_tables") and not bp.get("dim_tables"):
        missing.append("缺少 DWD/DIM 规划")
    for d in bp.get("dwd_tables") or []:
        if not d.get("fields"):
            missing.append(f"DWD {d.get('dwd_table')} 仍缺字段结构")
        if not (d.get("time_cols") or []):
            missing.append(f"DWD {d.get('dwd_table')} 缺少时间列")
    for d in bp.get("dws_tables") or []:
        if not (d.get("core_measures") or []):
            missing.append(f"DWS {d.get('dws_table')} 缺少核心度量")
        if not d.get("upstream_dwd"):
            missing.append(f"DWS {d.get('dws_table')} 缺少上游 DWD")
    bp["completeness"] = {
        **(bp.get("completeness") or {}),
        "ok": len(missing) == 0,
        "missing": missing,
        "schema_extracted": True,
        "ods": len(bp.get("ods_tables") or []),
        "dim": len(bp.get("dim_tables") or []),
        "dwd": len(bp.get("dwd_tables") or []),
        "dws": len(bp.get("dws_tables") or []),
        "dict": len(bp.get("dict_tables") or []),
    }
    return bp
