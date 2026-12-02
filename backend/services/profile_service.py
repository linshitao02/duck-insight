# -*- coding: utf-8 -*-
"""数据探查（Data Profiling）核心服务。

对标 OpenMetadata / DataHub / Great Expectations / DataWorks 数据探查：
1. 表级画像：行数、列数、注释、存储估算、主键、时间列识别、推荐数仓分层（DIM 维表 / DWD 事实表）；
2. 字段级画像：空值率、唯一值数/基数率、数值极值/均值/负值数、时间跨度、低基数 Top-5 枚举分布；
3. 多表关联自动发现：显式外键（information_schema）+ 隐式 *_id 关联推断 + 外键匹配率/孤儿记录检测；
4. 质量评分与建模建议：0~100 综合健康分、六大质量维度（完整性/唯一性/有效性/一致性/时效性/准确性）分级诊断、
   DIM/DWD/DWS/指标建模建议与 Markdown 报告导出。
"""
from __future__ import annotations

import datetime
import decimal
import json
import re
import time

import pymysql

from services import domain_service, doris_service, source_service
from services.llm_service import LLMService
from utils.db import execute, insert, query, update
from utils.jsonx import dumps, row_to_dict

_NUM_TYPES = ("int", "bigint", "smallint", "tinyint", "mediumint", "decimal", "numeric", "float", "double", "real")
_TIME_TYPES = ("date", "datetime", "timestamp", "time")
_STR_TYPES = ("char", "varchar", "text", "string", "enum")
_MEASURE_NAME_RE = re.compile(r"(amount|amt|price|cost|fee|tax|qty|quantity|cnt|count|num|total|revenue|income|profit)", re.I)
_DIM_TABLE_RE = re.compile(r"^(dim_|dict_|base_|erp_|crm_|mdm_)", re.I)
_FACT_TABLE_RE = re.compile(r"^(oms_|fin_|ord_|pay_|trd_|log_|evt_|fact_|dwd_)", re.I)

# 业界六大质量维度（对标 DAMA / Great Expectations / OpenMetadata）
_DQ_DIMENSIONS = ("完整性", "唯一性", "有效性", "一致性", "时效性", "准确性")

_MOBILE_NAME_RE = re.compile(r"(mobile|phone|tel|cellphone|contact_phone|手机|电话)", re.I)
_EMAIL_NAME_RE = re.compile(r"(email|mail|e_mail|邮箱)", re.I)
_IDCARD_NAME_RE = re.compile(r"(id_card|idcard|identity|身份证|证件号)", re.I)
# 枚举识别：排除 *_name/*_id 等描述字段，避免 category_name 误判成码表
_ENUM_LIKE_RE = re.compile(
    r"(^|_)(status|state|type|flag|gender|sex|level|grade|channel|source|scene|kind)(_|$)",
    re.I,
)
# 跨表语义一致、可共享一张码表的全局字典字段
_GLOBAL_DICT_FIELDS = frozenset({
    "gender", "sex", "vip_level", "currency", "country", "province", "city_tier",
})
_BIZ_KEY_RE = re.compile(r"(code|no|number|sn|sku|barcode|order_no|bill_no|invoice|账号|编码|单号)", re.I)
_AMOUNT_NAME_RE = re.compile(r"(amount|amt|price|cost|fee|tax|total|revenue|income|profit|pay_|应收|应付|金额|单价|售价|成本)", re.I)
_UNIT_PRICE_RE = re.compile(r"(unit_price|price|单价|售价|成本价|cost_price)", re.I)
_TX_ID_RE = re.compile(r"^(order_id|bill_id|item_id|detail_id|line_id|txn_id|payment_id|refund_id|id)$", re.I)
_ENTITY_DIM_RE = re.compile(
    r"(store_id|shop_id|customer_id|user_id|member_id|product_id|sku_id|item_id|category_id|region_id|channel|status|type|vip_level)",
    re.I,
)


def _pick_biz_incr_time_field(time_cols: list | None, columns: list | None = None) -> str | None:
    """从候选时间列中选出日增量业务时间字段（规则兜底；LLM 可覆盖）。"""
    from services.dw_blueprint import pick_biz_incr_time_field
    return pick_biz_incr_time_field(time_cols, columns)


def _ods_table_name(source_table: str) -> str:
    return f"ods.ods_{source_table}"


def _dim_table_name(source_table: str) -> str:
    """避免 dim_region → dim.dim_dim_region 的双重前缀。"""
    base = source_table
    if base.lower().startswith("dim_"):
        base = base[4:]
    return f"dim.dim_{base}"


def _dwd_table_name(source_table: str) -> str:
    return f"dwd.dwd_{source_table}_detail"


def _dws_table_name(source_table: str) -> str:
    return f"dws.dws_{source_table}_1d"


def _table_short(source_table: str) -> str:
    base = (source_table or "").strip()
    for p in ("ods_", "dim_", "dwd_", "dws_", "erp_", "crm_", "oms_", "fin_"):
        if base.lower().startswith(p):
            # 保留业务前缀以区分 erp_product vs erp_store；只剥分层前缀
            if p in ("ods_", "dim_", "dwd_", "dws_"):
                base = base[len(p):]
            break
    return base or "unknown"


def _dict_table_name(source_table: str, field_name: str) -> tuple[str, str]:
    """生成码表名，返回 (dict_table, share_scope)。

    - 全局字典字段（gender 等）：跨表共用 `dim.dict_{field}`
    - 其余（尤其 status/type）：按源表隔离 `dim.dict_{table}_{field}`，避免多表同名冲突
    """
    field = (field_name or "").strip().lower()
    if field in _GLOBAL_DICT_FIELDS:
        return f"dim.dict_{field}", "global"
    short = _table_short(source_table).lower()
    return f"dim.dict_{short}_{field}", "table"


_CRITICAL_NULL_RE = re.compile(r"(mobile|phone|email|id_card|pay_time|order_time|create_time|cost_price|manager_name|address)", re.I)

# MySQL REGEXP（探查用启发式，非权威校验）
_RE_MOBILE = r"^1[3-9][0-9]{9}$"
_RE_EMAIL = r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}$"
_RE_IDCARD = r"^[0-9]{17}[0-9Xx]$"


def _issue(severity: str, category: str, dimension: str, target: str, message: str, rule_id: str = "") -> dict:
    return {
        "severity": severity,
        "category": category,
        "dimension": dimension,
        "target": target,
        "message": message,
        "rule_id": rule_id or category,
    }


# 规则目录（对标 GX / DAMA 可自动执行的检查；准确性仅做启发式越界，无法证明“事实正确”）
_QUALITY_RULE_CATALOG = [
    {"rule_id": "DQ-COMP-EMPTY", "dimension": "完整性", "category": "空表", "desc": "表行数为 0"},
    {"rule_id": "DQ-COMP-PK-NULL", "dimension": "完整性", "category": "主键空值", "desc": "主键出现 NULL"},
    {"rule_id": "DQ-COMP-FK-NULL", "dimension": "完整性", "category": "关联键空值", "desc": "*_id 关联键空值率偏高"},
    {"rule_id": "DQ-COMP-TREE-ROOT", "dimension": "完整性", "category": "树形根节点空值", "desc": "parent_id 空值通常表示树形根节点"},
    {"rule_id": "DQ-COMP-NULL-HIGH", "dimension": "完整性", "category": "高空值率", "desc": "空值率 ≥ 50%"},
    {"rule_id": "DQ-COMP-NULL", "dimension": "完整性", "category": "存在空值", "desc": "空值率 ≥ 10%"},
    {"rule_id": "DQ-COMP-CRITICAL-NULL", "dimension": "完整性", "category": "关键字段空值", "desc": "手机/邮箱/时间等关键字段存在空值"},
    {"rule_id": "DQ-COMP-BLANK", "dimension": "完整性", "category": "空字符串", "desc": "TRIM 后为空串，与 NULL 语义不一致"},
    {"rule_id": "DQ-UNIQ-NO-PK", "dimension": "唯一性", "category": "缺少主键", "desc": "未定义显式主键"},
    {"rule_id": "DQ-UNIQ-PK-DUP", "dimension": "唯一性", "category": "主键不唯一", "desc": "主键 distinct < 非空行数"},
    {"rule_id": "DQ-UNIQ-BIZKEY", "dimension": "唯一性", "category": "业务键重复", "desc": "编码/单号类字段基数率偏低"},
    {"rule_id": "DQ-UNIQ-HIGH-DUP", "dimension": "唯一性", "category": "高重复率", "desc": "非枚举字段重复率过高"},
    {"rule_id": "DQ-VAL-NEG", "dimension": "有效性", "category": "异常负值", "desc": "金额/数量出现非预期负值"},
    {"rule_id": "DQ-VAL-ZERO", "dimension": "有效性", "category": "异常零值", "desc": "金额类字段零值率过高"},
    {"rule_id": "DQ-VAL-FORMAT", "dimension": "有效性", "category": "格式非法", "desc": "手机号/邮箱/身份证号不合规"},
    {"rule_id": "DQ-VAL-LEN", "dimension": "有效性", "category": "长度异常", "desc": "短字段最大长度异常偏大"},
    {"rule_id": "DQ-VAL-CONST", "dimension": "有效性", "category": "常量列", "desc": "全表仅 1 个不同值"},
    {"rule_id": "DQ-VAL-ENUM-SPRAWL", "dimension": "有效性", "category": "枚举过散", "desc": "状态/类型字段取值过多"},
    {"rule_id": "DQ-CONS-ORPHAN", "dimension": "一致性", "category": "外键孤儿记录", "desc": "引用完整性失败（LEFT JOIN 孤儿）"},
    {"rule_id": "DQ-TIME-FUTURE", "dimension": "时效性", "category": "未来时间", "desc": "时间晚于当前时钟"},
    {"rule_id": "DQ-TIME-STALE", "dimension": "时效性", "category": "数据陈旧", "desc": "事实表最新时间滞后"},
    {"rule_id": "DQ-ACC-OUTLIER", "dimension": "准确性", "category": "数值越界", "desc": "最大值远超均值的启发式异常点"},
]


def _safe_val(v):
    if v is None:
        return None
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.isoformat(sep=" ") if isinstance(v, datetime.datetime) else v.isoformat()
    if isinstance(v, (bytes, bytearray)):
        return v.decode("utf-8", "ignore")
    return v


def _classify_col_type(data_type: str) -> str:
    t = (data_type or "").lower().split("(")[0].strip()
    if any(k in t for k in _TIME_TYPES):
        return "time"
    if any(k == t or t.startswith(k) for k in _NUM_TYPES):
        return "numeric"
    if any(k in t for k in _STR_TYPES):
        return "string"
    return "other"


def _connect_source(source_id: int | None, engine: str | None = None, database_name: str | None = None):
    """建立探查连接，返回 (eng, src_dict, db_name, conn)。"""
    if source_id:
        src = source_service.get_source(int(source_id), with_secret=True)
        if not src:
            raise ValueError(f"数据源 #{source_id} 不存在")
        eng = (engine or src.get("engine") or "mysql").lower()
        if eng == "mariadb":
            eng = "mysql"
        db = (database_name or src.get("database_name") or "").strip()
        if eng == "mysql":
            conn = pymysql.connect(
                host=src["host"], port=int(src.get("port") or 3306),
                user=src.get("username") or "root", password=src.get("password") or "",
                database=db or None, charset="utf8mb4", connect_timeout=10,
                cursorclass=pymysql.cursors.DictCursor,
            )
            return eng, src, db, conn
        if eng == "hive":
            from pyhive import hive as pyhive_mod
            conn = pyhive_mod.connect(
                host=src["host"], port=int(src.get("port") or 10000),
                username=src.get("username") or "hive", auth="NONE",
            )
            return eng, src, db or "default", conn
        raise ValueError(f"暂不支持对 {eng} 引擎进行数据探查")

    # 未指定 source_id 时默认连平台内置 Doris
    conn = doris_service._conn(timeout=10)
    db = (database_name or "dw_ecommerce").strip()
    return "doris", {"id": None, "name": "Doris 实时数仓", "engine": "doris"}, db, conn


def list_databases(source_id: int | None = None, engine: str | None = None) -> list[str]:
    eng, _src, _db, conn = _connect_source(source_id, engine)
    try:
        if eng in ("mysql", "doris"):
            with conn.cursor() as cur:
                cur.execute("SHOW DATABASES")
                rows = cur.fetchall() or []
                dbs = [next(iter(r.values())) if isinstance(r, dict) else r[0] for r in rows]
        else:
            cur = conn.cursor()
            cur.execute("SHOW DATABASES")
            dbs = [r[0] for r in (cur.fetchall() or [])]
        skip = {"information_schema", "mysql", "performance_schema", "sys", "__internal_schema"}
        return [d for d in dbs if d and d not in skip]
    finally:
        conn.close()


def list_tables(source_id: int | None, database_name: str, engine: str | None = None) -> list[dict]:
    if not database_name:
        return []
    eng, _src, _db, conn = _connect_source(source_id, engine, database_name)
    try:
        if eng == "mysql":
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT TABLE_NAME AS name, TABLE_COMMENT AS comment, TABLE_ROWS AS est_rows, "
                    "ROUND((DATA_LENGTH + INDEX_LENGTH) / 1024 / 1024, 2) AS size_mb "
                    "FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s AND TABLE_TYPE='BASE TABLE' "
                    "ORDER BY TABLE_NAME",
                    (database_name,),
                )
                return [
                    {
                        "name": r["name"],
                        "comment": r.get("comment") or "",
                        "est_rows": int(r.get("est_rows") or 0),
                        "size_mb": float(r.get("size_mb") or 0),
                    }
                    for r in (cur.fetchall() or [])
                ]
        if eng == "doris":
            with conn.cursor() as cur:
                cur.execute(f"SHOW TABLE STATUS FROM `{database_name}`")
                rows = cur.fetchall() or []
                return [
                    {
                        "name": r.get("Name") or r.get("TABLE_NAME") or "",
                        "comment": r.get("Comment") or "",
                        "est_rows": int(r.get("Rows") or 0),
                        "size_mb": round(float(r.get("Data_length") or 0) / 1024 / 1024, 2),
                    }
                    for r in rows
                ]
        cur = conn.cursor()
        cur.execute(f"USE `{database_name}`")
        cur.execute("SHOW TABLES")
        return [{"name": r[0], "comment": "", "est_rows": 0, "size_mb": 0} for r in (cur.fetchall() or [])]
    finally:
        conn.close()


