# -*- coding: utf-8 -*-
"""白名单探索表目录 + 表关系图（JOIN 白名单）+ 统一混合召回与门禁。

- ask_table_whitelist：长尾探索允许访问的物理表，必须有表注释（注释门禁）。
- ask_table_relation ：允许参与 JOIN 的字段对（管理员维护，问数侧只能使用这里登记的关系）。
- retrieve_tables()  ：混合召回 Top-K 表 -> 后置门禁（白名单/注释/角色/行隔离）-> 1 跳关系邻居扩展。
"""
from __future__ import annotations

import re
from datetime import datetime

from services import doris_service, hybrid_index
from utils.db import execute, insert, query, update
from utils.jsonx import dumps, loads, row_to_dict

_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")

# 默认预置的白名单探索表元数据（与 Doris dw_ecommerce 实表对齐，补充中文业务注释）
DEFAULT_WHITELIST_TABLES = [
    {
        "datasource_type": "doris",
        "database_name": "dw_ecommerce",
        "table_name": "dwd_order_item_rt",
        "display_name": "订单明细实时表",
        "table_comment": "订单明细实时表（MySQL oms_order_item -> Flink CDC -> Kafka -> Doris）",
        "custom_comment": "电商实时订单明细表，包含下单时间、支付时间、门店、品类、渠道、实付金额、退款金额及订单状态，支持按状态/渠道/门店/品类探索分析。",
        "domain": "电商交易",
        "row_scope_col": "store_id",
        "time_col": "order_time",
        "allowed_roles": ["admin", "analyst"],
        "enabled": 1,
        "columns": [
            {"name": "order_item_id", "type": "bigint", "comment": "", "custom_comment": "订单明细主键ID", "role": "id", "enabled": True},
            {"name": "order_id", "type": "bigint", "comment": "", "custom_comment": "订单号/主订单ID", "role": "id", "enabled": True},
            {"name": "order_time", "type": "datetime", "comment": "", "custom_comment": "下单时间", "role": "time", "enabled": True},
            {"name": "pay_time", "type": "datetime", "comment": "", "custom_comment": "支付时间", "role": "time", "enabled": True},
            {"name": "store_id", "type": "bigint", "comment": "", "custom_comment": "门店ID（1=华东旗舰店,2=华南直营店,3=华北精选店,4=西南体验店,5=线上自营仓）", "role": "dim", "enabled": True},
            {"name": "category_id", "type": "bigint", "comment": "", "custom_comment": "品类ID（10=数码配件,11=智能家居,12=服饰鞋包,13=美妆个护,14=食品饮料）", "role": "dim", "enabled": True},
            {"name": "channel", "type": "varchar", "comment": "", "custom_comment": "销售渠道（直播/搜索/私域/活动页）", "role": "dim", "enabled": True},
            {"name": "pay_amount", "type": "decimal", "comment": "", "custom_comment": "实付金额/支付金额（元）", "role": "metric", "enabled": True},
            {"name": "refund_amount", "type": "decimal", "comment": "", "custom_comment": "退款金额（元）", "role": "metric", "enabled": True},
            {"name": "status", "type": "varchar", "comment": "", "custom_comment": "订单状态（如 PAID/REFUNDED/PARTIAL_REFUND/CANCELLED）", "role": "dim", "enabled": True},
        ],
    },
    {
        "datasource_type": "doris",
        "database_name": "dw_ecommerce",
        "table_name": "dwd_refund_record_rt",
        "display_name": "退款记录实时表",
        "table_comment": "退款记录实时表（MySQL oms_refund_record -> Flink CDC -> Kafka -> Doris）",
        "custom_comment": "电商售后退款明细流水表，记录每笔退款的退款时间、退款金额、退款原因（reason）和退款状态（status），适用于退款原因分布与售后归因分析。",
        "domain": "售后服务",
        "row_scope_col": None,
        "time_col": "refund_time",
        "allowed_roles": ["admin"],
        "enabled": 1,
        "columns": [
            {"name": "refund_id", "type": "bigint", "comment": "", "custom_comment": "退款单主键ID", "role": "id", "enabled": True},
            {"name": "order_item_id", "type": "bigint", "comment": "", "custom_comment": "关联订单明细ID", "role": "id", "enabled": True},
            {"name": "order_id", "type": "bigint", "comment": "", "custom_comment": "关联订单号", "role": "id", "enabled": True},
            {"name": "refund_time", "type": "datetime", "comment": "", "custom_comment": "退款发生时间", "role": "time", "enabled": True},
            {"name": "refund_amount", "type": "decimal", "comment": "", "custom_comment": "退款金额（元）", "role": "metric", "enabled": True},
            {"name": "reason", "type": "varchar", "comment": "", "custom_comment": "退款原因/退货原因/售后原因", "role": "dim", "enabled": True},
            {"name": "status", "type": "varchar", "comment": "", "custom_comment": "退款审批状态", "role": "dim", "enabled": True},
        ],
    },
    {
        "datasource_type": "doris",
        "database_name": "dw_ecommerce",
        "table_name": "dwd_shipment_rt",
        "display_name": "物流发货实时表",
        "table_comment": "物流发货实时表（MySQL oms_shipment -> Flink CDC -> Kafka -> Doris）",
        "custom_comment": "电商物流发货与快递履约表，记录订单号、快递公司/承运商（carrier）、运单号（tracking_no）、物流状态（status）和更新时间，适用于各快递公司发货量与履约状态分析。",
        "domain": "物流履约",
        "row_scope_col": None,
        "time_col": "updated_at",
        "allowed_roles": ["admin"],
        "enabled": 1,
        "columns": [
            {"name": "id", "type": "bigint", "comment": "", "custom_comment": "发货记录主键ID", "role": "id", "enabled": True},
            {"name": "order_no", "type": "varchar", "comment": "", "custom_comment": "发货订单号", "role": "id", "enabled": True},
            {"name": "carrier", "type": "varchar", "comment": "", "custom_comment": "快递公司/承运商/物流商（如顺丰、中通、圆通、京东物流）", "role": "dim", "enabled": True},
            {"name": "tracking_no", "type": "varchar", "comment": "", "custom_comment": "快递运单号", "role": "id", "enabled": True},
            {"name": "status", "type": "varchar", "comment": "", "custom_comment": "物流发货状态（如 SHIPPED/IN_TRANSIT/DELIVERED）", "role": "dim", "enabled": True},
            {"name": "updated_at", "type": "datetime", "comment": "", "custom_comment": "物流状态更新时间", "role": "time", "enabled": True},
        ],
    },
]

