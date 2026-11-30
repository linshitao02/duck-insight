# -*- coding: utf-8 -*-
"""业务域管理服务（系统级主数据）。

参考 DataWorks / Dataphin 主题域/数据域设计：
- 统一维护业务域名称、编码、负责人、业务边界说明、常用口径标签预设与启停状态；
- 全站所有模块（指标口径、数据开发 DAG、离线同步、实时同步、Kafka 主题、Doris 入库、白名单探索表）
  的业务域/分类下拉统一从此表拉取；
- 支持各模块引用统计、改名联动更新以及删除保护（有引用时禁止物理删除，引导停用）。
"""
from __future__ import annotations

import json
import re

from utils.db import execute, insert, query, update
from utils.jsonx import dumps, row_to_dict

_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,48}$")

DEFAULT_DOMAINS = [
    {
        "code": "trade",
        "name": "电商交易",
        "owner": "数据中台",
        "description": "覆盖下单、支付、GMV、成交订单与商品明细等核心交易过程数据与指标。",
        "caliber_presets": ["已扣除退款", "含已退款原额", "不含退款", "含未支付", "不含未支付"],
        "sort_order": 10,
    },
    {
        "code": "after_sale",
        "name": "售后风控",
        "owner": "数据中台",
        "description": "覆盖退款、退货、客诉、售后履约及异常订单风控相关数据与指标。",
        "caliber_presets": ["仅退款", "退货退款", "含已退款原订单", "不含未支付"],
        "sort_order": 20,
    },
    {
        "code": "finance",
        "name": "财务域",
        "owner": "财务数据组",
        "description": "覆盖营收确认、结算、成本费用、税费及对账等财务核算类数据与指标。",
        "caliber_presets": ["含税", "不含税", "权责发生制", "收付实现制", "已扣手续费", "已扣退款", "已入账"],
        "sort_order": 30,
    },
    {
        "code": "order",
        "name": "订单域",
        "owner": "数据中台",
        "description": "覆盖订单全生命周期状态流转、履约拆分与渠道归因等数据任务。",
        "caliber_presets": ["已支付订单", "含已退款原订单", "不含未支付"],
        "sort_order": 40,
    },
    {
        "code": "logistics",
        "name": "物流域",
        "owner": "供应链数据组",
        "description": "覆盖仓储、揽收、干线运输、派送签收及时效监控相关数据。",
        "caliber_presets": ["已签收", "已发货", "含逆向退货"],
        "sort_order": 50,
    },
    {
        "code": "user",
        "name": "用户域",
        "owner": "增长数据组",
        "description": "覆盖用户注册、活跃、留存、会员等级与人群标签等主题数据。",
        "caliber_presets": ["去重用户", "新客", "老客", "活跃用户"],
        "sort_order": 60,
    },
    {
        "code": "common",
        "name": "公共域",
        "owner": "数据中台",
        "description": "跨业务线共享的基础维表、门店/商品/日期维度及通用公共调度流程。",
        "caliber_presets": ["全量", "有效状态"],
        "sort_order": 70,
    },
]

# 引用业务域名称的表清单：(模块键, 中文名, 表名, 字段名, 附加 WHERE)
USAGE_TARGETS = [
    ("metric", "指标口径", "metric_definition", "domain", "status=1"),
    ("dag", "数据开发 DAG", "data_dag", "category", "status=1"),
    ("offline_sync", "离线同步", "offline_sync_task", "category", "status=1"),
    ("realtime_sync", "实时同步", "realtime_sync_task", "category", "status=1"),
    ("kafka_topic", "Kafka 主题", "realtime_kafka_topic", "category", ""),
    ("doris_load", "Doris 入库", "doris_routine_load_meta", "category", ""),
    ("whitelist_table", "探索表", "ask_table_whitelist", "domain", ""),
]