def _profile_mysql_table(conn, db: str, tbl: str, meta: dict) -> dict:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COLUMN_NAME, COLUMN_TYPE, DATA_TYPE, IS_NULLABLE, COLUMN_KEY, COLUMN_COMMENT "
            "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s "
            "ORDER BY ORDINAL_POSITION",
            (db, tbl),
        )
        col_metas = cur.fetchall() or []

        cur.execute(f"SELECT COUNT(*) AS cnt FROM `{db}`.`{tbl}`")
        row_count = int((cur.fetchone() or {}).get("cnt") or 0)

        # 单次扫描聚合所有字段基础指标
        agg_exprs = []
        col_kinds = {}
        for idx, cm in enumerate(col_metas):
            cname = cm["COLUMN_NAME"]
            kind = _classify_col_type(cm["DATA_TYPE"])
            col_kinds[cname] = kind
            q = f"`{cname}`"
            agg_exprs.append(f"SUM(CASE WHEN {q} IS NULL THEN 1 ELSE 0 END) AS n_{idx}")
            agg_exprs.append(f"COUNT(DISTINCT {q}) AS d_{idx}")
            if kind == "numeric":
                agg_exprs.append(f"MIN({q}) AS min_{idx}")
                agg_exprs.append(f"MAX({q}) AS max_{idx}")
                agg_exprs.append(f"ROUND(AVG({q}), 2) AS avg_{idx}")
                agg_exprs.append(f"SUM(CASE WHEN {q} < 0 THEN 1 ELSE 0 END) AS neg_{idx}")
                agg_exprs.append(f"SUM(CASE WHEN {q} = 0 THEN 1 ELSE 0 END) AS zero_{idx}")
            elif kind == "time":
                agg_exprs.append(f"MIN({q}) AS min_{idx}")
                agg_exprs.append(f"MAX({q}) AS max_{idx}")
                agg_exprs.append(f"SUM(CASE WHEN {q} > NOW() THEN 1 ELSE 0 END) AS fut_{idx}")
            elif kind == "string":
                agg_exprs.append(f"MIN(CHAR_LENGTH({q})) AS minl_{idx}")
                agg_exprs.append(f"MAX(CHAR_LENGTH({q})) AS maxl_{idx}")
                agg_exprs.append(
                    f"SUM(CASE WHEN {q} IS NOT NULL AND TRIM({q}) = '' THEN 1 ELSE 0 END) AS blank_{idx}"
                )
                # 常见格式启发式校验（按字段名触发）
                if _MOBILE_NAME_RE.search(cname):
                    agg_exprs.append(
                        f"SUM(CASE WHEN {q} IS NOT NULL AND TRIM({q}) <> '' "
                        f"AND {q} NOT REGEXP '{_RE_MOBILE}' THEN 1 ELSE 0 END) AS badfmt_{idx}"
                    )
                elif _EMAIL_NAME_RE.search(cname):
                    agg_exprs.append(
                        f"SUM(CASE WHEN {q} IS NOT NULL AND TRIM({q}) <> '' "
                        f"AND {q} NOT REGEXP '{_RE_EMAIL}' THEN 1 ELSE 0 END) AS badfmt_{idx}"
                    )
                elif _IDCARD_NAME_RE.search(cname):
                    agg_exprs.append(
                        f"SUM(CASE WHEN {q} IS NOT NULL AND TRIM({q}) <> '' "
                        f"AND {q} NOT REGEXP '{_RE_IDCARD}' THEN 1 ELSE 0 END) AS badfmt_{idx}"
                    )

        agg_row = {}
        if agg_exprs and row_count > 0:
            cur.execute(f"SELECT {', '.join(agg_exprs)} FROM `{db}`.`{tbl}`")
            agg_row = cur.fetchone() or {}

        columns = []
        pk_cols = []
        time_cols = []
        measure_cols = []
        for idx, cm in enumerate(col_metas):
            cname = cm["COLUMN_NAME"]
            kind = col_kinds[cname]
            is_pk = cm.get("COLUMN_KEY") == "PRI"
            if is_pk:
                pk_cols.append(cname)
            if kind == "time":
                time_cols.append(cname)
            if kind == "numeric" and not is_pk and not cname.lower().endswith("_id") and _MEASURE_NAME_RE.search(cname):
                measure_cols.append(cname)

            null_cnt = int(agg_row.get(f"n_{idx}") or 0) if row_count > 0 else 0
            distinct_cnt = int(agg_row.get(f"d_{idx}") or 0) if row_count > 0 else 0
            null_rate = round(null_cnt / row_count * 100, 2) if row_count > 0 else 0.0
            distinct_ratio = round(distinct_cnt / row_count * 100, 2) if row_count > 0 else 0.0

            blank_cnt = int(agg_row.get(f"blank_{idx}") or 0) if kind == "string" and row_count > 0 else 0
            future_cnt = int(agg_row.get(f"fut_{idx}") or 0) if kind == "time" and row_count > 0 else 0
            badfmt_cnt = int(agg_row.get(f"badfmt_{idx}") or 0) if kind == "string" and row_count > 0 else 0
            non_null = max(row_count - null_cnt, 0)
            blank_rate = round(blank_cnt / row_count * 100, 2) if row_count > 0 else 0.0
            badfmt_rate = round(badfmt_cnt / non_null * 100, 2) if non_null > 0 else 0.0

            col_info = {
                "name": cname,
                "type": cm.get("COLUMN_TYPE") or cm.get("DATA_TYPE") or "",
                "kind": kind,
                "is_pk": is_pk,
                "nullable": cm.get("IS_NULLABLE") == "YES",
                "comment": cm.get("COLUMN_COMMENT") or "",
                "null_count": null_cnt,
                "null_rate": null_rate,
                "distinct_count": distinct_cnt,
                "distinct_ratio": distinct_ratio,
                "min": _safe_val(agg_row.get(f"min_{idx}")) if kind in ("numeric", "time") else None,
                "max": _safe_val(agg_row.get(f"max_{idx}")) if kind in ("numeric", "time") else None,
                "avg": _safe_val(agg_row.get(f"avg_{idx}")) if kind == "numeric" else None,
                "neg_count": int(agg_row.get(f"neg_{idx}") or 0) if kind == "numeric" else 0,
                "zero_count": int(agg_row.get(f"zero_{idx}") or 0) if kind == "numeric" else 0,
                "min_len": _safe_val(agg_row.get(f"minl_{idx}")) if kind == "string" else None,
                "max_len": _safe_val(agg_row.get(f"maxl_{idx}")) if kind == "string" else None,
                "blank_count": blank_cnt,
                "blank_rate": blank_rate,
                "future_count": future_cnt,
                "bad_format_count": badfmt_cnt,
                "bad_format_rate": badfmt_rate,
                "top_values": [],
            }

            # 低基数非主键字段抓取 Top-5 分布
            if row_count > 0 and not is_pk and 1 <= distinct_cnt <= 20 and kind in ("string", "numeric"):
                cur.execute(
                    f"SELECT `{cname}` AS v, COUNT(*) AS c FROM `{db}`.`{tbl}` "
                    f"WHERE `{cname}` IS NOT NULL GROUP BY `{cname}` ORDER BY c DESC LIMIT 5"
                )
                col_info["top_values"] = [
                    {
                        "value": str(_safe_val(r["v"])),
                        "count": int(r["c"] or 0),
                        "ratio": round(int(r["c"] or 0) / row_count * 100, 1),
                    }
                    for r in (cur.fetchall() or [])
                ]
            columns.append(col_info)

        # 抓取 5 行样例
        cur.execute(f"SELECT * FROM `{db}`.`{tbl}` LIMIT 5")
        samples = [{k: _safe_val(v) for k, v in r.items()} for r in (cur.fetchall() or [])]

    return {
        "table_name": tbl,
        "comment": meta.get("comment") or "",
        "row_count": row_count,
        "col_count": len(columns),
        "size_mb": float(meta.get("size_mb") or 0),
        "primary_keys": pk_cols,
        "time_columns": time_cols,
        "measure_columns": measure_cols,
        "columns": columns,
        "sample_rows": samples,
    }


def _profile_generic_table(conn, eng: str, db: str, tbl: str) -> dict:
    """Hive / Doris 通用单表探查。"""
    if eng == "doris":
        with conn.cursor() as cur:
            cur.execute(f"DESC `{db}`.`{tbl}`")
            raw_cols = cur.fetchall() or []
            col_metas = [
                {
                    "COLUMN_NAME": r.get("Field") or r.get("col_name"),
                    "COLUMN_TYPE": r.get("Type") or r.get("data_type") or "",
                    "DATA_TYPE": r.get("Type") or r.get("data_type") or "",
                    "IS_NULLABLE": "YES",
                    "COLUMN_KEY": "PRI" if str(r.get("Key") or "").lower() in ("true", "pri", "yes") else "",
                    "COLUMN_COMMENT": r.get("Extra") or "",
                }
                for r in raw_cols if (r.get("Field") or r.get("col_name"))
            ]
            cur.execute(f"SELECT COUNT(*) AS cnt FROM `{db}`.`{tbl}`")
            row_count = int((cur.fetchone() or {}).get("cnt") or 0)
            cur.execute(f"SELECT * FROM `{db}`.`{tbl}` LIMIT 5")
            samples = [{k: _safe_val(v) for k, v in r.items()} for r in (cur.fetchall() or [])]
    else:
        cur = conn.cursor()
        cur.execute(f"USE `{db}`")
        cur.execute(f"DESCRIBE `{tbl}`")
        col_metas = []
        for r in (cur.fetchall() or []):
            cname = (r[0] or "").strip()
            if not cname or cname.startswith("#"):
                break
            col_metas.append({
                "COLUMN_NAME": cname,
                "COLUMN_TYPE": (r[1] or "").strip(),
                "DATA_TYPE": (r[1] or "").strip(),
                "IS_NULLABLE": "YES",
                "COLUMN_KEY": "",
                "COLUMN_COMMENT": (r[2] or "").strip() if len(r) > 2 else "",
            })
        cur.execute(f"SELECT COUNT(*) FROM `{tbl}`")
        r0 = cur.fetchone()
        row_count = int(r0[0] or 0) if r0 else 0
        cur.execute(f"SELECT * FROM `{tbl}` LIMIT 5")
        cnames = [c[0].split(".")[-1] for c in (cur.description or [])]
        samples = [{k: _safe_val(v) for k, v in zip(cnames, row)} for row in (cur.fetchall() or [])]

    columns = []
    time_cols = []
    measure_cols = []
    for cm in col_metas:
        cname = cm["COLUMN_NAME"]
        kind = _classify_col_type(cm["DATA_TYPE"])
        if kind == "time":
            time_cols.append(cname)
        if kind == "numeric" and not cname.lower().endswith("_id") and _MEASURE_NAME_RE.search(cname):
            measure_cols.append(cname)
        columns.append({
            "name": cname,
            "type": cm["COLUMN_TYPE"],
            "kind": kind,
            "is_pk": cm["COLUMN_KEY"] == "PRI",
            "nullable": True,
            "comment": cm["COLUMN_COMMENT"],
            "null_count": 0,
            "null_rate": 0.0,
            "distinct_count": 0,
            "distinct_ratio": 0.0,
            "min": None, "max": None, "avg": None,
            "neg_count": 0, "zero_count": 0,
            "min_len": None, "max_len": None,
            "blank_count": 0, "blank_rate": 0.0,
            "future_count": 0,
            "bad_format_count": 0, "bad_format_rate": 0.0,
            "top_values": [],
        })
    return {
        "table_name": tbl,
        "comment": "",
        "row_count": row_count,
        "col_count": len(columns),
        "size_mb": 0.0,
        "primary_keys": [c["name"] for c in columns if c["is_pk"]],
        "time_columns": time_cols,
        "measure_columns": measure_cols,
        "columns": columns,
        "sample_rows": samples,
    }