# 默认关系白名单（仅登记类型一致、语义明确的关联键；dwd_shipment_rt.order_no 为 varchar，需类型转换，暂不登记）
DEFAULT_TABLE_RELATIONS = [
    {
        "left_table": "dwd_refund_record_rt", "left_col": "order_item_id",
        "right_table": "dwd_order_item_rt", "right_col": "order_item_id",
        "join_type": "LEFT", "enabled": 1,
        "description": "一笔订单明细可对应多条退款记录（退款 -> 订单明细）",
    },
]


def _invalidate_cache():
    hybrid_index.invalidate("table")
    hybrid_index.invalidate("metric")


def _serialize_table(row) -> dict | None:
    if not row:
        return None
    d = row_to_dict(row)
    cols = loads(d.get("columns_json"), [])
    if not isinstance(cols, list):
        cols = []
    roles = loads(d.get("allowed_roles_json"), ["admin"])
    if not isinstance(roles, list):
        roles = ["admin"]
    eff_comment = (d.get("custom_comment") or d.get("table_comment") or "").strip()
    commented_cols = [
        c for c in cols
        if c.get("enabled", True) and ((c.get("custom_comment") or c.get("comment") or "").strip())
    ]
    d["columns"] = cols
    d["allowed_roles"] = roles
    d["effective_comment"] = eff_comment
    d["has_comment"] = bool(eff_comment)
    d["enabled_column_count"] = sum(1 for c in cols if c.get("enabled", True))
    d["commented_column_count"] = len(commented_cols)
    return d


