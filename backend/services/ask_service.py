# -*- coding: utf-8 -*-
"""Data Agent 智能问数编排服务（对齐 SQLBot 流程与安全顺序）。

执行顺序：
1. 读取当前登录用户在服务端绑定的 ask_policy 权限策略（无策略即拦截）。
2. 召回术语同义词与已审核 SQL 示例，筛选当前用户可见的已发布指标。
3. 解析自然语言问题为受控结构化意图 JSON（LLM 优先，规则引擎兜底）。
4. 严格校验指标发布状态、指标授权与门店行权限越权请求。
5. 服务端用 Doris 指标视图（ads_metric_*）拼装 SQL，绝不执行模型自由 SQL。
6. 经 sql_guard（sqlglot AST）白名单校验、行权限注入与 LIMIT 封顶。
7. 通过只读连接执行 Doris 查询，返回图表规格、口径原文、可展开最终 SQL、数据解读与推荐追问。
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from datetime import date, timedelta

import pymysql

from services import doris_service, metric_service, query_compiler, semantic_recall, sql_guard, table_catalog_service
from services.llm_service import LLMService
from utils.db import execute, insert, query, update
from utils.jsonx import dumps, loads, row_to_dict

DORIS_RO_USER = os.environ.get("DORIS_RO_USER", "")
DORIS_RO_PASSWORD = os.environ.get("DORIS_RO_PASSWORD", "")

ALLOWED_DIMS = {"dt", "store_id", "category_id", "channel"}
ALLOWED_FILTER_FIELDS = {"dt", "store_id", "category_id", "channel"}
ALLOWED_OPS = {"=", "!=", ">", ">=", "<", "<=", "IN"}
ALLOWED_CHARTS = {"kpi", "line", "bar", "pie"}

DIM_LABELS = {
    "dt": "日期",
    "store_id": "门店",
    "category_id": "品类",
    "channel": "渠道",
}

STORE_NAMES = {
    1: "上海旗舰店(#1)",
    2: "杭州西湖店(#2)",
    3: "北京朝阳店(#3)",
    4: "深圳南山店(#4)",
    5: "广州天河店(#5)",
}

CATEGORY_NAMES = {
    10: "美妆护肤(#10)",
    11: "服饰鞋包(#11)",
    12: "数码家电(#12)",
    13: "食品生鲜(#13)",
    14: "家居日用(#14)",
}

_SQL_INJECTION_RE = re.compile(
    r"\b(DROP\s+TABLE|DELETE\s+FROM|TRUNCATE\s+TABLE|UPDATE\s+\w+\s+SET|INSERT\s+INTO|ALTER\s+TABLE|GRANT\s+|SHOW\s+TABLES|INFORMATION_SCHEMA|sys_user|oms_order_item)\b",
    re.IGNORECASE,
)


def _doris_ro_conn(timeout=8):
    """优先使用只读账号 doris_ro 连接 Doris；若环境未配置只读密码则回退到只读校验连接。"""
    if DORIS_RO_USER:
        return pymysql.connect(
            host=doris_service.DORIS_HOST,
            port=doris_service.DORIS_PORT,
            user=DORIS_RO_USER,
            password=DORIS_RO_PASSWORD,
            database=doris_service.DORIS_DATABASE,
            charset="utf8mb4",
            connect_timeout=timeout,
            read_timeout=15,
            write_timeout=15,
            cursorclass=pymysql.cursors.DictCursor,
            autocommit=True,
        )
    return doris_service._conn(timeout=timeout)


def _record_audit(
    user: dict | None,
    session_id: str,
    question: str,
    metric_code: str | None = None,
    metric_version: int | None = None,
    intent: dict | None = None,
    final_sql: str | None = None,
    blocked: bool = False,
    block_reason: str | None = None,
    row_count: int = 0,
    elapsed_ms: int = 0,
    chart: dict | None = None,
    summary: str | None = None,
) -> int:
    return insert("ask_record", {
        "session_id": session_id,
        "user_id": (user or {}).get("id"),
        "username": (user or {}).get("username") or "anonymous",
        "user_role": (user or {}).get("role") or "user",
        "question": question,
        "metric_code": metric_code,
        "metric_version": metric_version,
        "intent_json": dumps(intent) if intent is not None else None,
        "final_sql": final_sql,
        "blocked": 1 if blocked else 0,
        "block_reason": (block_reason or "")[:500] or None,
        "row_count": int(row_count or 0),
        "elapsed_ms": int(elapsed_ms or 0),
        "chart_json": dumps(chart) if chart is not None else None,
        "summary": summary,
    })


def _match_terms(question: str, terms: list[dict]) -> list[dict]:
    q_low = (question or "").lower()
    matched = []
    for t in terms:
        words = [t.get("term") or ""] + [x.strip() for x in (t.get("synonyms") or "").split(",") if x.strip()]
        hits = [w for w in words if w and w.lower() in q_low]
        if hits:
            matched.append({**t, "matched_words": hits})
    return matched


def _match_examples(question: str, examples: list[dict], top_k: int = 3) -> list[dict]:
    q_tokens = set(re.findall(r"[\u4e00-\u9fff]{2,}|[a-zA-Z0-9_]+", (question or "").lower()))
    scored = []
    for ex in examples:
        text = f"{ex.get('question', '')} {ex.get('metric_code', '')} {ex.get('description', '')}".lower()
        overlap = sum(1 for tok in q_tokens if tok in text)
        scored.append((overlap, ex))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [ex for _, ex in scored[:top_k]]


def _extract_json_obj(text: str) -> dict | None:
    if not text:
        return None
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _rule_parse_intent(question: str, all_metrics: list[dict], matched_terms: list[dict]) -> dict:
    """高准确度中文规则意图解析器（用于 LLM 未配置或输出异常时的可靠兜底，也用于辅助校验）。"""
    q = (question or "").strip()
    q_low = q.lower()

    # 1. 识别指标
    metric_code = None
    # 明确关键词优先级（区分支付 GMV vs 净 GMV vs 退款率 vs 退款金额 vs 退款订单数 vs 客单价 vs 订单数 vs 件数）
    if any(k in q_low for k in ["退款率", "退货率", "退单率", "售后率", "refund_rate"]):
        metric_code = "refund_rate"
    elif any(k in q_low for k in ["退款订单", "退款单量", "退款笔数", "退单数", "refund_order_cnt"]):
        metric_code = "refund_order_cnt"
    elif any(k in q_low for k in ["退款金额", "退款额", "退货金额", "退了多少", "退单金额", "refund_amount"]):
        metric_code = "refund_amount"
    elif any(k in q_low for k in ["客单价", "笔单价", "平均订单金额", "aov"]):
        metric_code = "aov"
    elif any(k in q_low for k in ["件数", "明细件数", "动销件数", "销量件数", "item_cnt"]):
        metric_code = "item_cnt"
    elif any(k in q_low for k in ["订单数", "单量", "订单量", "成交单", "下单量", "order_cnt"]):
        metric_code = "order_cnt"
    elif any(k in q_low for k in ["支付gmv", "支付 gmv", "含退款", "毛gmv", "毛 gmv", "支付额", "支付金额", "毛成交", "流水", "gmv_pay"]):
        metric_code = "gmv_pay"
    elif any(k in q_low for k in ["净gmv", "净 gmv", "gmv", "成交额", "交易额", "销售额", "营业额", "卖了多少", "gmv_net"]):
        metric_code = "gmv_net"
    else:
        # 尝试术语表或已注册指标名匹配
        for t in matched_terms:
            if t.get("metric_code"):
                metric_code = t["metric_code"]
                break
        if not metric_code:
            for m in all_metrics:
                if m["code"] in q_low or m["name"].lower() in q_low:
                    metric_code = m["code"]
                    break

    # 2. 识别维度
    dims = []
    if any(k in q for k in ["趋势", "每日", "每天", "按天", "按日", "走势", "变化", "逐日", "分日"]):
        dims.append("dt")
    if any(k in q for k in ["各渠道", "按渠道", "分渠道", "不同渠道", "渠道对比", "渠道占比", "渠道分布", "哪个渠道"]):
        dims.append("channel")
    if any(k in q for k in ["各门店", "按门店", "分门店", "不同门店", "门店对比", "门店排行", "门店排名", "哪个门店", "各店"]):
        dims.append("store_id")
    if any(k in q for k in ["各品类", "按品类", "分品类", "不同品类", "品类对比", "品类占比", "品类排行", "哪个品类"]):
        dims.append("category_id")

    # 3. 识别过滤条件
    filters = []
    for ch in ["直播", "搜索", "私域", "活动页"]:
        if ch in q and "channel" not in dims:
            filters.append({"field": "channel", "op": "=", "value": ch})
            break
    # 提取显式门店 ID（如“门店3”、“门店 3”、“3号店”、“store_id=3”、“store_id 3”）
    store_matches = re.findall(r"(?:门店\s*#?|store_id\s*=?\s*|(\d+)号店)(\d+)?", q, re.IGNORECASE)
    explicit_stores = []
    for g1, g2 in store_matches:
        num = g1 or g2
        if num and num.isdigit():
            explicit_stores.append(int(num))
    if explicit_stores:
        uniq_stores = sorted(set(explicit_stores))
        if len(uniq_stores) == 1:
            filters.append({"field": "store_id", "op": "=", "value": uniq_stores[0]})
        else:
            filters.append({"field": "store_id", "op": "IN", "value": uniq_stores})

    cat_matches = re.findall(r"(?:品类\s*#?|category_id\s*=?\s*)(\d+)", q, re.IGNORECASE)
    if cat_matches:
        uniq_cats = sorted(set(int(x) for x in cat_matches))
        if len(uniq_cats) == 1:
            filters.append({"field": "category_id", "op": "=", "value": uniq_cats[0]})
        else:
            filters.append({"field": "category_id", "op": "IN", "value": uniq_cats})

    # 4. 识别时间范围
    time_range = None
    today = date.today()
    m_days = re.search(r"(?:最近|近)\s*(\d+)\s*天", q)
    if m_days:
        days = max(1, min(int(m_days.group(1)), 365))
        time_range = {"start": (today - timedelta(days=days - 1)).isoformat(), "end": today.isoformat()}
    elif "今天" in q or "今日" in q:
        time_range = {"start": today.isoformat(), "end": today.isoformat()}
    elif "昨天" in q or "昨日" in q:
        yd = (today - timedelta(days=1)).isoformat()
        time_range = {"start": yd, "end": yd}
    elif "本周" in q or "这周" in q:
        start = today - timedelta(days=today.weekday())
        time_range = {"start": start.isoformat(), "end": today.isoformat()}
    elif "本月" in q or "这个月" in q:
        start = today.replace(day=1)
        time_range = {"start": start.isoformat(), "end": today.isoformat()}
    else:
        # 指定 YYYY-MM-DD ~ YYYY-MM-DD 或 YYYY年M月
        dates = re.findall(r"\b(20\d{2}-\d{2}-\d{2})\b", q)
        if len(dates) >= 2:
            time_range = {"start": dates[0], "end": dates[1]}
        elif len(dates) == 1:
            time_range = {"start": dates[0], "end": dates[0]}
        else:
            ym = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月", q)
            if ym:
                y, mo = int(ym.group(1)), int(ym.group(2))
                start = date(y, mo, 1)
                next_m = date(y + (1 if mo == 12 else 0), 1 if mo == 12 else mo + 1, 1)
                end = next_m - timedelta(days=1)
                time_range = {"start": start.isoformat(), "end": end.isoformat()}

    # 5. 排序与 TopN
    top_m = re.search(r"(?:top|前)\s*(\d+)", q, re.IGNORECASE)
    limit = int(top_m.group(1)) if top_m else 1000
    order_by = "dt ASC" if dims == ["dt"] else "metric_value DESC"

    # 6. 图表类型推荐
    if not dims:
        chart = "kpi"
    elif "dt" in dims:
        chart = "line"
    elif any(k in q for k in ["占比", "比例", "构成", "分布", "饼图"]):
        chart = "pie"
    else:
        chart = "bar"

    return {
        "metric_code": metric_code,
        "dims": dims,
        "time": time_range,
        "filters": filters,
        "order_by": order_by,
        "limit": limit,
        "chart": chart,
        "parser": "rule",
    }


def _llm_parse_intent(
    question: str,
    visible_metrics: list[dict],
    matched_terms: list[dict],
    examples: list[dict],
    table_context: str = "",
) -> dict | None:
    """调用 LLM 将自然语言问题转换为受控 JSON 意图（绝不直接生成可执行 SQL）。"""
    cfg = LLMService.default_llm(with_secret=True)
    if not cfg:
        return None
    if not int(cfg.get("is_local_llm") or 0) and not (cfg.get("api_key") or "").strip():
        return None

    metrics_desc = "\n".join(
        f"- {m['code']} ({m['name']}): 单位={m['unit']}，口径标签={m.get('caliber_label') or m.get('refund_label') or ''}，说明={m['formula_note']}"
        for m in visible_metrics
    )
    terms_desc = "\n".join(
        f"- {t['term']} (同义词: {t.get('synonyms') or ''}) -> {t.get('metric_code') or '维度/值'}: {t.get('description') or ''}"
        for t in matched_terms[:8]
    ) or "（无特殊术语命中）"
    ex_desc = "\n".join(
        f"- 问题: {e['question']} => 意图: {dumps(e.get('intent') or {})}"
        for e in examples[:3]
    ) or "（无示例）"
    table_section = (
        f"【相关表结构（仅用于理解字段含义，不可直接查询）】\n{table_context}\n\n" if table_context else ""
    )

    today_str = date.today().isoformat()
    system_prompt = (
        "你是企业级 Data Agent 的语义意图解析器。你只能输出一个严格合法的 JSON 对象，不要输出任何 Markdown 或多余解释。\n"
        f"当前日期：{today_str}。\n"
        "允许选择的指标编码（只能从以下已发布指标中选择，无法映射时 metric_code 填 null）：\n"
        f"{metrics_desc}\n\n"
        "允许的维度字段 dims（仅限）：dt（日期）, channel（渠道：直播/搜索/私域/活动页）, store_id（门店整数）, category_id（品类整数）。\n"
        "允许的图表类型 chart（仅限）：kpi（单值总计）, line（时间趋势）, bar（分组对比/排行）, pie（占比分布）。\n\n"
        f"【命中业务术语】\n{terms_desc}\n\n"
        f"【参考示例】\n{ex_desc}\n\n"
        f"{table_section}"
        "输出 JSON 格式：\n"
        '{"metric_code": "gmv_net" 或 null, "dims": ["channel"], "time": {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"} 或 null, '
        '"filters": [{"field": "channel", "op": "=", "value": "直播"}], "order_by": "metric_value DESC", "limit": 100, "chart": "bar", "reject_reason": null}'
    )
    try:
        raw = LLMService.chat_complete(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": question},
            ],
            {**cfg, "temperature": 0.0, "max_tokens": 400},
            think=False,
        )
        obj = _extract_json_obj(raw)
        if obj and isinstance(obj, dict):
            obj["parser"] = f"llm:{cfg.get('model_name') or 'default'}"
            return obj
    except Exception:
        return None
    return None


def _escape_str(val: str) -> str:
    return str(val).replace("\\", "\\\\").replace("'", "''")


def _build_controlled_sql(metric: dict, intent: dict) -> str:
    """服务端基于指标视图模板拼装受控 SQL（绝不信任自由 SQL）。"""
    view_name = metric["view_name"]
    is_ratio = metric.get("metric_type") == "ratio"
    dims = [d for d in (intent.get("dims") or []) if d in ALLOWED_DIMS]

    if is_ratio:
        mul = " * 100" if metric.get("unit") == "%" else ""
        agg_expr = f"ROUND(SUM(numerator) / NULLIF(SUM(denominator), 0){mul}, 2) AS metric_value"
    else:
        agg_expr = "ROUND(SUM(metric_value), 2) AS metric_value"

    select_cols = list(dims) + [agg_expr]
    where_parts = []

    time_obj = intent.get("time") or {}
    if isinstance(time_obj, dict):
        start_d = (time_obj.get("start") or "").strip()
        end_d = (time_obj.get("end") or "").strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}$", start_d):
            where_parts.append(f"dt >= '{start_d}'")
        if re.match(r"^\d{4}-\d{2}-\d{2}$", end_d):
            where_parts.append(f"dt <= '{end_d}'")

    for f in (intent.get("filters") or []):
        if not isinstance(f, dict):
            continue
        field = (f.get("field") or "").strip()
        op = (f.get("op") or "=").strip().upper()
        val = f.get("value")
        if field not in ALLOWED_FILTER_FIELDS or op not in ALLOWED_OPS or val is None:
            continue
        if field in ("store_id", "category_id"):
            if op == "IN" and isinstance(val, list):
                nums = [str(int(x)) for x in val if str(x).isdigit()]
                if nums:
                    where_parts.append(f"{field} IN ({', '.join(nums)})")
            elif str(val).isdigit():
                where_parts.append(f"{field} {op} {int(val)}")
        else:
            if op == "IN" and isinstance(val, list):
                vals = [f"'{_escape_str(x)}'" for x in val if str(x).strip()]
                if vals:
                    where_parts.append(f"{field} IN ({', '.join(vals)})")
            else:
                where_parts.append(f"{field} {op} '{_escape_str(val)}'")

    sql = f"SELECT {', '.join(select_cols)} FROM {view_name}"
    if where_parts:
        sql += " WHERE " + " AND ".join(where_parts)
    if dims:
        sql += " GROUP BY " + ", ".join(dims)
        if "dt" in dims:
            sql += " ORDER BY dt ASC"
        else:
            sql += " ORDER BY metric_value DESC"

    lim = intent.get("limit") or 1000
    try:
        lim = min(max(int(lim), 1), 5000)
    except Exception:
        lim = 1000
    sql += f" LIMIT {lim}"
    return sql


def _format_value(val, unit: str) -> str:
    if val is None:
        return "-"
    try:
        num = float(val)
        if unit == "%":
            return f"{num:.2f}%"
        if unit in ("单", "件"):
            return f"{int(round(num)):,} {unit}"
        return f"{num:,.2f} {unit}".strip()
    except Exception:
        return str(val)


def _build_summary(metric: dict, dims: list[str], rows: list[dict], injected_policy: str | None) -> str:
    """严格基于返回行生成简洁中文解读，杜绝模型编造数字。"""
    name = metric["name"]
    unit = metric.get("unit") or ""
    scope_note = f"（已按权限自动限定：{injected_policy}）" if injected_policy else ""
    if not rows:
        return f"当前筛选条件下未查询到「{name}」的有效数据{scope_note}。可尝试放宽时间范围或检查门店权限。"

    if not dims:
        v = rows[0].get("metric_value")
        return f"当前查询范围内，{name} 为 {_format_value(v, unit)}{scope_note}。"

    dim0 = dims[0]
    dim_cn = DIM_LABELS.get(dim0, dim0)
    if dim0 == "dt":
        vals = [(r.get("dt"), r.get("metric_value")) for r in rows if r.get("metric_value") is not None]
        if not vals:
            return f"查询返回 {len(rows)} 条按日记录{scope_note}。"
        peak = max(vals, key=lambda x: float(x[1]))
        low = min(vals, key=lambda x: float(x[1]))
        latest = vals[-1]
        return (
            f"共统计 {len(vals)} 个交易日{scope_note}：{name} 峰值出现在 {peak[0]}（{_format_value(peak[1], unit)}），"
            f"最低出现在 {low[0]}（{_format_value(low[1], unit)}），最近一日（{latest[0]}）为 {_format_value(latest[1], unit)}。"
        )

    valid = [r for r in rows if r.get("metric_value") is not None]
    if not valid:
        return f"按{dim_cn}共返回 {len(rows)} 条记录{scope_note}。"
    valid_sorted = sorted(valid, key=lambda r: float(r["metric_value"]), reverse=True)
    top1 = valid_sorted[0]
    top1_label = _dim_display(dim0, top1.get(dim0))
    if len(valid_sorted) == 1:
        return f"按{dim_cn}统计{scope_note}：{top1_label} 的 {name} 为 {_format_value(top1['metric_value'], unit)}。"
    top2 = valid_sorted[1]
    top2_label = _dim_display(dim0, top2.get(dim0))
    return (
        f"按{dim_cn}对比共 {len(valid_sorted)} 项{scope_note}：{name} 最高的是「{top1_label}」（{_format_value(top1['metric_value'], unit)}），"
        f"其次是「{top2_label}」（{_format_value(top2['metric_value'], unit)}）。"
    )


def _dim_display(dim: str, val):
    if dim == "store_id" and str(val).isdigit():
        return STORE_NAMES.get(int(val), f"门店 #{val}")
    if dim == "category_id" and str(val).isdigit():
        return CATEGORY_NAMES.get(int(val), f"品类 #{val}")
    return str(val)


def _build_followups(metric: dict, dims: list[str]) -> list[str]:
    code = metric["code"]
    name = metric["name"]
    out = []
    if "channel" not in dims:
        out.append(f"按渠道对比{name}")
    if "dt" not in dims:
        out.append(f"最近 30 天每日{name}趋势")
    if "store_id" not in dims:
        out.append(f"各门店{name}排行")
    if code == "gmv_net":
        out.append("各渠道支付 GMV（含退款）和退款率分别是多少？")
    elif code == "refund_rate":
        out.append("各渠道退款金额和退款订单数对比")
    elif code == "gmv_pay":
        out.append("各渠道净 GMV（扣除退款）对比")
    return out[:3]


def _build_chart_spec(metric: dict, dims: list[str], rows: list[dict], chart_type: str) -> dict:
    ct = chart_type if chart_type in ALLOWED_CHARTS else ("kpi" if not dims else ("line" if "dt" in dims else "bar"))
    if not dims:
        ct = "kpi"
    x_col = dims[0] if dims else None
    series_col = dims[1] if len(dims) > 1 else None
    return {
        "type": ct,
        "title": f"{metric['name']}" + (f"（按{DIM_LABELS.get(x_col, x_col)}）" if x_col else "汇总"),
        "x": x_col,
        "series": series_col,
        "y": "metric_value",
        "unit": metric.get("unit") or "",
    }


def _check_explicit_store_violation(intent: dict, store_ids_scope: list[int] | None) -> str | None:
    """检查用户是否显式请求了超出授权范围的门店 ID。"""
    if store_ids_scope is None:
        return None
    allowed_set = set(store_ids_scope)
    for f in (intent.get("filters") or []):
        if not isinstance(f, dict) or f.get("field") != "store_id":
            continue
        val = f.get("value")
        requested = []
        if isinstance(val, list):
            requested = [int(x) for x in val if str(x).isdigit()]
        elif str(val).isdigit():
            requested = [int(val)]
        unauthorized = [s for s in requested if s not in allowed_set]
        if unauthorized:
            return (
                f"越权查询拦截：当前账号仅授权查询门店 {sorted(allowed_set)}，"
                f"无权访问门店 {unauthorized} 的数据。"
            )
    return None


# ---------------------------------------------------------------------------
# Channel B：长尾探索（混合召回表 + 关系邻居扩展 -> Query Plan JSON -> 多方言编译 -> sql_guard）
# ---------------------------------------------------------------------------
_UNAVAILABLE_CONCEPT_RE = re.compile(
    r"(毛利|净利润|利润率|成本价|进价|库存|转化率|复购率|留存率|ROI|曝光|点击率|CTR|UV|PV|客流)",
    re.IGNORECASE,
)

# (字段名, 触发词, 是否为实体专属字段：找不到该字段时直接拒绝而不是静默退化)
_ADHOC_DIM_PATTERNS = [
    ("carrier", ["快递公司", "快递", "承运商", "物流商", "物流公司", "carrier"], True),
    ("reason", ["退款原因", "退货原因", "售后原因", "原因", "reason"], True),
    ("status", ["订单状态", "物流状态", "发货状态", "退款状态", "状态", "status"], False),
    ("channel", ["各渠道", "按渠道", "分渠道", "不同渠道", "渠道对比", "渠道占比", "渠道分布", "渠道", "channel"], False),
    ("store_id", ["各门店", "按门店", "分门店", "不同门店", "门店对比", "门店排行", "门店", "各店", "store_id"], False),
    ("category_id", ["各品类", "按品类", "分品类", "不同品类", "品类对比", "品类占比", "品类", "category_id"], False),
]

# 维度需要明确的分组措辞才生效（避免把过滤条件误当成分组维度，如“直播渠道的平均实付金额”）
_DIM_PHRASES = {
    "channel": ("各渠道", "按渠道", "分渠道", "不同渠道", "渠道对比", "渠道占比", "渠道分布"),
    "store_id": ("各门店", "按门店", "分门店", "不同门店", "门店对比", "门店排行", "各店"),
    "category_id": ("各品类", "按品类", "分品类", "不同品类", "品类对比", "品类占比"),
}


def _table_cols(t: dict) -> set[str]:
    return {c["name"] for c in (t.get("columns") or []) if c.get("enabled", True) and c.get("name")}


def _resolve_field(col: str, base: str, pool: dict[str, dict]) -> str | None:
    """在扩展后的表池中定位字段所属表：基表优先，其次候选表与邻居表。"""
    if base in pool and col in _table_cols(pool[base]):
        return base
    for name, t in pool.items():
        if name != base and col in _table_cols(t):
            return name
    return None


def _extract_time_range(q: str) -> dict | None:
    today = date.today()
    m_days = re.search(r"(?:最近|近)\s*(\d+)\s*天", q)
    if m_days:
        days = max(1, min(int(m_days.group(1)), 365))
        return {"start": (today - timedelta(days=days - 1)).isoformat(), "end": today.isoformat()}
    if "今天" in q or "今日" in q:
        return {"start": today.isoformat(), "end": today.isoformat()}
    if "昨天" in q or "昨日" in q:
        yd = (today - timedelta(days=1)).isoformat()
        return {"start": yd, "end": yd}
    if "本周" in q or "这周" in q:
        return {"start": (today - timedelta(days=today.weekday())).isoformat(), "end": today.isoformat()}
    if "本月" in q or "这个月" in q:
        return {"start": today.replace(day=1).isoformat(), "end": today.isoformat()}
    dates = re.findall(r"\b(20\d{2}-\d{2}-\d{2})\b", q)
    if len(dates) >= 2:
        return {"start": dates[0], "end": dates[1]}
    if len(dates) == 1:
        return {"start": dates[0], "end": dates[0]}
    return None


def _rule_parse_adhoc_plan(question: str, candidates: list[dict], neighbors: list[dict] | None = None) -> dict | None:
    """长尾探索规则解析器：在召回表 + 关系邻居的字段池中生成 Query Plan（跨表字段带 table 字段，编译器自动 JOIN）。

    保守策略：问题涉及表中不存在的业务概念（毛利/利润/库存/转化率等）或实体字段（快递公司、退款原因）
    在字段池中找不到时，返回 None 触发拦截。
    """
    q = (question or "").strip()
    q_low = q.lower()
    if not candidates or _UNAVAILABLE_CONCEPT_RE.search(q):
        return None

    pool: dict[str, dict] = {t["table_name"]: t for t in list(candidates) + list(neighbors or [])}

    # 选基表：候选表中字段词命中 + 混合召回得分
    chosen = None
    best = -1.0
    for c in candidates:
        cols = _table_cols(c)
        bonus = 0.0
        if "carrier" in cols and any(k in q_low for k in ("快递", "物流", "发货", "承运", "运单", "carrier")):
            bonus += 2.0
        if "reason" in cols and any(k in q_low for k in ("退款原因", "退货原因", "售后原因", "原因", "reason")):
            bonus += 2.0
        if "refund_amount" in cols and any(k in q_low for k in ("退款", "退货", "refund")):
            bonus += 1.0
        if "pay_amount" in cols and any(k in q_low for k in ("实付", "支付", "订单明细", "pay_amount")):
            bonus += 1.5
        sc = float(c.get("hybrid_score") or 0) + bonus
        if sc > best:
            best = sc
            chosen = c
    if not chosen:
        return None
    base = chosen["table_name"]

    select_items: list[dict] = []
    dims: list[str] = []
    wants_trend = any(k in q for k in ("趋势", "每日", "每天", "按天", "按日", "走势", "逐日"))
    wants_month = any(k in q for k in ("每月", "按月", "月度"))
    if (wants_trend or wants_month) and chosen.get("time_col") and chosen["time_col"] in _table_cols(chosen):
        select_items.append({"type": "date_trunc", "field": chosen["time_col"],
                             "granularity": "month" if wants_month else "day", "alias": "dt"})
        dims.append("dt")

    for col_name, kws, required in _ADHOC_DIM_PATTERNS:
        if not any(k in q_low for k in kws):
            continue
        phrases = _DIM_PHRASES.get(col_name)
        if phrases and not any(p in q for p in phrases):
            continue
        owner = _resolve_field(col_name, base, pool)
        if owner is None:
            if required:
                return None
            continue
        item = {"type": "dim", "field": col_name, "alias": col_name}
        if owner != base:
            item["table"] = owner
        select_items.append(item)
        dims.append(col_name)

    agg_func = None
    agg_label = "记录数"
    if any(k in q_low for k in ("平均", "均值", "avg")):
        agg_func, agg_label = "AVG", "平均值"
    elif any(k in q_low for k in ("最大", "最高", "峰值", "max")):
        agg_func, agg_label = "MAX", "最大值"
    elif any(k in q_low for k in ("最小", "最低", "min")):
        agg_func, agg_label = "MIN", "最小值"
    elif any(k in q_low for k in ("总额", "总金额", "合计", "总和", "金额", "sum")):
        agg_func, agg_label = "SUM", "总额"
    elif any(k in q_low for k in ("单量", "发货量", "数量", "笔数", "条数", "次数", "记录数", "统计", "分布", "排行", "占比", "多少", "count")):
        agg_func, agg_label = "COUNT", "记录数"
    if agg_func is None:
        return None

    agg_item: dict
    if agg_func == "COUNT":
        agg_item = {"type": "agg", "func": "COUNT", "field": "*", "alias": "metric_value"}
    else:
        if any(k in q_low for k in ("退款", "退货", "refund")):
            field, agg_label = "refund_amount", f"{agg_label}(退款金额)"
        elif any(k in q_low for k in ("实付", "支付", "金额", "客单", "pay_amount")):
            field, agg_label = "pay_amount", f"{agg_label}(实付金额)"
        elif "pay_amount" in _table_cols(chosen):
            field, agg_label = "pay_amount", f"{agg_label}(实付金额)"
        elif "refund_amount" in _table_cols(chosen):
            field, agg_label = "refund_amount", f"{agg_label}(退款金额)"
        else:
            return None
        owner = _resolve_field(field, base, pool)
        if owner is None:
            return None
        agg_item = {"type": "agg", "func": agg_func, "field": field, "alias": "metric_value"}
        if owner != base:
            agg_item["table"] = owner
    select_items.append(agg_item)

    if not dims and float(chosen.get("keyword_score") or 0) < 0.25:
        return None

    filters: list[dict] = []
    channel_owner = _resolve_field("channel", base, pool)
    if channel_owner and "channel" not in dims:
        for ch in ("直播", "搜索", "私域", "活动页"):
            if ch in q:
                f = {"field": "channel", "op": "=", "value": ch}
                if channel_owner != base:
                    f["table"] = channel_owner
                filters.append(f)
                break
    store_owner = _resolve_field("store_id", base, pool)
    if store_owner:
        store_matches = re.findall(r"(?:门店\s*#?|store_id\s*=?\s*|(\d+)号店)(\d+)?", q, re.IGNORECASE)
        explicit_stores = [int(g1 or g2) for g1, g2 in store_matches if (g1 or g2) and str(g1 or g2).isdigit()]
        if explicit_stores:
            uniq = sorted(set(explicit_stores))
            f = {"field": "store_id", "op": "=" if len(uniq) == 1 else "IN", "value": uniq[0] if len(uniq) == 1 else uniq}
            if store_owner != base:
                f["table"] = store_owner
            filters.append(f)

    tr = _extract_time_range(q)
    time_range = None
    if tr and chosen.get("time_col") and chosen["time_col"] in _table_cols(chosen):
        time_range = {"field": chosen["time_col"], **tr}

    if not dims:
        chart = "kpi"
    elif "dt" in dims:
        chart = "line"
    elif any(k in q for k in ("占比", "比例", "构成", "分布", "饼图")):
        chart = "pie"
    else:
        chart = "bar"

    top_m = re.search(r"(?:top|前)\s*(\d+)", q, re.IGNORECASE)
    limit = int(top_m.group(1)) if top_m else 100

    return {
        "table": base,
        "select": select_items,
        "filters": filters,
        "time_range": time_range,
        "order_by": [{"field": "dt", "direction": "ASC"}] if dims == ["dt"] else [{"field": "metric_value", "direction": "DESC"}],
        "limit": limit,
        "chart": chart,
        "title": f"{chosen.get('display_name') or base} · {agg_label}",
        "agg_label": agg_label,
        "parser": "rule_adhoc",
    }


def _llm_parse_adhoc_plan(
    question: str,
    candidates: list[dict],
    neighbors: list[dict],
    relations: list[dict],
    matched_terms: list[dict],
) -> dict | None:
    """调用 LLM 生成 Query Plan JSON（允许使用关系白名单内的 JOIN，绝不输出 SQL）。"""
    cfg = LLMService.default_llm(with_secret=True)
    if not cfg:
        return None
    if not int(cfg.get("is_local_llm") or 0) and not (cfg.get("api_key") or "").strip():
        return None
    if not candidates:
        return None

    def block(t: dict, role: str) -> str:
        col_lines = []
        for c in (t.get("columns") or []):
            note = (c.get("custom_comment") or c.get("comment") or "").strip()
            col_lines.append(f"  - {c['name']} ({c.get('type', 'varchar')}, role={c.get('role', 'dim')}): {note or '无注释'}")
        return (
            f"表名: {t['table_name']} ({t.get('display_name') or ''}, 角色={role}, 方言={t.get('datasource_type', 'doris')})\n"
            f"表注释: {t.get('effective_comment') or ''}\n"
            f"默认时间列: {t.get('time_col') or '无'} | 行权限列: {t.get('row_scope_col') or '无'}\n"
            f"可用字段:\n" + "\n".join(col_lines)
        )

    schema_blocks = [block(t, "候选基表，可作为 table") for t in candidates]
    schema_blocks += [block(t, "关系邻居，只能通过 JOIN 或字段 table 引用") for t in neighbors]
    rel_lines = "\n".join(
        f"- {r['left_table']}.{r['left_col']} = {r['right_table']}.{r['right_col']} "
        f"（默认 {r.get('join_type') or 'LEFT'} JOIN）：{r.get('description') or ''}"
        for r in relations
        if r["left_table"] in {t["table_name"] for t in candidates + neighbors}
        and r["right_table"] in {t["table_name"] for t in candidates + neighbors}
    ) or "（无可用关联关系，禁止跨表）"
    terms_desc = "\n".join(
        f"- {t['term']} ({t.get('synonyms') or ''}): {t.get('description') or ''}"
        for t in (matched_terms or [])[:6]
    ) or "（无）"

    today_str = date.today().isoformat()
    system_prompt = (
        "你是企业级 Data Agent 的长尾探索 Query Plan 解析器。\n"
        "严禁输出任何 SQL 语句！只能输出一个严格合法的 JSON Query Plan 对象，由服务端编译器转为对应数据库方言 SQL。\n"
        f"当前日期：{today_str}。\n"
        "严格约束：\n"
        "1. table 只能是「候选基表」之一；字段 table 与 joins 只能引用给定的表。\n"
        "2. 跨表字段请在字段上写 \"table\" 指明所属表（编译器会按下方关联关系自动 JOIN），不要自行编造关联键。\n"
        "3. 只能使用下方列出的字段名；业务概念在字段中根本不存在时（如毛利、利润、库存、转化率），"
        "table 设为 null，并在 reject_reason 中说明原因。\n"
        "4. 聚合函数 func 仅限：COUNT, COUNT_DISTINCT, SUM, AVG, MAX, MIN。\n"
        "5. 过滤操作符 op 仅限：=, !=, >, >=, <, <=, IN, LIKE, IS_NULL, IS_NOT_NULL。\n"
        "6. 图表 chart 仅限：kpi, line, bar, pie, table。\n\n"
        "【候选表与关系邻居（已通过注释与权限门禁）】\n"
        + "\n\n".join(schema_blocks)
        + f"\n\n【可用关联关系（白名单）】\n{rel_lines}\n\n"
        f"【命中业务术语】\n{terms_desc}\n\n"
        "输出 JSON 格式：\n"
        '{"table": "候选基表名或null", "title": "简短标题", "select": ['
        '{"type": "dim", "table": "可选，所属表", "field": "carrier", "alias": "carrier"}, '
        '{"type": "agg", "func": "COUNT", "field": "*", "alias": "metric_value"}], '
        '"filters": [{"table": "可选", "field": "status", "op": "=", "value": "SHIPPED"}], '
        '"time_range": {"field": "updated_at", "start": "YYYY-MM-DD", "end": "YYYY-MM-DD"} 或 null, '
        '"order_by": [{"field": "metric_value", "direction": "DESC"}], "limit": 100, "chart": "bar", "reject_reason": null}'
    )
    try:
        raw = LLMService.chat_complete(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": question},
            ],
            {**cfg, "temperature": 0.0, "max_tokens": 700},
            think=False,
        )
        obj = _extract_json_obj(raw)
        if obj and isinstance(obj, dict):
            obj["parser"] = f"llm_adhoc:{cfg.get('model_name') or 'default'}"
            return obj
    except Exception:
        return None
    return None


def _build_adhoc_chart_spec(title: str, dim_aliases: list[str], agg_aliases: list[str], chart_type: str) -> dict:
    ct = chart_type if chart_type in ("kpi", "line", "bar", "pie", "table") else ("kpi" if not dim_aliases else "bar")
    if not dim_aliases:
        ct = "kpi"
    return {
        "type": ct,
        "title": title,
        "x": dim_aliases[0] if dim_aliases else None,
        "series": dim_aliases[1] if len(dim_aliases) > 1 else None,
        "y": agg_aliases[0] if agg_aliases else "metric_value",
        "unit": "",
    }


def _build_adhoc_summary(base_meta: dict, title: str, dim_aliases: list[str], agg_aliases: list[str],
                         rows: list[dict], injected_policy: str | None, joins: list[dict]) -> str:
    join_txt = ""
    if joins:
        join_txt = "，已按关系白名单关联 " + "、".join(j["table"] for j in joins)
    prefix = (f"【非标准口径·白名单表探索】基于表 `{base_meta['table_name']}`（{base_meta.get('display_name') or ''}）"
              f"实时计算{join_txt}。")
    scope_txt = f"（已按行权限过滤：{injected_policy}）" if injected_policy else ""
    val_col = agg_aliases[0] if agg_aliases else "metric_value"
    if not rows:
        return f"{prefix}未查询到符合条件的数据{scope_txt}。"
    if not dim_aliases:
        return f"{prefix}{title} 结果为 **{rows[0].get(val_col)}**{scope_txt}。"
    d0 = dim_aliases[0]
    label_col = "store_label" if d0 == "store_id" else ("category_label" if d0 == "category_id" else d0)
    top_rows = sorted(rows, key=lambda r: float(r.get(val_col) or 0), reverse=True)
    top1 = top_rows[0]
    total = sum(float(r.get(val_col) or 0) for r in rows)
    return (
        f"{prefix}共返回 {len(rows)} 条分组结果，排名前列为「{top1.get(label_col) or top1.get(d0)}」（{top1.get(val_col)}），"
        f"合计 {round(total, 2)}{scope_txt}。如需长期复用该口径，建议沉淀为标准指标视图。"
    )


_ADHOC_FOLLOWUPS = ["各渠道净 GMV 对比", "各快递公司发货单量对比", "按退款原因统计退款记录数"]


def _adhoc_blocked(q, user, sid, t0, reason, available_brief, matched_terms, retrieval_trace,
                   audit_intent=None, metric_code=None, sql=None, query_plan=None, extra_intent=None):
    rec_id = _record_audit(
        user, sid, q,
        metric_code=metric_code,
        intent=audit_intent or {"route": "adhoc_explore", "retrieval": retrieval_trace},
        final_sql=sql,
        blocked=True,
        block_reason=reason,
        elapsed_ms=int((time.time() - t0) * 1000),
    )
    return {
        "record_id": rec_id,
        "session_id": sid,
        "question": q,
        "route_channel": "adhoc_explore",
        "is_standard_metric": False,
        "blocked": True,
        "block_reason": reason,
        "available_metrics": available_brief,
        "table_retrieval": retrieval_trace,
        "query_plan": query_plan,
        "matched_terms": [t["term"] for t in matched_terms],
        "sql": sql,
        "rows": [],
        "columns": [],
        "summary": reason,
        "followups": _ADHOC_FOLLOWUPS if not extra_intent else [],
    }


def _ask_adhoc_explore(
    q: str,
    user: dict | None,
    sid: str,
    policy: dict,
    matched_terms: list[dict],
    available_brief: list[dict],
    t0: float,
) -> dict:
    """Channel B：混合召回表 -> 关系邻居扩展 -> Query Plan -> 多方言编译（含白名单 JOIN）-> sql_guard -> 只读执行。"""
    retrieval = table_catalog_service.retrieve_tables(
        q, user=user, policy=policy, matched_terms=matched_terms, top_k=3, expand=True
    )
    candidates = retrieval.get("candidates") or []
    neighbors = retrieval.get("neighbors") or []
    relations = table_catalog_service.list_relations(enabled_only=True)
    retrieval_trace = {
        "retrieval_mode": retrieval.get("retrieval_mode"),
        "total_indexed": retrieval.get("total_indexed"),
        "eligible_count": retrieval.get("eligible_count"),
        "top_k": retrieval.get("top_k"),
        "expanded_keywords": retrieval.get("expanded_keywords") or [],
        "recalled_tables": [
            {
                "table_name": c["table_name"],
                "display_name": c.get("display_name"),
                "hybrid_score": c.get("hybrid_score"),
                "vector_score": c.get("vector_score"),
                "keyword_score": c.get("keyword_score"),
                "matched_keywords": c.get("matched_keywords") or [],
            }
            for c in candidates
        ],
        "neighbor_tables": [
            {"table_name": n["table_name"], "display_name": n.get("display_name"), "expanded_via": n.get("expanded_via")}
            for n in neighbors
        ],
        "relations": [
            {"left": f"{r['left_table']}.{r['left_col']}", "right": f"{r['right_table']}.{r['right_col']}",
             "join_type": r.get("join_type"), "description": r.get("description") or ""}
            for r in retrieval.get("relations") or []
        ],
        "filtered_out": retrieval.get("filtered_out") or [],
    }

    if not candidates:
        metric_names = "、".join(f"{m['name']}({m['code']})" for m in available_brief)
        filtered_hint = ""
        if retrieval.get("filtered_out"):
            reasons = "；".join(f"{x['table_name']}({x['reason']})" for x in retrieval["filtered_out"][:3])
            filtered_hint = f" 被门禁过滤的表：{reasons}。"
        reason = (
            f"语义与白名单约束拦截：未命中已发布标准指标，也未召回到符合条件的有注释白名单探索表。{filtered_hint}"
            f"当前可问标准指标：{metric_names}。"
        )
        return _adhoc_blocked(q, user, sid, t0, reason, available_brief, matched_terms, retrieval_trace)

    pool = {t["table_name"]: t for t in candidates + neighbors}
    rule_plan = _rule_parse_adhoc_plan(q, candidates, neighbors)
    llm_plan = _llm_parse_adhoc_plan(q, candidates, neighbors, relations, matched_terms)

    cand_map = {c["table_name"]: c for c in candidates}
    plan = None
    reject_reason = None
    if llm_plan:
        if llm_plan.get("table") in cand_map:
            plan = llm_plan
            # 保留规则捕获的显式门店过滤，防止 LLM 遗漏越权条件
            if rule_plan:
                rule_store_filters = [f for f in (rule_plan.get("filters") or []) if f.get("field") == "store_id"]
                if rule_store_filters and not any(f.get("field") == "store_id" for f in (plan.get("filters") or [])):
                    plan["filters"] = list(plan.get("filters") or []) + rule_store_filters
        else:
            reject_reason = llm_plan.get("reject_reason")
    if plan is None and rule_plan and not reject_reason:
        plan = rule_plan

    if not plan or plan.get("table") not in cand_map:
        metric_names = "、".join(f"{m['name']}({m['code']})" for m in available_brief)
        detail = f"（{reject_reason}）" if reject_reason else "（候选表及关系邻居中缺少该问题所需的业务字段，拒绝臆造计算）"
        if retrieval.get("filtered_out"):
            reasons = "；".join(f"{x['table_name']}：{x['reason']}" for x in retrieval["filtered_out"][:3])
            detail += f" 门禁过滤：{reasons}。"
        reason = f"语义约束拦截：未命中已发布标准指标，且无法在白名单探索表中构造合法查询计划{detail}当前可问标准指标：{metric_names}。"
        return _adhoc_blocked(q, user, sid, t0, reason, available_brief, matched_terms, retrieval_trace,
                              audit_intent={"route": "adhoc_explore", "retrieval": retrieval_trace, "reject_reason": reject_reason})

    base_meta = cand_map[plan["table"]]

    # 显式门店越权拦截（在编译前检查）
    store_violation = _check_explicit_store_violation(plan, policy.get("store_ids_scope"))
    if store_violation:
        return _adhoc_blocked(q, user, sid, t0, store_violation, available_brief, matched_terms, retrieval_trace,
                              audit_intent={"route": "adhoc_explore", "plan": plan, "retrieval": retrieval_trace},
                              metric_code=f"explore:{base_meta['table_name']}", query_plan=plan)

    # 多表 Query Plan -> 方言 SQL（JOIN 只能走关系白名单）
    compiled = query_compiler.compile_query_plan(
        plan,
        pool,
        relations=relations,
        dialect=base_meta.get("datasource_type") or "doris",
        max_rows=int(policy.get("max_rows") or 1000),
    )
    if not compiled.get("ok"):
        reason = f"Query Plan 编译拦截：{compiled.get('error')}"
        return _adhoc_blocked(q, user, sid, t0, reason, available_brief, matched_terms, retrieval_trace,
                              audit_intent={"route": "adhoc_explore", "plan": plan, "retrieval": retrieval_trace},
                              metric_code=f"explore:{base_meta['table_name']}", query_plan=plan)

    # sql_guard：白名单表校验 + 按表/别名的行权限注入 + LIMIT 封顶
    guard = sql_guard.validate_and_rewrite(
        compiled["sql"],
        allowed_tables=compiled["tables_used"],
        store_ids=policy.get("store_ids_scope"),
        max_rows=int(policy.get("max_rows") or 1000),
        require_store_scope=not policy.get("all_stores"),
        dialect=compiled.get("sqlglot_dialect") or "mysql",
        scope_map=compiled.get("scope_map"),
    )
    if not guard.get("ok"):
        reason = f"SQL 守卫拦截：{guard.get('error')}"
        return _adhoc_blocked(q, user, sid, t0, reason, available_brief, matched_terms, retrieval_trace,
                              audit_intent={"route": "adhoc_explore", "plan": compiled["normalized_plan"], "retrieval": retrieval_trace},
                              metric_code=f"explore:{base_meta['table_name']}", sql=compiled["sql"],
                              query_plan=compiled["normalized_plan"])

    final_sql = guard["sql"]
    try:
        conn = _doris_ro_conn(timeout=8)
        try:
            with conn.cursor() as cur:
                cur.execute(final_sql)
                cols = [d[0] for d in (cur.description or [])]
                rows = [doris_service._safe_row(r) for r in (cur.fetchall() or [])]
        finally:
            conn.close()
    except Exception as e:
        raise RuntimeError(f"Doris 只读探索查询失败：{e}")

    elapsed_ms = int((time.time() - t0) * 1000)
    display_rows = []
    for r in rows:
        item = dict(r)
        if "store_id" in item:
            item["store_label"] = _dim_display("store_id", item["store_id"])
        if "category_id" in item:
            item["category_label"] = _dim_display("category_id", item["category_id"])
        display_rows.append(item)

    dim_aliases = compiled.get("dim_aliases") or []
    agg_aliases = compiled.get("agg_aliases") or []
    title = compiled["normalized_plan"].get("title") or base_meta.get("display_name") or base_meta["table_name"]
    chart = _build_adhoc_chart_spec(title, dim_aliases, agg_aliases, compiled.get("chart") or "bar")
    summary = _build_adhoc_summary(base_meta, title, dim_aliases, agg_aliases, display_rows,
                                   guard.get("injected_policy"), compiled.get("joins") or [])

    rec_id = _record_audit(
        user, sid, q,
        metric_code=f"explore:{base_meta['table_name']}",
        metric_version=0,
        intent={"route": "adhoc_explore", "plan": compiled["normalized_plan"], "retrieval": retrieval_trace,
                "joins": compiled.get("joins") or []},
        final_sql=final_sql,
        blocked=False,
        row_count=len(display_rows),
        elapsed_ms=elapsed_ms,
        chart=chart,
        summary=summary,
    )

    return {
        "record_id": rec_id,
        "session_id": sid,
        "question": q,
        "route_channel": "adhoc_explore",
        "is_standard_metric": False,
        "blocked": False,
        "block_reason": None,
        "metric": None,
        "explore_table": {
            "table_name": base_meta["table_name"],
            "display_name": base_meta.get("display_name"),
            "domain": base_meta.get("domain"),
            "comment": base_meta.get("effective_comment"),
            "datasource_type": base_meta.get("datasource_type") or "doris",
            "row_scope_col": base_meta.get("row_scope_col"),
            "badge": "非标准口径 · 白名单表探索",
        },
        "joins": compiled.get("joins") or [],
        "tables_used": compiled.get("tables_used") or [],
        "table_retrieval": retrieval_trace,
        "query_plan": compiled["normalized_plan"],
        "dialect": compiled.get("dialect") or "doris",
        "policy": {
            "scope_name": policy.get("scope_name"),
            "all_stores": policy.get("all_stores"),
            "store_ids": policy.get("store_ids_scope"),
            "injected_filter": guard.get("injected_policy") or "全部数据（管理员）",
        },
        "guard": {
            "ast_verified": True,
            "tables": guard.get("tables") or [],
            "limit": guard.get("limit"),
            "readonly_account": DORIS_RO_USER or "doris_ro(guarded)",
            "parser": plan.get("parser") or "rule_adhoc",
            "dialect": compiled.get("dialect") or "doris",
        },
        "matched_terms": [t["term"] for t in matched_terms],
        "chart": chart,
        "columns": cols,
        "rows": display_rows,
        "row_count": len(display_rows),
        "elapsed_ms": elapsed_ms,
        "sql": final_sql,
        "summary": summary,
        "followups": list(_ADHOC_FOLLOWUPS),
    }


def _format_table_context(ret: dict) -> str:
    """把召回的表（含关系邻居）与关系白名单格式化为 LLM 上下文。"""
    tables = (ret.get("candidates") or []) + (ret.get("neighbors") or [])
    if not tables:
        return ""
    lines = []
    for t in tables:
        col_parts = []
        for c in (t.get("columns") or [])[:12]:
            note = (c.get("custom_comment") or c.get("comment") or "").strip()
            col_parts.append(f"{c['name']}({c.get('type', '')})" + (f"：{note}" if note else ""))
        lines.append(f"- {t['table_name']}（{t.get('display_name') or ''}）：{t.get('effective_comment') or ''}\n  字段：{'；'.join(col_parts)}")
    names = {t["table_name"] for t in tables}
    rel_lines = [
        f"  {r['left_table']}.{r['left_col']} = {r['right_table']}.{r['right_col']}"
        for r in table_catalog_service.list_relations(enabled_only=True)
        if r["left_table"] in names and r["right_table"] in names
    ]
    if rel_lines:
        lines.append("可关联关系：\n" + "\n".join(rel_lines))
    return "\n".join(lines)


def _touch_session(session_id: str, user: dict | None, question: str = "") -> None:
    """确保 ask_session 存在并更新标题、消息数与更新时间。"""
    if not session_id:
        return
    uid = (user or {}).get("id")
    uname = (user or {}).get("username") or "anonymous"
    title_hint = (question or "").strip().replace("\n", " ")[:36] or "新会话"
    try:
        row = query("SELECT session_id, title, message_count FROM ask_session WHERE session_id=%s", (session_id,), one=True)
        if not row:
            insert("ask_session", {
                "session_id": session_id,
                "user_id": uid,
                "username": uname,
                "title": title_hint,
                "message_count": 1 if question else 0,
            })
        else:
            cnt_row = query("SELECT COUNT(*) AS c FROM ask_record WHERE session_id=%s", (session_id,), one=True)
            cnt = int((cnt_row or {}).get("c") or 0)
            cur_title = (row.get("title") or "").strip()
            new_title = title_hint if (not cur_title or cur_title == "新会话") and question else cur_title
            execute(
                "UPDATE ask_session SET title=%s, message_count=%s, update_time=CURRENT_TIMESTAMP WHERE session_id=%s",
                (new_title, cnt, session_id),
            )
    except Exception as e:
        print(f"[ask_session] 更新会话失败: {e}")


def _save_turn_response(res: dict) -> None:
    """将完整问数响应（含召回结果、JOIN、Query Plan、图表、前 200 行数据）持久化到 ask_record.response_json。"""
    rec_id = res.get("record_id")
    if not rec_id:
        return
    try:
        snapshot = dict(res)
        rows = snapshot.get("rows")
        if isinstance(rows, list) and len(rows) > 200:
            snapshot["rows"] = rows[:200]
            snapshot["rows_truncated_for_history"] = True
        execute("UPDATE ask_record SET response_json=%s WHERE id=%s", (dumps(snapshot), int(rec_id)))
    except Exception as e:
        print(f"[ask_record] 保存 response_json 失败: {e}")


def ask(question: str, user: dict | None, session_id: str | None = None) -> dict:
    """统一入口：执行两通道问数并自动持久化会话与完整召回/查询结果。"""
    res = _ask_core(question, user=user, session_id=session_id)
    if isinstance(res, dict):
        sid = res.get("session_id") or (session_id or "").strip()
        _save_turn_response(res)
        if sid:
            _touch_session(sid, user, question)
    return res


def _ask_core(question: str, user: dict | None, session_id: str | None = None) -> dict:
    """执行一次受控自然语言问数。"""
    t0 = time.time()
    q = (question or "").strip()
    if not q:
        raise ValueError("请输入要查询的业务问题")
    sid = (session_id or "").strip() or uuid.uuid4().hex[:16]

    # 1. 权限策略校验（严格服务端读取）
    policy = metric_service.resolve_user_policy(user)
    if not policy:
        reason = "未授权拦截：当前账号未配置问数权限策略，无权执行数据查询（请联系管理员在「指标口径 → 权限策略」中授权）。"
        rec_id = _record_audit(user, sid, q, blocked=True, block_reason=reason, elapsed_ms=int((time.time() - t0) * 1000))
        return {
            "record_id": rec_id,
            "session_id": sid,
            "question": q,
            "blocked": True,
            "block_reason": reason,
            "available_metrics": [],
            "sql": None,
            "rows": [],
            "columns": [],
            "summary": reason,
            "followups": [],
        }

    # 2. 拦截明显 SQL 注入或探测系统表/业务库的意图
    if _SQL_INJECTION_RE.search(q):
        reason = "安全拦截：检测到禁止的 SQL 操作或非授权系统表/业务库探测，Data Agent 仅允许查询已发布的 Doris 指标视图。"
        rec_id = _record_audit(user, sid, q, blocked=True, block_reason=reason, elapsed_ms=int((time.time() - t0) * 1000))
        return {
            "record_id": rec_id,
            "session_id": sid,
            "question": q,
            "blocked": True,
            "block_reason": reason,
            "available_metrics": [],
            "sql": None,
            "rows": [],
            "columns": [],
            "summary": reason,
            "followups": [],
        }

    # 3. 获取所有指标、已发布指标、当前用户可见指标
    all_metrics = metric_service.list_metrics(published_only=False)
    published_metrics = [m for m in all_metrics if m.get("publish_status") == "published"]
    allowed_codes = set(policy.get("allowed_metrics") or [])
    visible_metrics = (
        published_metrics
        if policy.get("all_metrics")
        else [m for m in published_metrics if m["code"] in allowed_codes]
    )
    available_brief = [{"code": m["code"], "name": m["name"], "unit": m["unit"], "caliber_tags": m.get("caliber_tags") or []} for m in visible_metrics]

    if not published_metrics:
        reason = "暂无已发布指标：请管理员先在「指标口径」页面点击「一键发布至 Doris」创建指标视图。"
        rec_id = _record_audit(user, sid, q, blocked=True, block_reason=reason, elapsed_ms=int((time.time() - t0) * 1000))
        return {
            "record_id": rec_id,
            "session_id": sid,
            "question": q,
            "blocked": True,
            "block_reason": reason,
            "available_metrics": [],
            "sql": None,
            "rows": [],
            "columns": [],
            "summary": reason,
            "followups": [],
        }

    # 4. 语义召回（统一混合索引）：术语（精确 + 混合）、示例（混合）、表（混合 + 门禁 + 关系邻居）、指标（混合，仅保留可见指标）
    matched_terms = semantic_recall.recall_terms(q, top_k=6)
    exact_terms = [t for t in matched_terms if t.get("recall") == "exact"]
    matched_examples = semantic_recall.recall_examples(q, top_k=3)
    table_ret = table_catalog_service.retrieve_tables(
        q, user=user, policy=policy, matched_terms=matched_terms, top_k=3, expand=True
    )
    table_context = _format_table_context(table_ret)
    recalled_codes = [m["code"] for m in semantic_recall.recall_metrics(q, extra_terms=exact_terms, top_k=6)]
    prompt_metrics = [m for m in visible_metrics if m["code"] in recalled_codes] or visible_metrics[:8]
    prompt_metrics.sort(key=lambda m: recalled_codes.index(m["code"]) if m["code"] in recalled_codes else 999)

    # 4.5 两层路由预判：若明确请求标准指标视图不包含的长尾维度（如快递公司/退款原因/订单状态），直接路由至 Channel B
    if re.search(
        r"(快递公司|快递|承运商|物流商|物流公司|发货单量|发货状态|物流状态|退款原因|退货原因|售后原因|订单状态|退款状态|carrier|reason|tracking_no)",
        q,
        re.IGNORECASE,
    ):
        return _ask_adhoc_explore(q, user, sid, policy, matched_terms, available_brief, t0)

    # 5. Channel A 意图解析：规则先做基准，LLM 在可用时补充（防止 LLM 瞎编不存在的指标）
    rule_intent = _rule_parse_intent(q, all_metrics, exact_terms)
    llm_intent = _llm_parse_intent(q, prompt_metrics, matched_terms, matched_examples, table_context)
    intent = rule_intent
    if llm_intent and llm_intent.get("metric_code"):
        # 若 LLM 返回了合法指标，融合 LLM 的 dims/time/filters/chart，但保留规则捕获的显式门店越权过滤
        intent = {
            **rule_intent,
            **{k: v for k, v in llm_intent.items() if v not in (None, "", [])},
        }
        # 确保规则抓到的显式门店过滤不被 LLM 丢掉（防止越权绕过）
        rule_store_filters = [f for f in (rule_intent.get("filters") or []) if f.get("field") == "store_id"]
        if rule_store_filters and not any(f.get("field") == "store_id" for f in (intent.get("filters") or [])):
            intent["filters"] = list(intent.get("filters") or []) + rule_store_filters

    metric_code = intent.get("metric_code")
    if not metric_code:
        # Channel A 未命中任何标准指标 -> 自动回落至 Channel B（混合召回白名单有注释表 -> Query Plan JSON -> 多方言编译）
        return _ask_adhoc_explore(q, user, sid, policy, matched_terms, available_brief, t0)

    # 6. 校验指标是否已发布 + 是否授权给当前用户
    metric_obj = next((m for m in all_metrics if m["code"] == metric_code), None)
    if not metric_obj or metric_obj.get("publish_status") != "published":
        reason = f"未发布指标拦截：指标 `{metric_code}` 尚未发布为 Doris 视图，禁止执行查询。"
        rec_id = _record_audit(user, sid, q, metric_code=metric_code, intent=intent, blocked=True, block_reason=reason, elapsed_ms=int((time.time() - t0) * 1000))
        return {
            "record_id": rec_id,
            "session_id": sid,
            "question": q,
            "blocked": True,
            "block_reason": reason,
            "available_metrics": available_brief,
            "sql": None,
            "rows": [],
            "columns": [],
            "summary": reason,
            "followups": [],
        }

    if not policy.get("all_metrics") and metric_code not in allowed_codes:
        reason = f"权限拦截：当前账号（{policy.get('scope_name')}）无权查询指标「{metric_obj['name']}（{metric_code}）」。"
        rec_id = _record_audit(
            user, sid, q,
            metric_code=metric_code,
            metric_version=metric_obj.get("version"),
            intent=intent,
            blocked=True,
            block_reason=reason,
            elapsed_ms=int((time.time() - t0) * 1000),
        )
        return {
            "record_id": rec_id,
            "session_id": sid,
            "question": q,
            "blocked": True,
            "block_reason": reason,
            "available_metrics": available_brief,
            "sql": None,
            "rows": [],
            "columns": [],
            "summary": reason,
            "followups": [f"各渠道{visible_metrics[0]['name']}对比"] if visible_metrics else [],
        }

    # 7. 校验显式门店越权请求
    store_violation = _check_explicit_store_violation(intent, policy.get("store_ids_scope"))
    if store_violation:
        rec_id = _record_audit(
            user, sid, q,
            metric_code=metric_code,
            metric_version=metric_obj.get("version"),
            intent=intent,
            blocked=True,
            block_reason=store_violation,
            elapsed_ms=int((time.time() - t0) * 1000),
        )
        return {
            "record_id": rec_id,
            "session_id": sid,
            "question": q,
            "blocked": True,
            "block_reason": store_violation,
            "available_metrics": available_brief,
            "sql": None,
            "rows": [],
            "columns": [],
            "summary": store_violation,
            "followups": [f"各渠道{metric_obj['name']}对比", f"各门店{metric_obj['name']}排行"],
        }

    # 8. 服务端拼装受控 SQL + sql_guard AST 校验与行权限注入
    raw_sql = _build_controlled_sql(metric_obj, intent)
    guard = sql_guard.validate_and_rewrite(
        raw_sql,
        allowed_tables=[metric_obj["view_name"]],
        store_ids=policy.get("store_ids_scope"),
        max_rows=int(policy.get("max_rows") or 1000),
        require_store_scope=not policy.get("all_stores"),
    )
    if not guard.get("ok"):
        reason = f"SQL 守卫拦截：{guard.get('error')}"
        rec_id = _record_audit(
            user, sid, q,
            metric_code=metric_code,
            metric_version=metric_obj.get("version"),
            intent=intent,
            final_sql=raw_sql,
            blocked=True,
            block_reason=reason,
            elapsed_ms=int((time.time() - t0) * 1000),
        )
        return {
            "record_id": rec_id,
            "session_id": sid,
            "question": q,
            "blocked": True,
            "block_reason": reason,
            "available_metrics": available_brief,
            "sql": raw_sql,
            "rows": [],
            "columns": [],
            "summary": reason,
            "followups": [],
        }

    final_sql = guard["sql"]

    # 9. 执行 Doris 只读查询
    try:
        conn = _doris_ro_conn(timeout=8)
        try:
            with conn.cursor() as cur:
                cur.execute(final_sql)
                cols = [d[0] for d in (cur.description or [])]
                rows = [doris_service._safe_row(r) for r in (cur.fetchall() or [])]
        finally:
            conn.close()
    except Exception as e:
        raise RuntimeError(f"Doris 只读查询失败：{e}")

    elapsed_ms = int((time.time() - t0) * 1000)
    dims = [d for d in (intent.get("dims") or []) if d in ALLOWED_DIMS]

    # 补充展示标签列（前端图表友好）
    display_rows = []
    for r in rows:
        item = dict(r)
        if "store_id" in item:
            item["store_label"] = _dim_display("store_id", item["store_id"])
        if "category_id" in item:
            item["category_label"] = _dim_display("category_id", item["category_id"])
        display_rows.append(item)

    chart = _build_chart_spec(metric_obj, dims, display_rows, intent.get("chart"))
    summary = _build_summary(metric_obj, dims, display_rows, guard.get("injected_policy"))
    followups = _build_followups(metric_obj, dims)

    rec_id = _record_audit(
        user, sid, q,
        metric_code=metric_code,
        metric_version=metric_obj.get("version"),
        intent=intent,
        final_sql=final_sql,
        blocked=False,
        row_count=len(display_rows),
        elapsed_ms=elapsed_ms,
        chart=chart,
        summary=summary,
    )

    return {
        "record_id": rec_id,
        "session_id": sid,
        "question": q,
        "route_channel": "metric_catalog",
        "is_standard_metric": True,
        "dialect": "doris",
        "blocked": False,
        "block_reason": None,
        "metric": {
            "code": metric_obj["code"],
            "name": metric_obj["name"],
            "version": metric_obj["version"],
            "unit": metric_obj["unit"],
            "domain": metric_obj["domain"],
            "caliber_tags": metric_obj.get("caliber_tags") or [],
            "caliber_label": metric_obj.get("caliber_label") or "",
            "note": metric_obj["formula_note"],
            "view_name": metric_obj["view_name"],
            "owner": metric_obj.get("owner") or "数据中台",
        },
        "policy": {
            "scope_name": policy.get("scope_name"),
            "all_stores": policy.get("all_stores"),
            "store_ids": policy.get("store_ids_scope"),
            "injected_filter": guard.get("injected_policy") or "全部门店（管理员）",
        },
        "guard": {
            "ast_verified": True,
            "tables": guard.get("tables") or [],
            "limit": guard.get("limit"),
            "readonly_account": DORIS_RO_USER or "doris_ro(guarded)",
            "parser": intent.get("parser") or "rule",
        },
        "matched_terms": [t["term"] for t in matched_terms],
        "chart": chart,
        "columns": cols,
        "rows": display_rows,
        "row_count": len(display_rows),
        "elapsed_ms": elapsed_ms,
        "sql": final_sql,
        "summary": summary,
        "followups": followups,
    }


def list_sessions(user: dict | None, limit: int = 50) -> list[dict]:
    """列出当前用户的问数会话（按最近活跃倒序）。"""
    lim = min(max(int(limit or 50), 1), 100)
    uid = (user or {}).get("id")
    rows = query(
        "SELECT * FROM ask_session WHERE user_id=%s ORDER BY update_time DESC, create_time DESC LIMIT %s",
        (uid, lim),
    )
    return [row_to_dict(r) for r in rows]


def create_session(user: dict | None, title: str | None = None) -> dict:
    """显式创建一个新的空问数会话。"""
    sid = uuid.uuid4().hex[:16]
    t = (title or "").strip()[:120] or "新会话"
    insert("ask_session", {
        "session_id": sid,
        "user_id": (user or {}).get("id"),
        "username": (user or {}).get("username") or "anonymous",
        "title": t,
        "message_count": 0,
    })
    row = query("SELECT * FROM ask_session WHERE session_id=%s", (sid,), one=True)
    return row_to_dict(row) if row else {"session_id": sid, "title": t, "message_count": 0}


def _check_session_owner(session_id: str, user: dict | None) -> dict:
    row = query("SELECT * FROM ask_session WHERE session_id=%s", (session_id,), one=True)
    if not row:
        raise ValueError("会话不存在")
    uid = (user or {}).get("id")
    if row.get("user_id") != uid and (user or {}).get("role") != "admin":
        raise PermissionError("无权访问该会话")
    return row_to_dict(row)


def rename_session(session_id: str, user: dict | None, title: str) -> dict:
    _check_session_owner(session_id, user)
    t = (title or "").strip()[:120]
    if not t:
        raise ValueError("会话标题不能为空")
    execute(
        "UPDATE ask_session SET title=%s, update_time=CURRENT_TIMESTAMP WHERE session_id=%s",
        (t, session_id),
    )
    row = query("SELECT * FROM ask_session WHERE session_id=%s", (session_id,), one=True)
    return row_to_dict(row)


def delete_session(session_id: str, user: dict | None) -> None:
    _check_session_owner(session_id, user)
    execute("DELETE FROM ask_record WHERE session_id=%s", (session_id,))
    execute("DELETE FROM ask_session WHERE session_id=%s", (session_id,))


def get_session_turns(session_id: str, user: dict | None) -> dict:
    """返回指定会话的元信息及全部历史轮次（含完整召回结果与查询数据）。"""
    sess = _check_session_owner(session_id, user)
    rows = query("SELECT * FROM ask_record WHERE session_id=%s ORDER BY id ASC", (session_id,))
    turns = []
    for r in rows:
        d = row_to_dict(r)
        resp = loads(d.get("response_json"), None)
        if not isinstance(resp, dict):
            # 兼容升级前的历史记录
            resp = {
                "record_id": d["id"],
                "session_id": d.get("session_id"),
                "question": d.get("question"),
                "blocked": bool(d.get("blocked")),
                "block_reason": d.get("block_reason"),
                "sql": d.get("final_sql"),
                "chart": loads(d.get("chart_json"), None),
                "summary": d.get("summary"),
                "rows": [],
                "row_count": int(d.get("row_count") or 0),
                "elapsed_ms": int(d.get("elapsed_ms") or 0),
                "available_metrics": [],
            }
        turns.append({
            "id": d["id"],
            "question": d.get("question") or "",
            "create_time": d.get("create_time"),
            "result": resp,
        })
    return {"session": sess, "turns": turns}


def list_history(user: dict | None, limit: int = 50, all_users: bool = False):
    """查询问数历史/审计记录（普通用户仅看自己，管理员可看全部含拦截日志）。"""
    lim = min(max(int(limit or 50), 1), 200)
    if all_users and (user or {}).get("role") == "admin":
        rows = query("SELECT * FROM ask_record ORDER BY id DESC LIMIT %s", (lim,))
    else:
        uid = (user or {}).get("id")
        rows = query("SELECT * FROM ask_record WHERE user_id=%s ORDER BY id DESC LIMIT %s", (uid, lim))
    out = []
    for r in rows:
        d = row_to_dict(r)
        d["intent"] = loads(d.get("intent_json"), {})
        d["chart"] = loads(d.get("chart_json"), None)
        out.append(d)
    return out