def _discover_relations(conn, eng: str, db: str, table_profiles: list[dict]) -> list[dict]:
    """自动发现显式外键与隐式 *_id 关联，并检测外键匹配率与孤儿记录数。"""
    tbl_set = {t["table_name"] for t in table_profiles}
    pk_owner: dict[str, str] = {}
    for t in table_profiles:
        if len(t["primary_keys"]) == 1:
            pk_owner[t["primary_keys"][0]] = t["table_name"]

    relations: list[dict] = []
    seen: set[tuple[str, str, str, str]] = set()

    # 1. MySQL 显式外键
    if eng == "mysql":
        with conn.cursor() as cur:
            cur.execute(
                "SELECT TABLE_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME, CONSTRAINT_NAME "
                "FROM information_schema.KEY_COLUMN_USAGE "
                "WHERE TABLE_SCHEMA=%s AND REFERENCED_TABLE_NAME IS NOT NULL",
                (db,),
            )
            for r in (cur.fetchall() or []):
                st, sc, tt, tc = r["TABLE_NAME"], r["COLUMN_NAME"], r["REFERENCED_TABLE_NAME"], r["REFERENCED_COLUMN_NAME"]
                if st in tbl_set and tt in tbl_set:
                    key = (st, sc, tt, tc)
                    if key not in seen:
                        seen.add(key)
                        relations.append({
                            "source_table": st, "source_col": sc,
                            "target_table": tt, "target_col": tc,
                            "relation_type": "explicit_fk",
                            "constraint_name": r.get("CONSTRAINT_NAME") or "",
                        })

    # 2. 隐式 *_id 关联推断
    for t in table_profiles:
        st = t["table_name"]
        for c in t["columns"]:
            sc = c["name"]
            if c["is_pk"] or not sc.lower().endswith("_id"):
                continue
            if sc in pk_owner and pk_owner[sc] != st:
                tt = pk_owner[sc]
                tc = sc
                key = (st, sc, tt, tc)
                if key not in seen:
                    seen.add(key)
                    relations.append({
                        "source_table": st, "source_col": sc,
                        "target_table": tt, "target_col": tc,
                        "relation_type": "inferred_id",
                        "constraint_name": "",
                    })

    # 3. 关联完整性校验（仅 MySQL / Doris 执行 LEFT JOIN 检查匹配率与孤儿数）
    if eng in ("mysql", "doris"):
        with conn.cursor() as cur:
            for rel in relations:
                st, sc, tt, tc = rel["source_table"], rel["source_col"], rel["target_table"], rel["target_col"]
                try:
                    cur.execute(
                        f"SELECT COUNT(*) AS total_nn, "
                        f"SUM(CASE WHEN b.`{tc}` IS NULL THEN 1 ELSE 0 END) AS orphan_cnt "
                        f"FROM `{db}`.`{st}` a "
                        f"LEFT JOIN `{db}`.`{tt}` b ON a.`{sc}` = b.`{tc}` "
                        f"WHERE a.`{sc}` IS NOT NULL"
                    )
                    r = cur.fetchone() or {}
                    total_nn = int(r.get("total_nn") or 0)
                    orphan_cnt = int(r.get("orphan_cnt") or 0)
                    match_rate = round((total_nn - orphan_cnt) / total_nn * 100, 2) if total_nn > 0 else 100.0
                    rel["checked_rows"] = total_nn
                    rel["orphan_count"] = orphan_cnt
                    rel["match_rate"] = match_rate
                except Exception:
                    rel["checked_rows"] = 0
                    rel["orphan_count"] = 0
                    rel["match_rate"] = None
    return relations


def _classify_layers_and_diagnose(table_profiles: list[dict], relations: list[dict]) -> tuple[list[dict], dict, int]:
    """推断 DIM/DWD 分层建议、生成质量问题清单并计算 0~100 健康分。"""
    referenced_cnt: dict[str, int] = {}
    outgoing_refs: dict[str, list[dict]] = {}
    for rel in relations:
        referenced_cnt[rel["target_table"]] = referenced_cnt.get(rel["target_table"], 0) + 1
        outgoing_refs.setdefault(rel["source_table"], []).append(rel)

    issues: list[dict] = []
    penalty = 0
    dim_candidates = []
    fact_candidates = []

    for t in table_profiles:
        tname = t["table_name"]
        rcnt = t["row_count"]
        ref_in = referenced_cnt.get(tname, 0)
        has_measures = len(t["measure_columns"]) > 0
        has_time = len(t["time_columns"]) > 0

        # 分层推荐：DIM 维表层 vs DWD 事实明细层
        if _DIM_TABLE_RE.match(tname) or (ref_in > 0 and not _FACT_TABLE_RE.match(tname) and not has_measures):
            layer = "DIM"
            reason = f"被 {ref_in} 张表引用且以主数据/属性为主，建议建设为 DIM 维度表"
            dim_candidates.append({"table": tname, "comment": t["comment"], "pk": t["primary_keys"], "referenced_by": ref_in})
        elif _FACT_TABLE_RE.match(tname) or (has_measures and has_time):
            layer = "DWD"
            reason = f"含时间列({', '.join(t['time_columns'][:2])})与业务度量列({', '.join(t['measure_columns'][:3])})，建议入 DWD 事实层并上卷 DWS"
            fact_candidates.append({
                "table": tname,
                "comment": t["comment"],
                "time_cols": t["time_columns"],
                "measure_cols": t["measure_columns"],
                "dim_keys": [r["source_col"] for r in outgoing_refs.get(tname, [])],
            })
        else:
            layer = "DIM" if rcnt <= 200 and not has_measures else "DWD"
            reason = "按表规模与字段特征初步归类"

        t["recommended_layer"] = layer
        t["layer_reason"] = reason
        t["referenced_by_count"] = ref_in

        # ========== 完整性 Completeness ==========
        if rcnt == 0:
            issues.append(_issue("warning", "空表", "完整性", tname, f"表 {tname} 当前为 0 行，下游同步/指标将无数据产出", "DQ-COMP-EMPTY"))
            penalty += 5

        # ========== 唯一性 Uniqueness ==========
        if not t["primary_keys"]:
            issues.append(_issue(
                "warning", "缺少主键", "唯一性", tname,
                f"表 {tname} 未定义显式主键，增量同步、去重与幂等写入存在风险", "DQ-UNIQ-NO-PK",
            ))
            penalty += 4

        # 字段级诊断
        for c in t["columns"]:
            cname = c["name"]
            target = f"{tname}.{cname}"
            cl = cname.lower()
            kind = c["kind"]
            null_rate = float(c.get("null_rate") or 0)
            null_cnt = int(c.get("null_count") or 0)
            dist_cnt = int(c.get("distinct_count") or 0)
            dist_ratio = float(c.get("distinct_ratio") or 0)
            blank_cnt = int(c.get("blank_count") or 0)
            blank_rate = float(c.get("blank_rate") or 0)
            future_cnt = int(c.get("future_count") or 0)
            badfmt_cnt = int(c.get("bad_format_count") or 0)
            badfmt_rate = float(c.get("bad_format_rate") or 0)
            neg_cnt = int(c.get("neg_count") or 0)
            zero_cnt = int(c.get("zero_count") or 0)
            non_null = max(rcnt - null_cnt, 0)

            # —— 完整性 ——
            if c.get("is_pk") and null_cnt > 0:
                issues.append(_issue(
                    "error", "主键空值", "完整性", target,
                    f"主键存在 {null_cnt} 条空值，破坏实体完整性，需立即修复", "DQ-COMP-PK-NULL",
                ))
                penalty += 10
            elif cl.endswith("_id") and null_rate >= 5:
                if cl == "parent_id":
                    issues.append(_issue(
                        "info", "树形根节点空值", "完整性", target,
                        f"parent_id 空值率 {null_rate}%（{null_cnt}/{rcnt}），通常表示树形根节点，请确认是否符合模型",
                        "DQ-COMP-TREE-ROOT",
                    ))
                    penalty += 1
                else:
                    issues.append(_issue(
                        "warning", "关联键空值", "完整性", target,
                        f"关联键空值率 {null_rate}%（{null_cnt}/{rcnt}），JOIN 维度时会丢数或产生未知维", "DQ-COMP-FK-NULL",
                    ))
                    penalty += 3
            elif null_rate >= 50:
                issues.append(_issue(
                    "warning", "高空值率", "完整性", target,
                    f"空值率高达 {null_rate}%（{null_cnt}/{rcnt} 行），字段可用性差，建议确认是否废弃或拆分可选属性表", "DQ-COMP-NULL-HIGH",
                ))
                penalty += 3
            elif null_rate >= 10:
                issues.append(_issue(
                    "info", "存在空值", "完整性", target,
                    f"存在 {null_cnt} 条空值（{null_rate}%），DWD 清洗需明确兜底策略（默认值/未知码/过滤）", "DQ-COMP-NULL",
                ))
                penalty += 1
            elif null_cnt > 0 and _CRITICAL_NULL_RE.search(cl):
                issues.append(_issue(
                    "info", "关键字段空值", "完整性", target,
                    f"关键业务字段存在 {null_cnt} 条空值（{null_rate}%），建议在 ODS→DWD 强制补齐或打质量标签", "DQ-COMP-CRITICAL-NULL",
                ))
                penalty += 1

            if blank_cnt > 0:
                sev = "warning" if blank_rate >= 5 else "info"
                issues.append(_issue(
                    sev, "空字符串", "完整性", target,
                    f"存在 {blank_cnt} 条空白串（{blank_rate}%），与 NULL 语义不一致，建议统一清洗为空或默认值", "DQ-COMP-BLANK",
                ))
                penalty += 2 if blank_rate >= 5 else 1

            # —— 唯一性 ——
            if c.get("is_pk") and rcnt > 0 and dist_cnt < rcnt - null_cnt:
                dup = (rcnt - null_cnt) - dist_cnt
                issues.append(_issue(
                    "error", "主键不唯一", "唯一性", target,
                    f"主键去重后仅 {dist_cnt} 个值，疑似 {dup} 条重复，实体唯一性被破坏", "DQ-UNIQ-PK-DUP",
                ))
                penalty += 10
            elif _BIZ_KEY_RE.search(cl) and not c.get("is_pk") and rcnt >= 20 and dist_ratio < 95 and dist_cnt > 1:
                issues.append(_issue(
                    "warning", "业务键重复", "唯一性", target,
                    f"疑似业务唯一键基数率仅 {dist_ratio}%（distinct={dist_cnt}/{rcnt}），存在重复编码风险", "DQ-UNIQ-BIZKEY",
                ))
                penalty += 4
            elif (
                not c.get("is_pk")
                and not cl.endswith("_id")
                and not _ENUM_LIKE_RE.search(cl)
                and not _MEASURE_NAME_RE.search(cl)
                and kind in ("string", "numeric")
                and rcnt >= 50
                and 0 < dist_ratio <= 10
                and dist_cnt > 1
            ):
                issues.append(_issue(
                    "info", "高重复率", "唯一性", target,
                    f"重复率偏高：基数率仅 {dist_ratio}%（{dist_cnt} 个不同值 / {rcnt} 行），若非枚举维值建议核查录入规范", "DQ-UNIQ-HIGH-DUP",
                ))
                penalty += 1
            # —— 有效性 Validity ——
            if kind == "numeric" and neg_cnt > 0:
                allow_neg = any(k in tname.lower() for k in ("refund", "settlement", "bill", "adjust"))
                allow_neg = allow_neg or any(k in cl for k in ("refund", "adjust", "diff", "delta"))
                if not allow_neg:
                    issues.append(_issue(
                        "error", "异常负值", "有效性", target,
                        f"发现 {neg_cnt} 条负值（最小值 {c.get('min')}），疑似脏数据或未拆分冲红；DWD 建议拆正负流水或过滤", "DQ-VAL-NEG",
                    ))
                    penalty += 6

            if kind == "numeric" and _AMOUNT_NAME_RE.search(cl) and non_null > 0:
                zero_rate = round(zero_cnt / non_null * 100, 2)
                if zero_rate >= 30:
                    issues.append(_issue(
                        "warning", "异常零值", "有效性", target,
                        f"金额/价格类字段零值率 {zero_rate}%（{zero_cnt}/{non_null}），需确认是否未计价、赠品或录入缺省", "DQ-VAL-ZERO",
                    ))
                    penalty += 3
                avg_v = c.get("avg")
                max_v = c.get("max")
                try:
                    if avg_v is not None and max_v is not None and float(avg_v) > 0 and float(max_v) > float(avg_v) * 50:
                        issues.append(_issue(
                            "warning", "数值越界", "准确性", target,
                            f"最大值 {max_v} 远超均值 {avg_v}（>50 倍），疑似录入错误或单位不一致，建议抽样复核", "DQ-ACC-OUTLIER",
                        ))
                        penalty += 3
                except (TypeError, ValueError):
                    pass

            if badfmt_cnt > 0:
                fmt_hint = "手机号" if _MOBILE_NAME_RE.search(cl) else ("邮箱" if _EMAIL_NAME_RE.search(cl) else "身份证号")
                sev = "error" if badfmt_rate >= 10 else "warning"
                issues.append(_issue(
                    sev, "格式非法", "有效性", target,
                    f"{fmt_hint}格式不合规 {badfmt_cnt} 条（占非空 {badfmt_rate}%），建议正则校验并回流业务侧修正", "DQ-VAL-FORMAT",
                ))
                penalty += 5 if badfmt_rate >= 10 else 2

            if kind == "string" and c.get("max_len") is not None:
                try:
                    max_len = int(c["max_len"] or 0)
                    min_len = int(c.get("min_len") or 0)
                    if max_len >= 500 and not any(k in cl for k in ("desc", "remark", "comment", "content", "detail", "note", "地址", "address")):
                        issues.append(_issue(
                            "info", "长度异常", "有效性", target,
                            f"最大长度达 {max_len}，非常规短字段，可能混入长文本/脏 JSON，建议截断或迁至扩展表", "DQ-VAL-LEN",
                        ))
                        penalty += 1
                    if min_len == 0 and blank_cnt == 0 and non_null > 0:
                        # min_len=0 but blank already counted separately; skip
                        pass
                except (TypeError, ValueError):
                    pass

            if (
                not c.get("is_pk")
                and rcnt >= 20
                and dist_cnt == 1
                and null_rate < 100
                and not _ENUM_LIKE_RE.search(cl)
            ):
                issues.append(_issue(
                    "info", "常量列", "有效性", target,
                    f"全表仅 1 个不同值（空值率 {null_rate}%），对分析无区分度，可考虑下线或改为配置常量", "DQ-VAL-CONST",
                ))
                penalty += 1

            if _ENUM_LIKE_RE.search(cl) and rcnt >= 50 and dist_cnt > 30:
                issues.append(_issue(
                    "warning", "枚举过散", "有效性", target,
                    f"状态/类型类字段出现 {dist_cnt} 个不同值，疑似自由文本录入，建议码表收敛", "DQ-VAL-ENUM-SPRAWL",
                ))
                penalty += 2

            # —— 时效性 Timeliness ——
            if kind == "time" and future_cnt > 0:
                issues.append(_issue(
                    "error", "未来时间", "时效性", target,
                    f"存在 {future_cnt} 条晚于当前时间的记录，时钟/时区或脏数据问题，会影响增量水位与 SLA", "DQ-TIME-FUTURE",
                ))
                penalty += 5

            if kind == "time" and c.get("max") and rcnt > 0 and (_FACT_TABLE_RE.match(tname) or has_measures):
                try:
                    max_raw = str(c["max"]).replace("T", " ")
                    max_dt = datetime.datetime.fromisoformat(max_raw[:19])
                    lag_days = (datetime.datetime.now() - max_dt).days
                    if lag_days >= 90:
                        issues.append(_issue(
                            "warning", "数据陈旧", "时效性", target,
                            f"事实表最新时间 {c['max']}，已滞后约 {lag_days} 天，请检查同步任务是否停更", "DQ-TIME-STALE",
                        ))
                        penalty += 4
                    elif lag_days >= 30:
                        issues.append(_issue(
                            "info", "数据陈旧", "时效性", target,
                            f"最新时间 {c['max']}，滞后约 {lag_days} 天，关注增量同步时效", "DQ-TIME-STALE",
                        ))
                        penalty += 1
                except Exception:
                    pass

    # ========== 一致性 / 关联完整性 Integrity ==========
    for rel in relations:
        oc = int(rel.get("orphan_count") or 0)
        if oc > 0:
            issues.append(_issue(
                "error", "外键孤儿记录", "一致性",
                f"{rel['source_table']}.{rel['source_col']} -> {rel['target_table']}.{rel['target_col']}",
                f"存在 {oc} 条孤儿记录在目标表找不到主键（匹配率 {rel.get('match_rate')}%），"
                f"DWD 关联请用 LEFT JOIN 并兜底未知维值",
                "DQ-CONS-ORPHAN",
            ))
            penalty += 8

    # 问题排序：严重 > 警告 > 提示，同类按维度
    _sev_rank = {"error": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda x: (_sev_rank.get(x.get("severity"), 9), x.get("dimension", ""), x.get("category", "")))

    score = max(30, min(100, 100 - penalty))
    modeling_advice = _build_modeling_plan(
        table_profiles, relations, issues, dim_candidates, fact_candidates, source="rule",
    )
    return issues, modeling_advice, score