def ensure_default_table_whitelist():
    """幂等初始化默认白名单探索表元数据与关系白名单。"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for t in DEFAULT_WHITELIST_TABLES:
        exists = query(
            "SELECT id FROM ask_table_whitelist WHERE datasource_type=%s AND database_name=%s AND table_name=%s",
            (t["datasource_type"], t["database_name"], t["table_name"]),
            one=True,
        )
        if not exists:
            insert("ask_table_whitelist", {
                "datasource_type": t["datasource_type"],
                "database_name": t["database_name"],
                "table_name": t["table_name"],
                "display_name": t["display_name"],
                "table_comment": t["table_comment"],
                "custom_comment": t["custom_comment"],
                "domain": t["domain"],
                "columns_json": dumps(t["columns"]),
                "row_scope_col": t["row_scope_col"],
                "time_col": t["time_col"],
                "allowed_roles_json": dumps(t["allowed_roles"]),
                "enabled": int(t["enabled"]),
                "last_sync_time": now,
            })
    for r in DEFAULT_TABLE_RELATIONS:
        exists = query(
            "SELECT id FROM ask_table_relation WHERE left_table=%s AND left_col=%s AND right_table=%s AND right_col=%s",
            (r["left_table"], r["left_col"], r["right_table"], r["right_col"]),
            one=True,
        )
        if not exists:
            insert("ask_table_relation", dict(r))
    _invalidate_cache()


def list_tables(enabled_only: bool = False, keyword: str | None = None) -> list[dict]:
    sql = "SELECT * FROM ask_table_whitelist WHERE 1=1"
    params = []
    if enabled_only:
        sql += " AND enabled=1"
    if keyword:
        sql += " AND (table_name LIKE %s OR display_name LIKE %s OR table_comment LIKE %s OR custom_comment LIKE %s)"
        like = f"%{keyword}%"
        params.extend([like, like, like, like])
    sql += " ORDER BY enabled DESC, id ASC"
    return [_serialize_table(r) for r in query(sql, tuple(params))]


def get_table(table_name: str, datasource_type: str = "doris") -> dict | None:
    r = query(
        "SELECT * FROM ask_table_whitelist WHERE table_name=%s AND datasource_type=%s",
        (table_name, datasource_type),
        one=True,
    )
    if not r:
        r = query("SELECT * FROM ask_table_whitelist WHERE table_name=%s", (table_name,), one=True)
    return _serialize_table(r)


def save_table(payload: dict, tid: int | None = None) -> dict:
    table_name = (payload.get("table_name") or "").strip()
    if not table_name or not _IDENT_RE.match(table_name):
        raise ValueError("表名必须为合法标识符（字母/数字/下划线）")
    ds_type = (payload.get("datasource_type") or "doris").strip().lower()
    db_name = (payload.get("database_name") or doris_service.DORIS_DATABASE).strip()
    row_scope_col = (payload.get("row_scope_col") or "").strip() or None
    if row_scope_col and not _IDENT_RE.match(row_scope_col):
        raise ValueError("行权限列名不合法")
    time_col = (payload.get("time_col") or "").strip() or None
    if time_col and not _IDENT_RE.match(time_col):
        raise ValueError("时间列名不合法")

    cols = payload.get("columns")
    if not isinstance(cols, list):
        cols = []
    clean_cols = []
    for c in cols:
        if not isinstance(c, dict) or not (c.get("name") or "").strip():
            continue
        clean_cols.append({
            "name": str(c["name"]).strip(),
            "type": str(c.get("type") or "varchar").strip(),
            "comment": str(c.get("comment") or "").strip(),
            "custom_comment": str(c.get("custom_comment") or "").strip(),
            "role": str(c.get("role") or "dim").strip(),
            "enabled": bool(c.get("enabled", True)),
        })

    roles = payload.get("allowed_roles")
    if isinstance(roles, str):
        roles = [x.strip() for x in roles.split(",") if x.strip()]
    if not isinstance(roles, list) or not roles:
        roles = ["admin"]

    data = {
        "datasource_type": ds_type,
        "database_name": db_name,
        "table_name": table_name,
        "display_name": (payload.get("display_name") or table_name).strip(),
        "table_comment": (payload.get("table_comment") or "").strip(),
        "custom_comment": (payload.get("custom_comment") or "").strip(),
        "domain": (payload.get("domain") or "电商交易").strip(),
        "columns_json": dumps(clean_cols),
        "row_scope_col": row_scope_col,
        "time_col": time_col,
        "allowed_roles_json": dumps(roles),
        "enabled": int(bool(payload.get("enabled", True))),
    }
    if tid:
        update("ask_table_whitelist", data, "id=%s", (tid,))
        _invalidate_cache()
        return _serialize_table(query("SELECT * FROM ask_table_whitelist WHERE id=%s", (tid,), one=True))

    exists = query(
        "SELECT id FROM ask_table_whitelist WHERE datasource_type=%s AND database_name=%s AND table_name=%s",
        (ds_type, db_name, table_name),
        one=True,
    )
    if exists:
        update("ask_table_whitelist", data, "id=%s", (exists["id"],))
        _invalidate_cache()
        return _serialize_table(query("SELECT * FROM ask_table_whitelist WHERE id=%s", (exists["id"],), one=True))

    data["last_sync_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    new_id = insert("ask_table_whitelist", data)
    _invalidate_cache()
    return _serialize_table(query("SELECT * FROM ask_table_whitelist WHERE id=%s", (new_id,), one=True))


def delete_table(tid: int):
    execute("DELETE FROM ask_table_whitelist WHERE id=%s", (tid,))
    _invalidate_cache()


# ---------------------------------------------------------------------------
# 表关系白名单（JOIN 图）
# ---------------------------------------------------------------------------
def list_relations(enabled_only: bool = False) -> list[dict]:
    sql = "SELECT * FROM ask_table_relation"
    if enabled_only:
        sql += " WHERE enabled=1"
    sql += " ORDER BY id ASC"
    out = []
    for r in query(sql):
        d = row_to_dict(r)
        d["enabled"] = int(d.get("enabled") or 0)
        out.append(d)
    return out


def save_relation(payload: dict, rid: int | None = None) -> dict:
    vals = {}
    for k in ("left_table", "left_col", "right_table", "right_col"):
        v = (payload.get(k) or "").strip()
        if not _IDENT_RE.match(v):
            raise ValueError(f"关系字段 {k} 不合法：{v!r}")
        vals[k] = v
    jt = (payload.get("join_type") or "LEFT").strip().upper()
    if jt not in ("LEFT", "INNER"):
        raise ValueError("JOIN 类型仅允许 LEFT 或 INNER")
    if vals["left_table"] == vals["right_table"]:
        raise ValueError("自连接关系暂不支持")
    data = {
        **vals,
        "join_type": jt,
        "description": (payload.get("description") or "").strip(),
        "enabled": int(bool(payload.get("enabled", True))),
    }
    if rid:
        update("ask_table_relation", data, "id=%s", (rid,))
    else:
        rid = insert("ask_table_relation", data)
    _invalidate_cache()
    return row_to_dict(query("SELECT * FROM ask_table_relation WHERE id=%s", (rid,), one=True))


def delete_relation(rid: int):
    execute("DELETE FROM ask_table_relation WHERE id=%s", (rid,))
    _invalidate_cache()


# ---------------------------------------------------------------------------
# 统一门禁 + 混合召回 + 1 跳关系扩展
# ---------------------------------------------------------------------------
def _table_semantic_doc(t: dict) -> tuple[str, str]:
    parts = [t.get("table_name") or "", t.get("display_name") or "", t.get("domain") or "", t.get("effective_comment") or ""]
    field_parts = []
    for c in t.get("columns") or []:
        if not c.get("enabled", True):
            continue
        note = (c.get("custom_comment") or c.get("comment") or "").strip()
        parts.append(f"{c['name']} {note}")
        field_parts.append(f"{c['name']} {note}")
    return " ".join(p for p in parts if p), " ".join(field_parts)


def _table_loader():
    docs = []
    for t in list_tables(enabled_only=False):
        text, field_text = _table_semantic_doc(t)
        docs.append({"id": t["table_name"], "text": text, "field_text": field_text, "payload": t})
    return docs


def eligibility(tbl: dict, user: dict | None, policy: dict | None) -> str | None:
    """返回 None 表示放行，否则返回拦截原因。"""
    role = ((user or {}).get("role") or "user").lower()
    if not int(tbl.get("enabled") or 0):
        return "未启用白名单"
    if not tbl.get("has_comment"):
        return "缺少表注释（注释门禁拦截）"
    allowed_roles = [r.lower() for r in (tbl.get("allowed_roles") or [])]
    if role != "admin" and role not in allowed_roles:
        return f"当前角色({role})无权探索该表"
    if policy and not policy.get("all_stores") and not tbl.get("row_scope_col"):
        return "该表无门店隔离列(row_scope_col)，受限账号禁止跨门店探索"
    return None


def _prune_columns(table: dict, q_tokens: set[str], max_cols: int = 20) -> list[dict]:
    enabled_cols = [c for c in (table.get("columns") or []) if c.get("enabled", True)]
    if len(enabled_cols) <= max_cols:
        return enabled_cols
    must_keep = {table.get("row_scope_col"), table.get("time_col")}
    scored = []
    for c in enabled_cols:
        c_toks = set(hybrid_index.tokenize(f"{c['name']} {c.get('custom_comment') or ''} {c.get('comment') or ''}"))
        bonus = 100 if c["name"] in must_keep else (5 if (c.get("custom_comment") or c.get("comment")) else 0)
        scored.append((bonus + len(q_tokens & c_toks), c))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [c for _, c in scored[:max_cols]]


def expand_neighbors(seed_names: list[str], eligible: dict[str, dict], max_extra: int = 3) -> tuple[list[dict], list[dict]]:
    """从已选表出发做 1 跳关系扩展，只扩展到通过门禁的表。返回 (邻居表列表, 关系边列表)。"""
    seeds = set(seed_names)
    extra: list[dict] = []
    edges: list[dict] = []
    for rel in list_relations(enabled_only=True):
        lt, rt = rel["left_table"], rel["right_table"]
        if lt in seeds and rt not in seeds and rt in eligible:
            other = rt
        elif rt in seeds and lt not in seeds and lt in eligible:
            other = lt
        else:
            if lt in seeds and rt in seeds:
                edges.append(rel)
            continue
        edges.append(rel)
        if other not in [e["table_name"] for e in extra] and len(extra) < max_extra:
            extra.append({**eligible[other], "expanded_via": f"{lt}.{rel['left_col']} = {rt}.{rel['right_col']}"})
            seeds.add(other)
    return extra, edges


def retrieve_tables(
    question: str,
    user: dict | None = None,
    policy: dict | None = None,
    matched_terms: list[dict] | None = None,
    top_k: int = 3,
    expand: bool = True,
) -> dict:
    """混合召回 Top-K -> 门禁后置过滤 -> 1 跳关系邻居扩展（只扩展到通过门禁的表）。"""
    expanded_words = []
    for t in (matched_terms or []):
        if t.get("term"):
            expanded_words.append(t["term"])
        for syn in (t.get("synonyms") or "").split(","):
            if syn.strip():
                expanded_words.append(syn.strip())

    res = hybrid_index.collection("table").search(
        _table_loader, question, extra_words=expanded_words,
        top_k=max(top_k * 6, 20), min_score=0.0,
    )
    eligible_all: dict[str, dict] = {}
    filtered_out = []
    candidates = []
    for item in res["items"]:
        tbl = item["payload"]
        reason = eligibility(tbl, user, policy)
        if reason:
            if len(filtered_out) < 10:
                filtered_out.append({"table_name": tbl["table_name"], "reason": reason, "hybrid_score": item["hybrid_score"]})
            continue
        if item["hybrid_score"] < 0.14 and not item["matched_keywords"]:
            continue
        q_tokens = set(hybrid_index.tokenize(f"{question} {' '.join(expanded_words)}"))
        view = {
            **tbl,
            "columns": _prune_columns(tbl, q_tokens, max_cols=20),
            "vector_score": item["vector_score"],
            "keyword_score": item["keyword_score"],
            "hybrid_score": item["hybrid_score"],
            "matched_keywords": item["matched_keywords"],
        }
        eligible_all[tbl["table_name"]] = view
        if len(candidates) < max(1, int(top_k or 3)):
            candidates.append(view)

    # 关系邻居扩展：邻居需通过同样门禁（用全量表做门禁池）
    neighbors, edges = [], []
    if expand and candidates:
        pool: dict[str, dict] = {}
        for t in list_tables(enabled_only=False):
            if eligibility(t, user, policy) is None:
                pool[t["table_name"]] = {**t, "columns": _prune_columns(t, set(), 20), "hybrid_score": 0.0, "keyword_score": 0.0, "vector_score": 0.0, "matched_keywords": []}
        neighbors, edges = expand_neighbors([c["table_name"] for c in candidates], pool, max_extra=3)

    return {
        "candidates": candidates,
        "neighbors": neighbors,
        "relations": edges,
        "total_indexed": res["total"],
        "eligible_count": len(eligible_all),
        "top_k": top_k,
        "retrieval_mode": "hybrid_rag_keyword",
        "expanded_keywords": res["expanded_keywords"],
        "filtered_out": filtered_out,
    }


def table_pool_for_user(user: dict | None, policy: dict | None) -> dict[str, dict]:
    pool: dict[str, dict] = {}
    for t in list_tables(enabled_only=False):
        if eligibility(t, user, policy) is None:
            pool[t["table_name"]] = {**t, "columns": _prune_columns(t, set(), 40), "hybrid_score": 0.0,
                                     "keyword_score": 0.0, "vector_score": 0.0, "matched_keywords": []}
    return pool


# ---------------------------------------------------------------------------
# 从 Doris 同步物理表（保留人工注释与权限）
# ---------------------------------------------------------------------------
def _infer_col_role(col_name: str, data_type: str) -> str:
    cn = (col_name or "").lower()
    dt = (data_type or "").lower()
    if any(t in dt for t in ("date", "time")):
        return "time"
    if cn in ("store_id", "category_id", "channel", "status", "reason", "carrier", "region"):
        return "dim"
    if cn.endswith("_id") or cn == "id" or cn.endswith("_no"):
        return "id"
    if any(t in dt for t in ("decimal", "double", "float")) or any(k in cn for k in ("amount", "price", "qty", "cnt", "count", "fee", "cost")):
        return "metric"
    return "dim"


def sync_doris_tables() -> dict:
    db_name = doris_service.DORIS_DATABASE
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = doris_service._conn(timeout=8)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT TABLE_NAME, TABLE_TYPE, TABLE_COMMENT FROM information_schema.tables WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME ASC",
                (db_name,),
            )
            tbl_rows = cur.fetchall() or []
            cur.execute(
                "SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE, COLUMN_COMMENT FROM information_schema.columns WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME ASC, ORDINAL_POSITION ASC",
                (db_name,),
            )
            col_rows = cur.fetchall() or []
    finally:
        conn.close()

    cols_by_tbl: dict[str, list[dict]] = {}
    for c in col_rows:
        cols_by_tbl.setdefault(c.get("TABLE_NAME"), []).append({
            "name": c.get("COLUMN_NAME"),
            "type": c.get("DATA_TYPE") or "varchar",
            "comment": (c.get("COLUMN_COMMENT") or "").strip(),
        })

    synced = 0
    skipped_views = 0
    for r in tbl_rows:
        tname = r.get("TABLE_NAME") or ""
        ttype = (r.get("TABLE_TYPE") or "").upper()
        if tname.startswith("ads_metric_") or ttype == "VIEW":
            skipped_views += 1
            continue
        native_comment = (r.get("TABLE_COMMENT") or "").strip()
        existing = query(
            "SELECT * FROM ask_table_whitelist WHERE datasource_type='doris' AND database_name=%s AND table_name=%s",
            (db_name, tname),
            one=True,
        )
        old_cols_map = {}
        if existing:
            for oc in loads(existing.get("columns_json"), []):
                if isinstance(oc, dict) and oc.get("name"):
                    old_cols_map[oc["name"]] = oc

        merged_cols = []
        detected_scope = None
        detected_time = None
        for nc in cols_by_tbl.get(tname, []):
            cname = nc["name"]
            old_c = old_cols_map.get(cname, {})
            if cname == "store_id":
                detected_scope = "store_id"
            if not detected_time and any(t in (nc["type"] or "").lower() for t in ("date", "time")):
                detected_time = cname
            merged_cols.append({
                "name": cname,
                "type": nc["type"],
                "comment": nc["comment"],
                "custom_comment": old_c.get("custom_comment") or "",
                "role": old_c.get("role") or _infer_col_role(cname, nc["type"]),
                "enabled": old_c.get("enabled", True),
            })

        if existing:
            update("ask_table_whitelist", {
                "table_comment": native_comment,
                "columns_json": dumps(merged_cols),
                "row_scope_col": existing.get("row_scope_col") or detected_scope,
                "time_col": existing.get("time_col") or detected_time,
                "last_sync_time": now,
            }, "id=%s", (existing["id"],))
        else:
            insert("ask_table_whitelist", {
                "datasource_type": "doris",
                "database_name": db_name,
                "table_name": tname,
                "display_name": tname,
                "table_comment": native_comment,
                "custom_comment": "",
                "domain": "待分类",
                "columns_json": dumps(merged_cols),
                "row_scope_col": detected_scope,
                "time_col": detected_time,
                "allowed_roles_json": dumps(["admin"]),
                "enabled": 1 if native_comment else 0,
                "last_sync_time": now,
            })
        synced += 1

    _invalidate_cache()
    return {"synced": synced, "skipped_views": skipped_views, "tables": list_tables()}