def _normalize_presets(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return []
        if s.startswith("["):
            try:
                raw = json.loads(s)
            except Exception:
                raw = [s]
        else:
            raw = re.split(r"[,，、;；]", s)
    out: list[str] = []
    seen: set[str] = set()
    for item in raw or []:
        v = str(item or "").strip()[:32]
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out[:20]


def _serialize(row: dict, usage_map: dict | None = None) -> dict:
    d = row_to_dict(row)
    d["caliber_presets"] = _normalize_presets(d.get("caliber_presets"))
    d["sort_order"] = int(d.get("sort_order") if d.get("sort_order") is not None else 100)
    d["status"] = int(d.get("status") if d.get("status") is not None else 1)
    if usage_map is not None:
        u = usage_map.get(d["name"]) or {}
        d["usage"] = u
        d["usage_total"] = sum(u.values())
    return d


def _collect_usage_map() -> dict[str, dict[str, int]]:
    """统计每个业务域名称在全站各模块的引用次数。"""
    usage: dict[str, dict[str, int]] = {}
    for mod_key, _label, tbl, col, cond in USAGE_TARGETS:
        where = f"WHERE {cond} AND {col} IS NOT NULL AND {col} != ''" if cond else f"WHERE {col} IS NOT NULL AND {col} != ''"
        try:
            rows = query(f"SELECT {col} AS dname, COUNT(*) AS c FROM {tbl} {where} GROUP BY {col}") or []
        except Exception:
            continue
        for r in rows:
            name = (r.get("dname") or "").strip()
            cnt = int(r.get("c") or 0)
            if not name or cnt <= 0:
                continue
            usage.setdefault(name, {})[mod_key] = cnt
    return usage


def ensure_default_domains():
    """幂等初始化默认业务域，并自动收编已有资产中已使用但未入库的历史域名称。"""
    existing_rows = query("SELECT code, name FROM sys_business_domain") or []
    existing_codes = {r["code"] for r in existing_rows}
    existing_names = {r["name"] for r in existing_rows}

    if not existing_rows:
        for item in DEFAULT_DOMAINS:
            insert("sys_business_domain", {
                "code": item["code"],
                "name": item["name"],
                "owner": item["owner"],
                "description": item["description"],
                "caliber_presets": dumps(item["caliber_presets"]),
                "sort_order": item["sort_order"],
                "status": 1,
            })
            existing_codes.add(item["code"])
            existing_names.add(item["name"])

    # 自动发现各表里已使用但不在 sys_business_domain 里的历史域名称，收编进来避免下拉丢失
    usage_map = _collect_usage_map()
    idx = 1
    for name in sorted(usage_map.keys()):
        if name in existing_names:
            continue
        code = f"domain_custom_{idx}"
        while code in existing_codes:
            idx += 1
            code = f"domain_custom_{idx}"
        insert("sys_business_domain", {
            "code": code,
            "name": name,
            "owner": "",
            "description": "由历史业务资产自动收编",
            "caliber_presets": dumps([]),
            "sort_order": 90 + idx,
            "status": 1,
        })
        existing_codes.add(code)
        existing_names.add(name)
        idx += 1


def list_domains(enabled_only: bool = False, with_usage: bool = False) -> list[dict]:
    sql = "SELECT * FROM sys_business_domain"
    if enabled_only:
        sql += " WHERE status=1"
    sql += " ORDER BY sort_order ASC, id ASC"
    rows = query(sql) or []
    usage_map = _collect_usage_map() if with_usage else None
    return [_serialize(r, usage_map) for r in rows]


def _sync_rename_across_tables(old_name: str, new_name: str) -> int:
    """业务域改名时同步更新全站引用表中的旧域名称。"""
    if not old_name or not new_name or old_name == new_name:
        return 0
    total = 0
    for _mod_key, _label, tbl, col, _cond in USAGE_TARGETS:
        try:
            affected = execute(f"UPDATE {tbl} SET {col}=%s WHERE {col}=%s", (new_name, old_name))
            total += int(affected or 0)
        except Exception:
            continue
    return total


def save_domain(payload: dict, did: int | None = None) -> dict:
    name = (payload.get("name") or "").strip()[:64]
    code = (payload.get("code") or "").strip().lower()[:64]
    if not name:
        raise ValueError("业务域名称不能为空")
    if not code or not _CODE_RE.match(code):
        raise ValueError("业务域编码须以小写字母开头，仅含小写字母/数字/下划线（2~49位）")

    owner = (payload.get("owner") or "").strip()[:64]
    description = (payload.get("description") or "").strip()[:512]
    caliber_presets = _normalize_presets(payload.get("caliber_presets"))
    try:
        sort_order = int(payload.get("sort_order") if payload.get("sort_order") is not None else 100)
    except Exception:
        sort_order = 100
    status = 1 if int(payload.get("status") if payload.get("status") is not None else 1) else 0

    data = {
        "code": code,
        "name": name,
        "owner": owner,
        "description": description,
        "caliber_presets": dumps(caliber_presets),
        "sort_order": sort_order,
        "status": status,
    }

    if did:
        old = query("SELECT * FROM sys_business_domain WHERE id=%s", (did,), one=True)
        if not old:
            raise ValueError(f"业务域 #{did} 不存在")
        dup_code = query("SELECT id FROM sys_business_domain WHERE code=%s AND id<>%s", (code, did), one=True)
        if dup_code:
            raise ValueError(f"业务域编码 {code} 已存在")
        dup_name = query("SELECT id FROM sys_business_domain WHERE name=%s AND id<>%s", (name, did), one=True)
        if dup_name:
            raise ValueError(f"业务域名称「{name}」已存在")
        update("sys_business_domain", data, "id=%s", (did,))
        synced = 0
        if old["name"] != name and payload.get("sync_rename", True):
            synced = _sync_rename_across_tables(old["name"], name)
        row = query("SELECT * FROM sys_business_domain WHERE id=%s", (did,), one=True)
        res = _serialize(row, _collect_usage_map())
        res["synced_count"] = synced
        return res

    if query("SELECT id FROM sys_business_domain WHERE code=%s", (code,), one=True):
        raise ValueError(f"业务域编码 {code} 已存在")
    if query("SELECT id FROM sys_business_domain WHERE name=%s", (name,), one=True):
        raise ValueError(f"业务域名称「{name}」已存在")

    new_id = insert("sys_business_domain", data)
    row = query("SELECT * FROM sys_business_domain WHERE id=%s", (new_id,), one=True)
    return _serialize(row, _collect_usage_map())


def toggle_domain_status(did: int, status: int) -> dict:
    row = query("SELECT * FROM sys_business_domain WHERE id=%s", (did,), one=True)
    if not row:
        raise ValueError(f"业务域 #{did} 不存在")
    st = 1 if int(status) else 0
    update("sys_business_domain", {"status": st}, "id=%s", (did,))
    row = query("SELECT * FROM sys_business_domain WHERE id=%s", (did,), one=True)
    return _serialize(row, _collect_usage_map())


def delete_domain(did: int):
    row = query("SELECT * FROM sys_business_domain WHERE id=%s", (did,), one=True)
    if not row:
        raise ValueError(f"业务域 #{did} 不存在")
    usage_map = _collect_usage_map()
    u = usage_map.get(row["name"]) or {}
    total = sum(u.values())
    if total > 0:
        label_map = {k: lbl for k, lbl, *_ in USAGE_TARGETS}
        detail = "、".join(f"{label_map.get(k, k)} {v} 项" for k, v in u.items() if v > 0)
        raise ValueError(f"业务域「{row['name']}」已被引用（{detail}），无法直接删除；建议先「停用」或迁移相关资产后再删")
    execute("DELETE FROM sys_business_domain WHERE id=%s", (did,))