def _field_role(col: dict) -> str:
    name = (col.get("name") or "").lower()
    if col.get("is_pk"):
        return "pk"
    if name.endswith("_id"):
        return "fk"
    if col.get("kind") == "time":
        return "time"
    if col.get("kind") == "numeric" and _MEASURE_NAME_RE.search(name):
        return "measure"
    # 名称类字段即使含 category/status 字样也不当枚举码表（如 category_name）
    if name.endswith("_name") or name.endswith("_desc") or name.endswith("_title"):
        return "attr"
    if _ENUM_LIKE_RE.search(name):
        return "enum"
    return "attr"


def _field_sync_plan(col: dict, issues: list[dict], table_name: str) -> dict:
    """规则引擎字段同步建议（LLM 可覆盖 sync_advice / null_strategy）。"""
    role = _field_role(col)
    name = col.get("name") or ""
    target = f"{table_name}.{name}"
    related = [i for i in issues if i.get("target") == target or str(i.get("target") or "").startswith(target)]
    sync = "keep"
    null_strategy = "keep"
    advice = "原样同步到下游"
    if role == "pk":
        null_strategy = "reject"
        advice = "主键原样保留，禁止空值"
    elif role == "fk":
        null_strategy = "unknown_key"
        advice = "关联键保留；孤儿键在 DWD 用未知维兜底"
    elif role == "measure":
        if any(i.get("category") == "异常负值" for i in related):
            sync = "clean"
            advice = "度量列需清洗负值/冲红后再入 DWD/DWS"
        else:
            advice = "度量列保留数值精度，供 DWS 聚合"
    elif role == "time":
        if any(i.get("category") == "未来时间" for i in related):
            sync = "clean"
            advice = "时间列需剔除/修正未来时间，作为增量水位与 DWS 日粒度来源"
        else:
            advice = "时间列标准化后作为事实业务时间"
    elif any(i.get("category") in ("格式非法", "空字符串") for i in related):
        sync = "clean"
        advice = "建议格式校验与空白串归一后再同步"
    elif float(col.get("null_rate") or 0) >= 50:
        sync = "optional"
        advice = "高空值率字段可降为可选属性或拆扩展表"
    elif role == "enum":
        # 设计动作落地：map_code ≠ 删除原字段
        # 同名字段（如多表 status）默认按表隔离码表，避免互相覆盖
        dict_table, share_scope = _dict_table_name(table_name, name)
        sync = "map_code"
        null_strategy = "unknown_code"
        scope_tip = "跨表共享全局码表" if share_scope == "global" else "按源表隔离码表（避免同名字段冲突）"
        advice = (
            f"映射码表 `{dict_table}`（{scope_tip}）：保留原字段 `{name}`，"
            f"并新增 `{name}_code`；DWD 两列都落，分析优先用码值"
        )
    result = {
        "name": name,
        "source_name": name,
        "type": col.get("type") or "",
        "kind": col.get("kind") or "other",
        "role": role,
        "comment": col.get("comment") or "",
        "nullable": bool(col.get("nullable")),
        "null_rate": col.get("null_rate") or 0,
        "sync": sync,
        "null_strategy": null_strategy,
        "sync_advice": advice,
    }
    if role == "enum":
        dict_table, share_scope = _dict_table_name(table_name, name)
        result["code_table"] = dict_table
        result["code_field"] = f"{name}_code"
        result["code_mode"] = "dict_map"
        result["dict_share_scope"] = share_scope
        result["keep_original"] = True
        result["add_code_field"] = True
    return result


def _build_code_tables_for_dim(source_table: str, columns: list[dict], fields: list[dict]) -> list[dict]:
    """为 DIM 中 map_code 枚举字段生成码表设计（含同名冲突隔离）。"""
    col_map = {c.get("name"): c for c in (columns or [])}
    out = []
    for f in fields or []:
        if f.get("sync") != "map_code" and f.get("role") != "enum":
            continue
        name = f.get("name") or ""
        if not name:
            continue
        src = col_map.get(name) or {}
        values = []
        for tv in (src.get("top_values") or [])[:20]:
            values.append({
                "code": str(tv.get("value")),
                "name": str(tv.get("value")),
                "count": tv.get("count"),
                "ratio": tv.get("ratio"),
            })
        dict_table, share_scope = _dict_table_name(source_table, name)
        dict_table = f.get("code_table") or dict_table
        share_scope = f.get("dict_share_scope") or share_scope
        out.append({
            "source_table": source_table,
            "source_field": name,
            "dict_table": dict_table,
            "code_field": f.get("code_field") or f"{name}_code",
            "share_scope": share_scope,
            "natural_values": values,
            "unknown_code": -1,
            "unknown_name": "未知",
            "action": (
                f"从 ODS/`{source_table}.{name}` 抽取去重枚举，落码表 `{dict_table}`"
                f"（{'全局共享' if share_scope == 'global' else '表级隔离'}）；"
                f"DIM/DWD 保留原文并新增 `{f.get('code_field') or name + '_code'}`"
            ),
        })
        f["sync"] = "map_code"
        f["code_table"] = dict_table
        f["code_field"] = f.get("code_field") or f"{name}_code"
        f["code_mode"] = "dict_map"
        f["dict_share_scope"] = share_scope
        f["keep_original"] = True
        f["add_code_field"] = True
        f["sync_advice"] = (
            f"映射码表 `{dict_table}`（{'全局共享' if share_scope == 'global' else '表级隔离，避免与其他表同名字段冲突'}）："
            f"保留原字段 `{name}`，新增 `{f['code_field']}`"
        )
    return out


def _collect_dict_catalog(dim_items: list[dict], dwd_items: list[dict]) -> list[dict]:
    """汇总全库码表目录：同名字段冲突可见，全局共享可合并。"""
    catalog: dict[str, dict] = {}
    for layer_name, items in (("DIM", dim_items), ("DWD", dwd_items)):
        for it in items or []:
            src_table = it.get("source_table") or ""
            for ct in it.get("code_tables") or []:
                key = ct.get("dict_table")
                if not key:
                    continue
                row = catalog.setdefault(key, {
                    "dict_table": key,
                    "share_scope": ct.get("share_scope") or "table",
                    "code_field": ct.get("code_field"),
                    "used_by": [],
                    "source_fields": [],
                    "sample_values": [],
                })
                used = f"{src_table}.{ct.get('source_field')}"
                if used not in row["used_by"]:
                    row["used_by"].append(used)
                sf = ct.get("source_field")
                if sf and sf not in row["source_fields"]:
                    row["source_fields"].append(sf)
                if not row["sample_values"] and ct.get("natural_values"):
                    row["sample_values"] = [v.get("name") for v in (ct.get("natural_values") or [])[:5]]
            for fld in it.get("fields") or []:
                if fld.get("sync") != "map_code":
                    continue
                key = fld.get("code_table")
                if not key:
                    continue
                row = catalog.setdefault(key, {
                    "dict_table": key,
                    "share_scope": fld.get("dict_share_scope") or "table",
                    "code_field": fld.get("code_field"),
                    "used_by": [],
                    "source_fields": [],
                    "sample_values": [],
                })
                used = f"{src_table}.{fld.get('name')}"
                if used not in row["used_by"]:
                    row["used_by"].append(used)
    # 标注：若同名字段却落到不同码表，便于前端提示「已隔离」
    by_field: dict[str, list[str]] = {}
    for d in catalog.values():
        for sf in d.get("source_fields") or []:
            by_field.setdefault(sf, []).append(d["dict_table"])
    for d in catalog.values():
        conflicts = []
        for sf in d.get("source_fields") or []:
            tables = by_field.get(sf) or []
            if len(set(tables)) > 1:
                conflicts.append({"field": sf, "dict_tables": sorted(set(tables))})
        d["name_collisions"] = conflicts
        d["collision_resolved"] = bool(conflicts) and d.get("share_scope") == "table"
    return sorted(catalog.values(), key=lambda x: x["dict_table"])


def _judge_core_measures(measure_cols: list[str], pk_cols: list[str], all_cols: list[dict]) -> list[dict]:
    """启发式核心度量价值判断（LLM 可覆盖 priority / value_reason）。

    完整性目标：至少覆盖「单据量 + 金额汇总 +（可选）件数/客数/均价」。
    """
    out = []
    name_set = {c["name"] for c in all_cols}

    # 1) 单据量
    for pk in pk_cols[:1]:
        out.append({
            "alias": f"cnt_{pk}",
            "func": "COUNT",
            "field": pk,
            "priority": "high",
            "value_reason": "按主键计数得到业务单据量，是主题汇总的基础度量",
        })

    # 2) 金额 / 数量类 SUM
    amount_fields = []
    for m in measure_cols:
        if m not in name_set:
            continue
        ml = m.lower()
        if _UNIT_PRICE_RE.search(ml) and "amount" not in ml and "amt" not in ml:
            out.append({
                "alias": f"avg_{m}",
                "func": "AVG",
                "field": m,
                "priority": "medium",
                "value_reason": "单价/成本价应用均值，不宜 SUM",
            })
        elif _AMOUNT_NAME_RE.search(ml) or any(k in ml for k in ("gmv", "sales", "pay", "settle", "net", "gross")):
            amount_fields.append(m)
            out.append({
                "alias": f"sum_{m}",
                "func": "SUM",
                "field": m,
                "priority": "high",
                "value_reason": "金额类字段，适合作为核心经营汇总（GMV/应收/结算）",
            })
        elif any(k in ml for k in ("qty", "quantity", "cnt", "count", "num", "件数")):
            out.append({
                "alias": f"sum_{m}",
                "func": "SUM",
                "field": m,
                "priority": "high",
                "value_reason": "数量/件数汇总，可与金额交叉看客单结构",
            })
        else:
            out.append({
                "alias": f"sum_{m}",
                "func": "SUM",
                "field": m,
                "priority": "medium",
                "value_reason": "业务度量列，建议纳入主题汇总观察",
            })

    # 3) 常见业务实体去重（客户/门店/商品）
    for c in all_cols:
        n = c.get("name") or ""
        nl = n.lower()
        if c.get("is_pk"):
            continue
        if nl in ("customer_id", "user_id", "member_id", "买家id") or nl.endswith("customer_id"):
            out.append({
                "alias": f"uv_{n}",
                "func": "COUNT_DISTINCT",
                "field": n,
                "priority": "high",
                "value_reason": "去重客户数，衡量覆盖面与复购分母",
            })
        elif nl in ("store_id", "shop_id", "门店id"):
            out.append({
                "alias": f"store_cnt_{n}",
                "func": "COUNT_DISTINCT",
                "field": n,
                "priority": "medium",
                "value_reason": "去重门店数，衡量渠道/网点覆盖",
            })
        elif nl in ("product_id", "sku_id", "item_id", "商品id"):
            out.append({
                "alias": f"sku_cnt_{n}",
                "func": "COUNT_DISTINCT",
                "field": n,
                "priority": "medium",
                "value_reason": "去重商品数，衡量动销 SKU 丰富度",
            })

    # 4) 若有金额但没有均价，补一个 AVG(金额) 作为客单额代理（弱启发）
    if amount_fields and not any(x["func"] == "AVG" for x in out):
        m0 = amount_fields[0]
        out.append({
            "alias": f"avg_{m0}",
            "func": "AVG",
            "field": m0,
            "priority": "medium",
            "value_reason": "金额均值可近似客单/笔单价，辅助结构分析",
        })

    # 去重保序
    seen = set()
    uniq = []
    for x in out:
        if x["field"] not in name_set:
            continue
        key = (x["func"], x["field"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(x)
    return uniq[:12]


def _build_modeling_plan(
    table_profiles: list[dict],
    relations: list[dict],
    issues: list[dict],
    dim_candidates: list[dict],
    fact_candidates: list[dict],
    source: str = "rule",
) -> dict:
    """构建 ODS→DWD/DIM→DWS 建模 JSON（无 ADS）。下层 upstream 指向上层目标表。"""
    tbl_map = {t["table_name"]: t for t in table_profiles}
    # 源表 -> DIM 目标
    dim_target_by_src = {d["table"]: _dim_table_name(d["table"]) for d in dim_candidates}
    # PK 列 -> 维表
    pk_to_dim: dict[str, dict] = {}
    for d in dim_candidates:
        for pk in d.get("pk") or []:
            pk_to_dim[pk] = {"source_table": d["table"], "dim_table": dim_target_by_src[d["table"]], "pk": pk}

    # ODS：业务源 → ods.*（有业务时间则规划首全量 + 后续 T+1 增量）
    ods_items = []
    for t in table_profiles:
        tname = t["table_name"]
        fields = [_field_sync_plan(c, issues, tname) for c in (t.get("columns") or [])]
        ods_table = _ods_table_name(tname)
        incr_col = _pick_biz_incr_time_field(t.get("time_columns") or [], t.get("columns") or [])
        ods_items.append({
            "id": f"ods_{tname}",
            "source_table": tname,
            "upstream": tname,
            "upstream_layer": "source",
            "target_table": ods_table,
            "comment": t.get("comment") or "",
            "pk": list(t.get("primary_keys") or []),
            "sync_mode": "incremental" if incr_col else "overwrite",
            "biz_incr_time_field": incr_col,
            "incremental_col": incr_col if incr_col else None,
            "field_count": len(fields),
            "fields": fields,
            "action": (
                f"贴源同步：首次全量落 ODS；有业务时间 `{incr_col}` 时另配 T+1 增量抽取"
                if incr_col else
                "贴源同步：与业务库同构落入 ODS（无可靠业务时间，仅全量）"
            ),
            "quality_notes": [
                i["message"] for i in issues
                if i.get("target") == tname or str(i.get("target") or "").startswith(f"{tname}.")
            ][:5],
        })

    # DIM：来自 ODS（枚举字段落地为统一码表映射，不只写建议文案）
    dim_items = []
    for d in dim_candidates:
        tname = d["table"]
        t = tbl_map.get(tname) or {}
        fields = [_field_sync_plan(c, issues, tname) for c in (t.get("columns") or [])]
        # 维表侧重属性，度量列可降权
        for f in fields:
            if f["role"] == "measure":
                f["sync"] = "optional"
                f["sync_advice"] = "维表一般不保留交易度量，可选下沉或不入 DIM"
        code_tables = _build_code_tables_for_dim(tname, t.get("columns") or [], fields)
        action = "从 ODS 抽取主数据属性沉淀为公共维表，供 DWD 关联与 DWS 取维属性"
        if code_tables:
            action += f"；含 {len(code_tables)} 个枚举字段需码表映射（详情查看）"
        dim_items.append({
            "id": f"dim_{tname}",
            "source_table": tname,
            "upstream": _ods_table_name(tname),
            "upstream_layer": "ODS",
            "target_table": _dim_table_name(tname),
            "comment": d.get("comment") or t.get("comment") or "",
            "pk": list(d.get("pk") or t.get("primary_keys") or []),
            "referenced_by": int(d.get("referenced_by") or 0),
            "field_count": len(fields),
            "fields": fields,
            "code_tables": code_tables,
            "action": action,
            "quality_notes": [
                i["message"] for i in issues
                if i.get("target") == tname or str(i.get("target") or "").startswith(f"{tname}.")
            ][:5],
        })

        # DWD：来自 ODS，维键指向 DIM
    dwd_items = []
    for f in fact_candidates:
        tname = f["table"]
        t = tbl_map.get(tname) or {}
        fields = [_field_sync_plan(c, issues, tname) for c in (t.get("columns") or [])]
        # 枚举 map_code：DWD 明确「原值保留 + 码值新增」，码表名与 DIM 同规则（防同名冲突）
        dwd_code_tables = []
        for fld in fields:
            if fld.get("sync") == "map_code" or fld.get("role") == "enum":
                dict_table, share_scope = _dict_table_name(tname, fld["name"])
                fld["sync"] = "map_code"
                fld["keep_original"] = True
                fld["add_code_field"] = True
                fld["code_table"] = fld.get("code_table") or dict_table
                fld["code_field"] = fld.get("code_field") or f"{fld['name']}_code"
                fld["dict_share_scope"] = share_scope
                fld["sync_advice"] = (
                    f"DWD 保留原字段 `{fld['name']}`，并新增 `{fld['code_field']}` "
                    f"映射 `{fld['code_table']}`（{'全局共享' if share_scope == 'global' else '表级隔离'}）；"
                    f"分析用码值，原文用于审计/展示"
                )
                dwd_code_tables.append({
                    "source_table": tname,
                    "source_field": fld["name"],
                    "dict_table": fld["code_table"],
                    "code_field": fld["code_field"],
                    "share_scope": share_scope,
                    "action": fld["sync_advice"],
                })
        dim_keys_detail = []
        for dk in f.get("dim_keys") or []:
            ref = pk_to_dim.get(dk)
            dim_keys_detail.append({
                "field": dk,
                "ref_dim": (ref or {}).get("dim_table"),
                "ref_pk": (ref or {}).get("pk") or dk,
                "join_type": "LEFT",
                "source": "dim" if ref else "dwd",
            })
        clean_rules = []
        for i in issues:
            tgt = str(i.get("target") or "")
            if tgt == tname or tgt.startswith(f"{tname}."):
                if i.get("category") in ("异常负值", "外键孤儿记录", "格式非法", "未来时间", "高空值率", "空字符串"):
                    clean_rules.append(f"[{i.get('category')}] {i.get('message')}")
        time_cols = list(f.get("time_cols") or [])
        biz_time = _pick_biz_incr_time_field(time_cols, t.get("columns") or [])
        if biz_time and biz_time in time_cols:
            time_cols = [biz_time] + [c for c in time_cols if c != biz_time]
        elif biz_time:
            time_cols = [biz_time] + time_cols
        dwd_action = "从 ODS 明细清洗：空值/孤儿键兜底、负值治理，保留可追溯事实粒度"
        if biz_time:
            dwd_action += f"；日增量业务时间 `{biz_time}` 向下传递给 DWS"
        if dwd_code_tables:
            dwd_action += f"；含 {len(dwd_code_tables)} 个枚举字段需码表映射（详情查看）"
        dwd_items.append({
            "id": f"dwd_{tname}",
            "source_table": tname,
            "upstream": _ods_table_name(tname),
            "upstream_layer": "ODS",
            "target_table": _dwd_table_name(tname),
            "comment": f.get("comment") or t.get("comment") or "",
            "time_cols": time_cols,
            "biz_incr_time_field": biz_time,
            "incremental_col": biz_time,
            "measure_cols": list(f.get("measure_cols") or []),
            "dim_keys": list(f.get("dim_keys") or []),
            "dim_keys_detail": dim_keys_detail,
            "field_count": len(fields),
            "fields": fields,
            "code_tables": dwd_code_tables,
            "clean_rules": clean_rules[:8],
            "action": dwd_action,
            "quality_notes": clean_rules[:5],
        })

    # DWS：来自 DWD；维度可来自 DWD 自身维键，也可经 DIM 扩展属性
    dws_items = []
    dwd_by_src = {d["source_table"]: d for d in dwd_items}
    for f in fact_candidates:
        tname = f["table"]
        t = tbl_map.get(tname) or {}
        dwd_ref = dwd_by_src.get(tname) or {}
        time_col = (
            dwd_ref.get("biz_incr_time_field")
            or _pick_biz_incr_time_field(f.get("time_cols") or [], t.get("columns") or [])
            or ((f.get("time_cols") or ["dt"])[0])
        )
        dwd_table = _dwd_table_name(tname)
        dimensions = []
        # 汇总维：排除单据级事务 ID，只保留实体/属性维
        agg_dim_keys = []
        for dk in f.get("dim_keys") or []:
            if _TX_ID_RE.match(dk):
                continue
            # item_id 在 _ENTITY_DIM_RE 里有，但作为明细主键应排除；上面 TX 已覆盖常见
            if dk.lower() in ("item_id", "order_item_id"):
                continue
            if _ENTITY_DIM_RE.search(dk) or dk.lower().endswith("_id"):
                agg_dim_keys.append(dk)
        # 保证至少有一个业务实体维；否则降级用非事务维键
        if not agg_dim_keys:
            agg_dim_keys = [dk for dk in (f.get("dim_keys") or []) if not _TX_ID_RE.match(dk)][:2]

        for dk in agg_dim_keys[:4]:
            ref = pk_to_dim.get(dk)
            dimensions.append({
                "alias": dk,
                "source": "dwd",
                "field": dk,
                "from_table": dwd_table,
                "via_dim": None,
                "dim_attrs": [],
                "note": "来自当前 DWD 事实表上的维键（实体维，非单据号）",
            })
            if ref:
                dim_src = tbl_map.get(ref["source_table"]) or {}
                attr_cols = [
                    c["name"] for c in (dim_src.get("columns") or [])
                    if not c.get("is_pk")
                    and c["name"].lower() != dk.lower()
                    and (
                        (c["name"].lower().endswith("_id") and not _TX_ID_RE.match(c["name"]))
                        or c.get("kind") == "string"
                        or _ENUM_LIKE_RE.search(c["name"])
                    )
                ][:3]
                if attr_cols:
                    dimensions.append({
                        "alias": f"{_dim_table_name(ref['source_table']).split('.')[-1]}_attrs",
                        "source": "dim",
                        "field": ",".join(attr_cols),
                        "from_table": ref["dim_table"],
                        "via_dim": ref["dim_table"],
                        "join_on": dk,
                        "dim_attrs": attr_cols,
                        "note": f"经 DIM {ref['dim_table']} 扩展属性，JOIN ON {dk}",
                    })
        core_measures = _judge_core_measures(
            list(f.get("measure_cols") or []),
            list(t.get("primary_keys") or []),
            list(t.get("columns") or []),
        )
        grain_label = ["dt"] + [d["alias"] for d in dimensions if d["source"] == "dwd"]
        dws_items.append({
            "id": f"dws_{tname}_1d",
            "source_fact": tname,
            "upstream": dwd_table,
            "upstream_layer": "DWD",
            "source_dwd": dwd_table,
            "target_table": _dws_table_name(tname),
            "grain": {
                "time": {
                    "field": time_col,
                    "grain": "day",
                    "alias": "dt",
                    "biz_incr_time_field": time_col,
                },
                "dimensions": dimensions,
                "label": " + ".join(grain_label),
            },
            "grain_keys": grain_label,
            "biz_incr_time_field": time_col,
            "incremental_col": time_col,
            "core_measures": core_measures,
            "measures": [m["field"] for m in core_measures if m["func"] not in ("COUNT", "COUNT_DISTINCT")][:8],
            "action": (
                f"从 DWD 按「日({time_col}) + 实体维键」轻度汇总；T+1 仅加工昨日业务日；"
                "维属性可 JOIN DIM；核心度量按价值判断选出"
            ),
            "quality_notes": [],
        })

    completeness = _modeling_completeness(ods_items, dim_items, dwd_items, dws_items)
    dict_catalog = _collect_dict_catalog(dim_items, dwd_items)

    suggested_dws_grains = [
        {
            "source_fact": x["source_fact"],
            "suggested_dws": x["target_table"].split(".", 1)[-1],
            "grain": x.get("grain_keys") or [],
            "measures": [m.get("alias") or m.get("field") for m in (x.get("core_measures") or [])],
            "suggested_metrics": [],
        }
        for x in dws_items
    ]

    return {
        "version": "2.1",
        "source": source,
        "flow": ["source", "ODS", "DWD|DIM", "DWS"],
        "layers": [
            {
                "code": "ODS",
                "name": "贴源层",
                "subtitle": "业务源 → ODS",
                "desc": "下层一律从上层消费：业务表先落入 ODS，保持同构，作为审计底账与下游唯一入口。",
                "upstream": "source",
                "items": ods_items,
            },
            {
                "code": "DWD",
                "name": "明细层",
                "subtitle": "ODS → DWD 事实明细",
                "desc": "从 ODS 做业务清洗与维表关联，保留可追溯明细；不直接读业务源。枚举字段按码表映射（表级隔离/全局共享）。",
                "upstream": "ODS",
                "items": dwd_items,
            },
            {
                "code": "DIM",
                "name": "维度层",
                "subtitle": "ODS → DIM 公共维 + 码表",
                "desc": "从 ODS 抽取主数据维表；枚举映射 dim.dict_* 码表。同名字段（如多表 status）默认按表隔离建码表，gender 等全局字段可跨表共享。",
                "upstream": "ODS",
                "items": dim_items,
            },
            {
                "code": "DWS",
                "name": "汇总层",
                "subtitle": "DWD (+ DIM) → 日+维键汇总",
                "desc": "从 DWD 按日与维键轻度汇总；维度可来自 DWD 维键，也可 JOIN DIM 扩展属性；核心度量按业务价值挑选。",
                "upstream": "DWD+DIM",
                "items": dws_items,
            },
        ],
        "completeness": completeness,
        "dict_catalog": dict_catalog,
        "dim_tables": dim_candidates,
        "fact_tables": fact_candidates,
        "suggested_dws_grains": suggested_dws_grains,
    }


def _modeling_completeness(ods, dim, dwd, dws) -> dict:
    missing = []
    ods_targets = {x["target_table"] for x in ods}
    dwd_up = {x.get("upstream") for x in dwd}
    dws_up = {x.get("upstream") for x in dws}
    for x in dwd:
        if x.get("upstream") not in ods_targets:
            missing.append(f"DWD {x.get('target_table')} 的 upstream 不在 ODS")
    for x in dim:
        if x.get("upstream") not in ods_targets:
            missing.append(f"DIM {x.get('target_table')} 的 upstream 不在 ODS")
    dwd_targets = {x["target_table"] for x in dwd}
    for x in dws:
        if x.get("upstream") not in dwd_targets:
            missing.append(f"DWS {x.get('target_table')} 的 upstream 不在 DWD")
    for x in dws:
        if not (x.get("core_measures") or []):
            missing.append(f"DWS {x.get('target_table')} 缺少核心度量")
        g = x.get("grain") or {}
        if not (g.get("time") or {}).get("field"):
            missing.append(f"DWS {x.get('target_table')} 缺少时间粒度")
    return {
        "ods_count": len(ods),
        "dim_count": len(dim),
        "dwd_count": len(dwd),
        "dws_count": len(dws),
        "every_dwd_from_ods": all(u in ods_targets for u in dwd_up if u),
        "every_dim_from_ods": True,
        "every_dws_from_dwd": all(u in dwd_targets for u in dws_up if u),
        "missing": missing,
        "ok": len(missing) == 0,
    }


def _render_markdown(report: dict) -> str:
    lines = [
        f"# 数据探查报告：{report['name']}",
        "",
        f"- **数据源**：{report['source_name']} (`{report['engine'].upper()}`)",
        f"- **数据库**：`{report['database_name']}`",
        f"- **探查范围**：{report['table_count']} 张表，共 {report['total_rows']} 行",
        f"- **综合数据健康分**：**{report['quality_score']} / 100**",
        f"- **发现关联关系**：{report['relation_count']} 条 | **质量问题**：{report['issue_count']} 项 | **耗时**：{report['elapsed_ms']} ms",
        "",
        "## 一、表级画像与数仓分层建议",
        "| 表名 | 中文注释 | 行数 | 列数 | 主键 | 建议分层 | 分层依据 |",
        "|---|---|---:|---:|---|---|---|",
    ]
    for t in report["tables"]:
        pk = ", ".join(t["primary_keys"]) or "无"
        lines.append(f"| `{t['table_name']}` | {t['comment'] or '-'} | {t['row_count']} | {t['col_count']} | `{pk}` | **{t['recommended_layer']}** | {t['layer_reason']} |")

    lines += [
        "",
        "## 二、表间关联关系与完整性检测",
        "| 源表.列 | 目标表.列 | 关联类型 | 匹配率 | 孤儿记录数 |",
        "|---|---|---|---:|---:|",
    ]
    for r in report["relations"]:
        rtype = "显式外键" if r["relation_type"] == "explicit_fk" else "隐式推断"
        mr = f"{r['match_rate']}%" if r.get("match_rate") is not None else "-"
        lines.append(f"| `{r['source_table']}.{r['source_col']}` | `{r['target_table']}.{r['target_col']}` | {rtype} | {mr} | {r.get('orphan_count', 0)} |")

    lines += ["", "## 三、数据质量问题诊断（六大维度）"]
    if not report["issues"]:
        lines.append("未发现明显数据质量异常。")
    else:
        for i, iss in enumerate(report["issues"], 1):
            dim = iss.get("dimension") or "-"
            rid = iss.get("rule_id") or ""
            rid_s = f" `{rid}`" if rid else ""
            lines.append(
                f"{i}. **[{iss['severity'].upper()} / {dim} / {iss['category']}]**{rid_s} "
                f"`{iss['target']}`：{iss['message']}"
            )

    lines += ["", "## 四、数仓分层建模建议（ODS → DWD/DIM → DWS）"]
    ma = report.get("modeling_advice") or {}
    comp = ma.get("completeness") or {}
    if comp:
        lines.append(
            f"- 完整性：ODS {comp.get('ods_count', 0)} / DIM {comp.get('dim_count', 0)} / "
            f"DWD {comp.get('dwd_count', 0)} / DWS {comp.get('dws_count', 0)}；"
            f"{'通过' if comp.get('ok') else '缺口 ' + str(comp.get('missing') or [])}"
        )
        lines.append(f"- 计划来源：`{ma.get('source') or 'rule'}`")
    layers = [L for L in (ma.get("layers") or []) if L.get("code") != "ADS"]
    if layers:
        for layer in layers:
            lines.append(f"### {layer.get('code')} · {layer.get('name')}（{layer.get('subtitle') or ''}）")
            lines.append(layer.get("desc") or "")
            for it in layer.get("items") or []:
                code = layer.get("code")
                if code == "ODS":
                    lines.append(
                        f"- `{it.get('source_table')}` → `{it.get('target_table')}` "
                        f"（{it.get('field_count', len(it.get('fields') or []))} 字段）：{it.get('action')}"
                    )
                elif code == "DWD":
                    lines.append(
                        f"- `{it.get('upstream') or it.get('source_table')}` → `{it.get('target_table')}`："
                        f"{it.get('action')}"
                    )
                elif code == "DIM":
                    lines.append(
                        f"- `{it.get('upstream') or it.get('source_table')}` → `{it.get('target_table')}`"
                        f"（PK: {', '.join(it.get('pk') or []) or '-'}）：{it.get('action')}"
                    )
                elif code == "DWS":
                    grain = it.get("grain")
                    if isinstance(grain, dict):
                        label = grain.get("label") or ""
                    else:
                        label = ", ".join(it.get("grain_keys") or grain or [])
                    measures = it.get("core_measures") or []
                    if measures and isinstance(measures[0], dict):
                        mtxt = ", ".join(f"{m.get('func')}({m.get('field')})" for m in measures)
                    else:
                        mtxt = ", ".join(it.get("measures") or [])
                    lines.append(
                        f"- `{it.get('upstream') or it.get('source_dwd')}` → `{it.get('target_table')}`，"
                        f"粒度 `{label}`，核心度量 `{mtxt}`"
                    )
            lines.append("")
    else:
        for g in ma.get("suggested_dws_grains", []):
            lines.append(
                f"- 基于事实表 `{g['source_fact']}` → 建议建 `{g['suggested_dws']}`，"
                f"汇总粒度 `{', '.join(g.get('grain') or [])}`，核心度量 `{', '.join(g.get('measures') or [])}`"
            )
    return "\n".join(lines)


def run_profile(payload: dict, username: str = "admin") -> dict:
    """执行一次多表数据探查并持久化报告。"""
    t0 = time.time()
    source_id = payload.get("source_id")
    engine = payload.get("engine")
    db = (payload.get("database_name") or "").strip()
    tables = [str(t).strip() for t in (payload.get("tables") or []) if str(t).strip()]
    if not db:
        raise ValueError("请选择要探查的数据库")

    eng, src, db, conn = _connect_source(source_id, engine, db)
    try:
        all_tbl_meta = {t["name"]: t for t in list_tables(source_id, db, eng)}
        if not tables:
            tables = list(all_tbl_meta.keys())[:20]
        if not tables:
            raise ValueError(f"数据库 {db} 下没有可探查的数据表")
        if len(tables) > 30:
            raise ValueError("单次探查最多选择 30 张表，请分批执行")

        table_profiles = []
        for tbl in tables:
            if eng == "mysql":
                table_profiles.append(_profile_mysql_table(conn, db, tbl, all_tbl_meta.get(tbl) or {}))
            else:
                table_profiles.append(_profile_generic_table(conn, eng, db, tbl))

        relations = _discover_relations(conn, eng, db, table_profiles)
    finally:
        conn.close()

    issues, modeling_advice, quality_score = _classify_layers_and_diagnose(table_profiles, relations)
    elapsed_ms = int((time.time() - t0) * 1000)
    total_rows = sum(t["row_count"] for t in table_profiles)
    report_name = (payload.get("name") or "").strip() or f"{db} 库探查报告（{len(table_profiles)} 张表）"

    dim_summary = {d: 0 for d in _DQ_DIMENSIONS}
    for iss in issues:
        dim = iss.get("dimension")
        if dim in dim_summary:
            dim_summary[dim] += 1

    report_obj = {
        "name": report_name,
        "source_id": src.get("id"),
        "source_name": src.get("name") or eng.upper(),
        "engine": eng,
        "database_name": db,
        "table_count": len(table_profiles),
        "total_rows": total_rows,
        "relation_count": len(relations),
        "issue_count": len(issues),
        "quality_score": quality_score,
        "elapsed_ms": elapsed_ms,
        "tables": table_profiles,
        "relations": relations,
        "issues": issues,
        "modeling_advice": modeling_advice,
        "quality_dimensions": list(_DQ_DIMENSIONS),
        "issue_dimension_summary": dim_summary,
        "quality_rule_catalog": _QUALITY_RULE_CATALOG,
    }
    md_text = _render_markdown(report_obj)

    rid = insert("data_profile_report", {
        "name": report_name,
        "source_id": src.get("id"),
        "source_name": report_obj["source_name"],
        "engine": eng,
        "database_name": db,
        "table_count": len(table_profiles),
        "total_rows": total_rows,
        "relation_count": len(relations),
        "issue_count": len(issues),
        "quality_score": quality_score,
        "report_json": dumps(report_obj),
        "markdown_text": md_text,
        "elapsed_ms": elapsed_ms,
        "created_by": username,
    })
    if payload.get("with_ai"):
        try:
            return generate_ai_insight(rid, llm_config_id=payload.get("llm_config_id"))
        except Exception:
            pass
    return get_report(rid)


def list_reports(limit: int = 30) -> list[dict]:
    rows = query(
        "SELECT id, name, source_id, source_name, engine, database_name, table_count, total_rows, "
        "relation_count, issue_count, quality_score, elapsed_ms, created_by, create_time, "
        "ai_insight, agent_spec_yaml, agent_spec_json "
        "FROM data_profile_report ORDER BY id DESC LIMIT %s",
        (limit,),
    ) or []
    out = []
    for r in rows:
        d = row_to_dict(r)
        def _has(v):
            if isinstance(v, dict):
                return bool(v)
            return bool(str(v or "").strip())
        d["has_blueprint"] = _has(d.get("agent_spec_json")) or _has(d.get("agent_spec_yaml")) or _has(d.get("ai_insight"))
        d.pop("ai_insight", None)
        d.pop("agent_spec_yaml", None)
        d.pop("agent_spec_json", None)
        out.append(d)
    return out


def get_report(rid: int) -> dict | None:
    row = query("SELECT * FROM data_profile_report WHERE id=%s", (rid,), one=True)
    if not row:
        return None
    d = row_to_dict(row)
    raw = d.get("report_json")
    if isinstance(raw, dict):
        d["report"] = raw
    else:
        try:
            d["report"] = json.loads(raw or "{}")
        except Exception:
            d["report"] = {}
    d.pop("report_json", None)
    return d


def delete_report(rid: int):
    execute("DELETE FROM data_profile_report WHERE id=%s", (rid,))


def _build_fallback_spec_yaml(rpt: dict, enabled_domains: list[str]) -> str:
    """无可用 LLM 或调用失败时的规则兜底 pipeline_spec.yaml。"""
    db = rpt.get("database_name") or "source_db"
    domain = enabled_domains[0] if enabled_domains else "电商交易"
    advice = rpt.get("modeling_advice") or {}
    dims = advice.get("dim_tables") or []
    facts = advice.get("suggested_dws_grains") or []
    lines = [
        f"batch_name: {db}_auto_dw_batch",
        f"source_id: {rpt.get('source_id') or ''}",
        f"source_database: {db}",
        f"business_domain: {domain}",
        "target_engine: hive",
        "dim_tables:",
    ]
    for d in dims:
        t = d["table"]
        pk = (d.get("pk") or ["id"])[0]
        lines += [
            f"  - source_table: {t}",
            f"    ods_table: ods.ods_{t}",
            f"    dim_table: dim.dim_{t}",
            f"    pk_col: {pk}",
        ]
    lines.append("fact_and_dws_pipelines:")
    for f in facts:
        st = f["source_fact"]
        grain = ", ".join(f.get("grain") or ["dt"])
        measures = ", ".join(f.get("measures") or ["metric_value"])
        lines += [
            f"  - source_table: {st}",
            f"    ods_table: ods.ods_{st}",
            f"    dwd_table: dwd.dwd_{st}_detail",
            f"    dws_table: dws.{f['suggested_dws']}",
            f"    dws_grain: [{grain}]",
            f"    measures: [{measures}]",
            "    # DWS 为日+维键+核心度量汇总表；ADS/日切月切年切指标不在此规划",
        ]
    lines += [
        "dag:",
        f"  name: {db}_T1数仓自动化流水线",
        '  schedule_cron: "0 0 2 * * ?"',
        "  push_to_ds: true",
        "  enable_schedule_immediately: false",
    ]
    return "\n".join(lines)


def _extract_json_obj(text: str) -> dict | None:
    """从模型输出中提取首个 JSON 对象（对标智能问数，禁止当 SQL 用）。"""
    if not text:
        return None
    raw = text.strip()
    # 去掉 markdown 代码块
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", raw, flags=re.I)
    if fence:
        raw = fence.group(1).strip()
    if "===MODELING_JSON===" in raw:
        raw = raw.split("===MODELING_JSON===", 1)[-1].strip()
    m = re.search(r"\{[\s\S]*\}", raw)
    if not m:
        return None
    blob = m.group(0)
    try:
        obj = json.loads(blob)
        return obj if isinstance(obj, dict) else None
    except Exception:
        # 常见截断：尝试补齐末尾括号
        try:
            fixed = blob.rstrip().rstrip(",")
            # 粗略补齐
            open_curly = fixed.count("{") - fixed.count("}")
            open_br = fixed.count("[") - fixed.count("]")
            fixed = fixed + ("]" * max(0, open_br)) + ("}" * max(0, open_curly))
            obj = json.loads(fixed)
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None


def _profile_brief(rpt: dict) -> tuple[str, str, str]:
    tbl_brief = []
    for t in (rpt.get("tables") or []):
        cols_s = ", ".join(
            f"{c['name']}({c['type']}"
            + (",PK" if c.get("is_pk") else "")
            + (f",null={c['null_rate']}%" if c.get("null_rate") else "")
            + (f",neg={c['neg_count']}" if c.get("neg_count") else "")
            + (f",min={c['min']},max={c['max']}" if c.get("kind") == "numeric" and c.get("min") is not None else "")
            + (f",top={[x['value'] for x in c.get('top_values', [])[:3]]}" if c.get("top_values") else "")
            + ")"
            for c in (t.get("columns") or [])
        )
        tbl_brief.append(
            f"- {t['table_name']}（{t.get('comment') or '无注释'}，{t['row_count']}行，初判={t.get('recommended_layer')}）：{cols_s}"
        )
    rel_brief = [
        f"- {r['source_table']}.{r['source_col']} -> {r['target_table']}.{r['target_col']} "
        f"({r['relation_type']}, 匹配率={r.get('match_rate')}%, 孤儿={r.get('orphan_count', 0)})"
        for r in (rpt.get("relations") or [])
    ]
    iss_brief = [
        f"- [{i.get('severity')}/{i.get('dimension', '')}/{i.get('category')}] {i.get('target')}: {i.get('message')}"
        for i in (rpt.get("issues") or [])
    ]
    return "\n".join(tbl_brief), "\n".join(rel_brief) or "无", "\n".join(iss_brief) or "无"


def _merge_modeling_enrichment(baseline: dict, enrich: dict | None) -> dict:
    """将 LLM  enrichment 合并进规则基线；白名单字段，保证上游链路不被破坏。"""
    if not enrich or not isinstance(enrich, dict):
        out = dict(baseline or {})
        out["source"] = baseline.get("source") or "rule"
        return out

    plan = json.loads(dumps(baseline))  # deep copy via json
    layers = {L["code"]: L for L in (plan.get("layers") or []) if L.get("code")}

    def _items_by_id(code: str) -> dict:
        return {it.get("id"): it for it in (layers.get(code, {}).get("items") or []) if it.get("id")}

    # layer notes
    notes = enrich.get("layer_notes") or {}
    for code, note in notes.items():
        if code in layers and note:
            layers[code]["desc"] = f"{layers[code].get('desc') or ''}\n【AI】{note}".strip()

    # ODS enrichment：日增量业务时间（首次全量 + T+1）
    ods_map = _items_by_id("ODS")
    for row in enrich.get("ods") or []:
        it = ods_map.get(row.get("id"))
        if not it:
            continue
        incr = (row.get("biz_incr_time_field") or row.get("incremental_col") or "").strip()
        if incr:
            # 只接受画像时间列 / 已有 incremental 候选，拒绝把 PK 等非时间字段当增量列
            time_like = {
                f.get("name") for f in (it.get("fields") or [])
                if f.get("name") and (f.get("kind") == "time" or f.get("role") == "time")
            }
            if it.get("biz_incr_time_field"):
                time_like.add(it["biz_incr_time_field"])
            if not time_like or incr in time_like:
                # 若基线无时间列，仍允许 LLM 指定但必须像时间名
                from services.dw_blueprint import _BIZ_INCR_TIME_RE, _CREATE_TIME_RE
                if incr in time_like or _BIZ_INCR_TIME_RE.search(incr) or _CREATE_TIME_RE.search(incr):
                    it["biz_incr_time_field"] = incr
                    it["incremental_col"] = incr
                    it["sync_mode"] = "incremental"
        if row.get("action"):
            it["action"] = row["action"]
        if row.get("sync_mode") in ("incremental", "overwrite", "full"):
            mode = row["sync_mode"]
            it["sync_mode"] = "incremental" if mode in ("incremental",) else "overwrite"

    # DWD enrichment
    dwd_map = _items_by_id("DWD")
    for row in enrich.get("dwd") or []:
        it = dwd_map.get(row.get("id"))
        if not it:
            continue
        if row.get("business_domain"):
            it["business_domain"] = row["business_domain"]
        if row.get("action"):
            it["action"] = row["action"]
        if row.get("clean_rules"):
            it["clean_rules"] = list(row["clean_rules"])[:12]
            it["quality_notes"] = it["clean_rules"][:5]
        incr = (row.get("biz_incr_time_field") or row.get("incremental_col") or "").strip()
        if incr:
            allowed = set(it.get("time_cols") or []) | {f.get("name") for f in (it.get("fields") or []) if f.get("name")}
            if not allowed or incr in allowed:
                it["biz_incr_time_field"] = incr
                it["incremental_col"] = incr
                tcols = list(it.get("time_cols") or [])
                it["time_cols"] = [incr] + [c for c in tcols if c != incr]
        for fo in row.get("field_overrides") or []:
            fname = fo.get("name")
            for f in it.get("fields") or []:
                if f.get("name") == fname:
                    if fo.get("sync_advice"):
                        f["sync_advice"] = fo["sync_advice"]
                    if fo.get("sync"):
                        f["sync"] = fo["sync"]
                    if fo.get("null_strategy"):
                        f["null_strategy"] = fo["null_strategy"]

    # DIM enrichment（枚举字段必须落成 map_code + code_table，禁止只改文案仍 keep）
    dim_map = _items_by_id("DIM")
    for row in enrich.get("dim") or []:
        it = dim_map.get(row.get("id"))
        if not it:
            continue
        if row.get("action"):
            it["action"] = row["action"]
        if row.get("business_domain"):
            it["business_domain"] = row["business_domain"]
        for fo in row.get("field_overrides") or []:
            for f in it.get("fields") or []:
                if f.get("name") != fo.get("name"):
                    continue
                if fo.get("sync_advice"):
                    f["sync_advice"] = fo["sync_advice"]
                if fo.get("sync"):
                    f["sync"] = fo["sync"]
                if fo.get("null_strategy"):
                    f["null_strategy"] = fo["null_strategy"]
                if fo.get("code_table"):
                    f["code_table"] = fo["code_table"]
                    f["code_field"] = fo.get("code_field") or f"{f['name']}_code"
                    f["code_mode"] = "dict_map"
                    f["sync"] = "map_code"
                # 若模型只写了「码表」文案却忘了改 sync，强制落地
                advice = f.get("sync_advice") or ""
                if f.get("role") == "enum" or "码表" in advice:
                    f["sync"] = "map_code"
                    f["code_table"] = f.get("code_table") or fo.get("code_table") or f"dim.dict_{f['name']}"
                    f["code_field"] = f.get("code_field") or fo.get("code_field") or f"{f['name']}_code"
                    f["code_mode"] = "dict_map"
        # 合并/补齐 code_tables
        if row.get("code_tables"):
            exist = {ct.get("source_field"): ct for ct in (it.get("code_tables") or []) if isinstance(ct, dict)}
            for ct in row["code_tables"]:
                if isinstance(ct, dict) and ct.get("source_field"):
                    exist[ct["source_field"]] = {**(exist.get(ct["source_field"]) or {}), **ct}
            it["code_tables"] = list(exist.values())
        # 用字段 sync=map_code 回填 code_tables，保证展示完整
        mapped = {ct.get("source_field") for ct in (it.get("code_tables") or [])}
        for f in it.get("fields") or []:
            if f.get("sync") == "map_code" and f.get("name") not in mapped:
                it.setdefault("code_tables", []).append({
                    "source_field": f["name"],
                    "dict_table": f.get("code_table") or f"dim.dict_{f['name']}",
                    "code_field": f.get("code_field") or f"{f['name']}_code",
                    "unknown_code": -1,
                    "unknown_name": "未知",
                    "action": f.get("sync_advice") or f"映射统一码表",
                })

    # DWS enrichment：核心度量 + 维度来源判断；时间字段与上游 DWD 对齐
    dws_map = _items_by_id("DWS")
    for row in enrich.get("dws") or []:
        it = dws_map.get(row.get("id"))
        if not it:
            continue
        if row.get("action"):
            it["action"] = row["action"]
        incr = (row.get("biz_incr_time_field") or row.get("incremental_col") or "").strip()
        if not incr and isinstance(row.get("grain_time_field"), str):
            incr = row["grain_time_field"].strip()
        if incr:
            it["biz_incr_time_field"] = incr
            it["incremental_col"] = incr
            grain = it.get("grain") if isinstance(it.get("grain"), dict) else {}
            time_meta = dict(grain.get("time") or {})
            time_meta["field"] = incr
            time_meta["biz_incr_time_field"] = incr
            time_meta.setdefault("grain", "day")
            time_meta.setdefault("alias", "dt")
            grain["time"] = time_meta
            it["grain"] = grain
        cms = row.get("core_measures") or []
        valid_cm = []
        for m in cms:
            if not isinstance(m, dict):
                continue
            func = str(m.get("func") or "SUM").upper()
            if func not in ("SUM", "COUNT", "COUNT_DISTINCT", "AVG", "MAX", "MIN"):
                continue
            field = m.get("field")
            if not field:
                continue
            valid_cm.append({
                "alias": m.get("alias") or f"{func.lower()}_{field}",
                "func": func,
                "field": field,
                "priority": m.get("priority") if m.get("priority") in ("high", "medium", "low") else "medium",
                "value_reason": m.get("value_reason") or "AI 判定有业务价值",
            })
        if valid_cm:
            # 与规则基线并集，避免模型只返回少量度量时冲掉完整性
            merged_cm = []
            seen_cm = set()
            for m in valid_cm + list(it.get("core_measures") or []):
                if not isinstance(m, dict):
                    continue
                key = (str(m.get("func") or "").upper(), m.get("field"))
                if not key[1] or key in seen_cm:
                    continue
                seen_cm.add(key)
                merged_cm.append(m)
            # high 优先
            pri = {"high": 0, "medium": 1, "low": 2}
            merged_cm.sort(key=lambda x: pri.get(x.get("priority"), 9))
            it["core_measures"] = merged_cm[:12]
            it["measures"] = [m["field"] for m in merged_cm if m.get("func") not in ("COUNT", "COUNT_DISTINCT")][:8]
        dims = row.get("dimensions") or []
        if dims:
            norm_dims = []
            for d in dims:
                if not isinstance(d, dict) or not d.get("alias"):
                    continue
                alias = str(d.get("alias") or "")
                # 禁止把单据级事务 ID 当作 DWS 汇总维
                if _TX_ID_RE.match(alias) or alias.lower() in ("item_id", "order_item_id"):
                    continue
                src = d.get("source") if d.get("source") in ("dwd", "dim") else "dwd"
                norm_dims.append({
                    "alias": alias,
                    "source": src,
                    "field": d.get("field") or alias,
                    "from_table": d.get("from_table") or (it.get("source_dwd") if src == "dwd" else d.get("via_dim")),
                    "via_dim": d.get("via_dim"),
                    "join_on": d.get("join_on"),
                    "dim_attrs": d.get("dim_attrs") or [],
                    "note": d.get("note") or ("来自 DWD 维键" if src == "dwd" else "经 DIM 扩展"),
                })
            if norm_dims:
                grain = it.get("grain") if isinstance(it.get("grain"), dict) else {"time": {"field": "dt", "grain": "day", "alias": "dt"}}
                grain["dimensions"] = norm_dims
                grain["label"] = " + ".join(
                    ["dt"] + [d["alias"] for d in norm_dims if d["source"] == "dwd"]
                )
                it["grain"] = grain
                it["grain_keys"] = ["dt"] + [d["alias"] for d in norm_dims if d["source"] == "dwd"]

    plan["source"] = "llm+rule"
    # 贯通：同源事实表 ODS ← DWD.biz_incr_time → DWS.grain.time
    dwd_src_time = {}
    for it in (layers.get("DWD", {}) or {}).get("items") or []:
        bt = it.get("biz_incr_time_field") or it.get("incremental_col")
        if bt and it.get("source_table"):
            dwd_src_time[it["source_table"]] = bt
    for it in (layers.get("ODS", {}) or {}).get("items") or []:
        src = it.get("source_table")
        if src in dwd_src_time:
            bt = dwd_src_time[src]
            it["biz_incr_time_field"] = bt
            it["incremental_col"] = bt
            it["sync_mode"] = "incremental"
    for it in (layers.get("DWS", {}) or {}).get("items") or []:
        src = it.get("source_fact")
        bt = it.get("biz_incr_time_field") or dwd_src_time.get(src)
        if not bt:
            continue
        it["biz_incr_time_field"] = bt
        it["incremental_col"] = bt
        grain = it.get("grain") if isinstance(it.get("grain"), dict) else {}
        time_meta = dict(grain.get("time") or {})
        time_meta["field"] = bt
        time_meta["biz_incr_time_field"] = bt
        time_meta.setdefault("grain", "day")
        time_meta.setdefault("alias", "dt")
        grain["time"] = time_meta
        it["grain"] = grain

    plan["completeness"] = _modeling_completeness(
        layers.get("ODS", {}).get("items") or [],
        layers.get("DIM", {}).get("items") or [],
        layers.get("DWD", {}).get("items") or [],
        layers.get("DWS", {}).get("items") or [],
    )
    # 过滤 ADS（若旧数据残留）
    plan["layers"] = [L for L in (plan.get("layers") or []) if L.get("code") != "ADS"]
    return plan


def _llm_modeling_enrichment(rpt: dict, baseline: dict, cfg: dict) -> dict | None:
    """让 LLM 只输出建模 enrichment JSON（不写 SQL），对标智能问数 Query Plan 模式。"""
    tbl_brief, rel_brief, iss_brief = _profile_brief(rpt)
    # 压缩基线，只给 id / 关键字段名，避免超长
    compact = {"ods": [], "dwd": [], "dim": [], "dws": []}
    allowed_ids = {"ods": [], "dwd": [], "dim": [], "dws": []}
    tbl_time = {
        t.get("table_name"): list(t.get("time_columns") or [])
        for t in (rpt.get("tables") or [])
    }
    for L in baseline.get("layers") or []:
        code = L.get("code")
        if code not in compact:
            continue
        for it in L.get("items") or []:
            if code == "DWS":
                row = {
                    "id": it.get("id"),
                    "source_dwd": it.get("source_dwd"),
                    "source_fact": it.get("source_fact"),
                    "time": (it.get("grain") or {}).get("time") if isinstance(it.get("grain"), dict) else None,
                    "candidate_time_fields": tbl_time.get(it.get("source_fact")) or [],
                    "rule_biz_incr_time_field": it.get("biz_incr_time_field"),
                    "allowed_dim_fields": [
                        d.get("alias") for d in ((it.get("grain") or {}).get("dimensions") or [])
                        if isinstance(d, dict) and d.get("source") == "dwd"
                    ] or list(it.get("grain_keys") or []),
                    "candidate_measure_fields": [
                        c.get("name") for c in (next(
                            (t.get("columns") for t in (rpt.get("tables") or []) if t.get("table_name") == it.get("source_fact")),
                            [],
                        ) or [])
                        if c.get("kind") == "numeric"
                    ][:12],
                    "rule_core_measures": it.get("core_measures") or [],
                }
                compact["dws"].append(row)
                allowed_ids["dws"].append(it.get("id"))
            elif code == "ODS":
                compact["ods"].append({
                    "id": it.get("id"),
                    "source_table": it.get("source_table"),
                    "target_table": it.get("target_table"),
                    "candidate_time_fields": tbl_time.get(it.get("source_table")) or [],
                    "rule_biz_incr_time_field": it.get("biz_incr_time_field"),
                    "sync_mode": it.get("sync_mode"),
                })
                allowed_ids["ods"].append(it.get("id"))
            else:
                compact[code.lower()].append({
                    "id": it.get("id"),
                    "upstream": it.get("upstream"),
                    "target_table": it.get("target_table"),
                    "source_table": it.get("source_table"),
                    "fields": [f.get("name") for f in (it.get("fields") or [])][:40],
                    "time_cols": it.get("time_cols"),
                    "candidate_time_fields": tbl_time.get(it.get("source_table")) or it.get("time_cols") or [],
                    "rule_biz_incr_time_field": it.get("biz_incr_time_field"),
                    "measure_cols": it.get("measure_cols"),
                    "dim_keys": it.get("dim_keys"),
                })
                allowed_ids[code.lower()].append(it.get("id"))

    system_prompt = (
        "你是企业级数仓建模 enrichment 解析器（类似智能问数的 JSON Plan）。\n"
        "严禁输出 SQL、Markdown、解释文字。只能输出一个 JSON 对象。\n"
        "你的任务是 enrich 给定基线 id，禁止发明新表名/新 id。\n"
        "硬约束：\n"
        "1) ods/dwd/dim/dws 数组里每项必须带基线已有的 id；id 不在白名单则丢弃。\n"
        "2) 不要 ADS；不要 daily/monthly/yearly 指标壳。\n"
        "3) core_measures.func∈SUM,COUNT,COUNT_DISTINCT,AVG,MAX,MIN；field 必须来自 candidate_measure_fields 或规则已有 field。\n"
        "4) 每张 DWS 的 core_measures 尽量完整：COUNT单据 + 全部金额SUM + 数量SUM + 客户/门店/商品 COUNT_DISTINCT + value_reason。\n"
        "5) dimensions.source 只能是 dwd 或 dim；不要把 order_id/bill_id/item_id 当作汇总维。\n"
        "6) DIM/DWD 枚举字段必须 map_code，并给出 code_table 与 code_field；禁止 sync=keep 只写文案。\n"
        "7) 码表命名：gender/vip_level 等全局字段用 dim.dict_{field} 跨表共享；"
        "status/type 等易冲突字段必须按表隔离，如 dim.dict_erp_product_status 与 dim.dict_erp_store_status，禁止多表共用一个 dim.dict_status。\n"
        "8) 日增量业务时间 biz_incr_time_field：每张事实表必须从 candidate_time_fields 中选出唯一字段；"
        "优先订单日/支付日/交易日/业务日，其次 create_time；慎用 update_time；禁止编造字段名。"
        "同一 source_table 的 ODS/DWD/DWS 必须使用同一个 biz_incr_time_field（向下传递）。\n"
    )
    user_prompt = (
        f"数据库：{rpt.get('database_name')} 健康分 {rpt.get('quality_score')}/100\n"
        f"允许的 id 白名单：{dumps(allowed_ids)}\n\n"
        f"【表与字段画像】\n{tbl_brief}\n\n"
        f"【表间关联】\n{rel_brief}\n\n"
        f"【质量问题】\n{iss_brief}\n\n"
        f"【规则基线（只能按 id enrich）】\n{dumps(compact)}\n\n"
        "先输出标记行 ===MODELING_JSON=== ，然后输出 JSON：\n"
        '{"layer_notes":{"ODS":"一句话","DWD":"一句话","DIM":"一句话","DWS":"一句话"},'
        '"ods":[{"id":"必须是白名单id","biz_incr_time_field":"order_time","sync_mode":"incremental","action":"首次全量+T+1增量抽取"}],'
        '"dwd":[{"id":"必须是白名单id","biz_incr_time_field":"order_time","business_domain":"订单域","action":"从ODS清洗并保留业务时间...",'
        '"clean_rules":["负值拆分"],'
        '"field_overrides":[{"name":"pay_amount","sync":"clean","sync_advice":"...","null_strategy":"keep"}]}],'
        '"dim":[{"id":"必须是白名单id","action":"沉淀维表并映射码表",'
        '"field_overrides":[{"name":"gender","sync":"map_code","code_table":"dim.dict_gender","code_field":"gender_code","sync_advice":"映射统一性别码表"},'
        '{"name":"vip_level","sync":"map_code","code_table":"dim.dict_vip_level","code_field":"vip_level_code","sync_advice":"映射会员等级码表"}],'
        '"code_tables":[{"source_field":"gender","dict_table":"dim.dict_gender","code_field":"gender_code","unknown_code":-1,"unknown_name":"未知","action":"抽取去重枚举落码表"}]}],'
        '"dws":[{"id":"必须是白名单id","biz_incr_time_field":"order_time","grain_time_field":"order_time","action":"按业务日+门店汇总",'
        '"dimensions":[{"alias":"store_id","source":"dwd","field":"store_id","note":"DWD维键"},'
        '{"alias":"region_name","source":"dim","field":"region_name","via_dim":"dim.dim_erp_store","join_on":"store_id","dim_attrs":["region_name"],"note":"DIM扩展"}],'
        '"core_measures":[{"alias":"gmv","func":"SUM","field":"pay_amount","priority":"high","value_reason":"成交额"}]}]}'
    )
    raw = LLMService.chat_complete(
        [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        {**cfg, "temperature": 0.1, "max_tokens": max(int(cfg.get("max_tokens") or 0), 4096)},
        think=False,
    ) or ""
    obj = _extract_json_obj(raw)
    if not obj:
        return None
    # 过滤非法 id，避免胡编表污染
    for key in ("ods", "dwd", "dim", "dws"):
        allow = set(allowed_ids.get(key) or [])
        rows = obj.get(key) or []
        if isinstance(rows, list):
            obj[key] = [r for r in rows if isinstance(r, dict) and r.get("id") in allow]
    return obj


def generate_ai_insight(rid: int, llm_config_id=None) -> dict:
    """调用指定/默认 LLM：业务解读 + 建模 enrichment JSON（写入 report）+ pipeline_spec.yaml。"""
    rec = get_report(rid)
    if not rec:
        raise ValueError(f"探查报告 #{rid} 不存在")
    rpt = rec.get("report") or {}
    enabled_domains = [d["name"] for d in domain_service.list_domains(enabled_only=True)]
    baseline = rpt.get("modeling_advice") or {}
    # 旧报告无 v2 结构时现场重建
    if not baseline.get("version") or any(L.get("code") == "ADS" for L in (baseline.get("layers") or [])):
        issues = rpt.get("issues") or []
        tables = rpt.get("tables") or []
        relations = rpt.get("relations") or []
        dim_c = baseline.get("dim_tables") or [
            {"table": t["table_name"], "comment": t.get("comment"), "pk": t.get("primary_keys"), "referenced_by": t.get("referenced_by_count") or 0}
            for t in tables if t.get("recommended_layer") == "DIM"
        ]
        fact_c = baseline.get("fact_tables") or [
            {
                "table": t["table_name"],
                "comment": t.get("comment"),
                "time_cols": t.get("time_columns") or [],
                "measure_cols": t.get("measure_columns") or [],
                "dim_keys": [
                    r["source_col"] for r in relations if r.get("source_table") == t["table_name"]
                ],
            }
            for t in tables if t.get("recommended_layer") == "DWD"
        ]
        baseline = _build_modeling_plan(tables, relations, issues, dim_c, fact_c, source="rule")

    tbl_brief, rel_brief, iss_brief = _profile_brief(rpt)
    user_prompt = (
        f"数据库：{rpt.get('database_name')}（引擎 {rpt.get('engine')}，共 {rpt.get('table_count')} 张表，健康分 {rpt.get('quality_score')}/100）\n"
        f"系统已启用业务域清单（只能从中选择归属域）：{', '.join(enabled_domains)}\n\n"
        f"【表与字段画像】\n{tbl_brief}\n\n"
        f"【表间关联与完整性】\n{rel_brief}\n\n"
        f"【规则引擎已检出问题】\n{iss_brief}\n\n"
        "请你作为资深数仓架构师，严格按以下两段格式输出（不要多余客套）：\n"
        "第一段（Markdown）：\n"
        "1. **业务域归属判断**：给每张表归域。\n"
        "2. **质量风险与 ODS→DWD 清洗规则**。\n"
        "3. **分层建模要点**：强调下层来自上层（源→ODS→DWD/DIM→DWS）；DWS 按日+维键+核心度量汇总；"
        "说明维键来自 DWD 还是可 JOIN DIM 扩展；挑选有价值的核心度量及理由。不要规划 ADS，不要只给日/月/年空壳指标。\n"
        "4. **日增量业务时间**：为每张事实表明确选出唯一业务时间字段（订单日/支付日/交易日优先，create 次之，慎用 update），"
        "并说明该字段如何从 ODS 传到 DWD 再到 DWS 的日粒度与 T+1 增量加工。\n\n"
        "然后单独起一行输出分隔标记：\n"
        "===PIPELINE_SPEC_YAML===\n"
        "第二段（纯 YAML）：`pipeline_spec.yaml`，含 batch_name、source_database、dim_tables、"
        "fact_and_dws_pipelines（ods_table/dwd_table/dws_table/dws_grain/measures，无需 metrics 日/月/年）和 dag。"
    )

    cfg, _ = LLMService._resolve(llm_config_id, None, None)
    ai_insight = ""
    spec_yaml = ""
    modeling_advice = baseline
    llm_usable = bool(cfg) and (int(cfg.get("is_local_llm") or 0) or (cfg.get("api_key") or "").strip() or (cfg.get("base_url") or "").strip())
    if llm_usable:
        # 探查建模输出较长，抬高 token 上限避免截断导致 JSON/YAML 不完整
        run_cfg = {**cfg, "temperature": 0.2, "max_tokens": max(int(cfg.get("max_tokens") or 0), 4096)}
        try:
            raw = LLMService.chat_complete(
                [
                    {
                        "role": "system",
                        "content": "你是企业级数据中台数仓架构师，擅长 ODS/DWD/DIM/DWS 分层（无 ADS）与质量治理。",
                    },
                    {"role": "user", "content": user_prompt},
                ],
                run_cfg,
                think=False,
            ) or ""
            if "===PIPELINE_SPEC_YAML===" in raw:
                p1, p2 = raw.split("===PIPELINE_SPEC_YAML===", 1)
                ai_insight = p1.strip()
                spec_yaml = re.sub(r"^```(?:yaml|yml)?\s*|\s*```$", "", p2.strip(), flags=re.I)
            else:
                ai_insight = raw.strip()
                spec_yaml = _build_fallback_spec_yaml(rpt, enabled_domains)
        except Exception as e:
            ai_insight = (
                f"> 大模型调用失败（{e}），已自动降级为规则引擎生成的建模蓝图。\n\n"
                "请检查「系统管理 → LLM / 提示词」中的模型配置。"
            )
            spec_yaml = _build_fallback_spec_yaml(rpt, enabled_domains)

        try:
            enrich = _llm_modeling_enrichment(rpt, baseline, run_cfg)
            modeling_advice = _merge_modeling_enrichment(baseline, enrich)
            if not enrich:
                ai_insight = (ai_insight or "") + "\n\n> 建模 enrichment JSON 未解析成功，已保留规则基线并继续使用 YAML 蓝图。"
        except Exception as e:
            modeling_advice = _merge_modeling_enrichment(baseline, None)
            ai_insight = (ai_insight or "") + f"\n\n> 建模 JSON enrichment 失败（{e}），已保留规则基线计划。"
    else:
        ai_insight = (
            "> 当前未配置可用大模型，已自动基于规则探查结果生成标准建模蓝图。"
            "请在「系统管理 → LLM」配置模型后，于新建探查任务中选择模型并勾选 AI 增强。"
        )
        spec_yaml = _build_fallback_spec_yaml(rpt, enabled_domains)
        modeling_advice = baseline

    # 记录本次使用的模型，便于前端展示
    if cfg:
        modeling_advice = dict(modeling_advice or {})
        modeling_advice["llm_config_id"] = cfg.get("id")
        modeling_advice["llm_name"] = cfg.get("name") or cfg.get("model_name")

    # 回写 report_json，保证建模页读到 LLM 增强后的计划
    rpt2 = dict(rpt)
    rpt2["modeling_advice"] = modeling_advice
    md_text = _render_markdown(rpt2)
    # 同步落可执行蓝图 JSON（DataAgent / 数仓工厂入口）
    try:
        from services.dw_blueprint import build_executable_blueprint, enrich_blueprint_with_schema
        agent_bp = enrich_blueprint_with_schema(
            build_executable_blueprint(rpt2, target_engine="hive", target_database="dw_offline"),
            rpt2,
        )
        agent_spec_json = dumps(agent_bp)
    except Exception:
        agent_spec_json = None
    update(
        "data_profile_report",
        {
            "ai_insight": ai_insight,
            "agent_spec_yaml": spec_yaml,
            "agent_spec_json": agent_spec_json,
            "report_json": dumps(rpt2),
            "markdown_text": md_text,
        },
        "id=%s",
        (rid,),
    )
    return get_report(rid)
