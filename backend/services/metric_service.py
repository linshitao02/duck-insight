# -*- coding: utf-8 -*-
"""指标口径目录、语义术语库、SQL 示例、问数权限策略与制度文档权限管理服务。

对齐 DataWorks（指标管理 / 原子-衍生-复合指标 / Doris 视图发布）
与 SQLBot（术语同义词 / SQL 训练示例 / 行列权限规则）。
"""
from __future__ import annotations

import json
import re
from datetime import datetime

import functools

from services import doris_service, hybrid_index, source_service
from utils.db import execute, insert, query, update
from utils.jsonx import dumps, loads, row_to_dict


def _invalidates(*collections: str):
    """写操作完成后使指定的混合索引集合失效，下次召回时惰性重建。"""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            finally:
                for c in collections:
                    hybrid_index.invalidate(c)
        return wrapper
    return deco

_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,48}$")

# 口径标签：通用多值标签，替代仅适用于电商订单的「退款口径」枚举（财务等域口径维度更多）
LEGACY_INCLUDES_REFUND_TAGS = {
    "net": "已扣除退款",
    "include": "含已退款原额",
    "only_refund": "仅退款",
    "exclude": "不含退款",
}
CALIBER_PRESETS = {
    "电商交易": ["已扣除退款", "含已退款原额", "仅退款", "不含退款", "含未支付"],
    "售后风控": ["仅退款", "含已退款原订单", "不含未支付"],
    "财务域": ["含税", "不含税", "权责发生制", "收付实现制", "已扣手续费", "已扣退款", "已入账"],
}


def normalize_caliber_tags(raw) -> list[str]:
    """把口径标签规范化为去重后的字符串列表（支持列表、JSON 数组字符串、逗号/顿号分隔文本）。"""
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
    for t in raw or []:
        v = str(t or "").strip()[:32]
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out[:10]


def caliber_text(m: dict) -> str:
    """口径标签拼成展示文本，供问数提示词与语义召回使用。"""
    tags = normalize_caliber_tags(m.get("caliber_tags"))
    if tags:
        return "、".join(tags)
    return (m.get("refund_label") or "").strip()


def migrate_caliber_tags():
    """幂等：为缺少 caliber_tags 的历史指标，由旧的 refund_label / includes_refund 生成口径标签。"""
    rows = query(
        "SELECT id, includes_refund, refund_label, caliber_tags FROM metric_definition "
        "WHERE caliber_tags IS NULL OR caliber_tags = ''"
    ) or []
    for r in rows:
        d = row_to_dict(r)
        tags = normalize_caliber_tags(d.get("refund_label"))
        if not tags:
            legacy = LEGACY_INCLUDES_REFUND_TAGS.get((d.get("includes_refund") or "").strip())
            tags = [legacy] if legacy else []
        update("metric_definition", {"caliber_tags": dumps(tags)}, "id=%s", (d["id"],))

# --------------------------------------------------------------------------- #
# 默认种子数据（8 个核心电商指标 + 术语 + SQL 示例 + 权限策略 + 制度文档权限）
# --------------------------------------------------------------------------- #
DEFAULT_METRICS = [
    {
        "code": "gmv_net",
        "name": "净 GMV",
        "domain": "电商交易",
        "metric_type": "atomic",
        "unit": "元",
        "agg_func": "SUM",
        "grain": "dt,store_id,category_id,channel",
        "includes_refund": "net",
        "refund_label": "已扣除退款",
        "formula_note": (
            "净 GMV = 支付 GMV - 退款金额（筛选 status IN ('paid','refunded')，"
            "按支付时间 pay_time 归属自然日）。用户仅说「GMV」「成交额」「销售额」且未注明含退款时，默认采用本指标。"
        ),
        "source_table": "dwd_order_item_rt",
        "view_name": "ads_metric_gmv_net",
        "view_sql": (
            "SELECT DATE(pay_time) AS dt, store_id, category_id, channel, "
            "ROUND(SUM(pay_amount) - SUM(refund_amount), 2) AS metric_value "
            "FROM dwd_order_item_rt "
            "WHERE status IN ('paid', 'refunded') AND pay_time IS NOT NULL "
            "GROUP BY DATE(pay_time), store_id, category_id, channel"
        ),
        "owner": "经营分析组",
        "is_sensitive": 0,
    },
    {
        "code": "gmv_pay",
        "name": "支付 GMV",
        "domain": "电商交易",
        "metric_type": "atomic",
        "unit": "元",
        "agg_func": "SUM",
        "grain": "dt,store_id,category_id,channel",
        "includes_refund": "include",
        "refund_label": "含已退款原支付额",
        "formula_note": (
            "支付 GMV = SUM(pay_amount)（筛选 status IN ('paid','refunded')，"
            "按支付时间 pay_time 统计）。包含已退款订单的原支付金额，不扣减退款，用于衡量前端毛成交规模。"
        ),
        "source_table": "dwd_order_item_rt",
        "view_name": "ads_metric_gmv_pay",
        "view_sql": (
            "SELECT DATE(pay_time) AS dt, store_id, category_id, channel, "
            "ROUND(SUM(pay_amount), 2) AS metric_value "
            "FROM dwd_order_item_rt "
            "WHERE status IN ('paid', 'refunded') AND pay_time IS NOT NULL "
            "GROUP BY DATE(pay_time), store_id, category_id, channel"
        ),
        "owner": "经营分析组",
        "is_sensitive": 0,
    },
    {
        "code": "refund_amount",
        "name": "退款金额",
        "domain": "售后风控",
        "metric_type": "atomic",
        "unit": "元",
        "agg_func": "SUM",
        "grain": "dt,store_id,category_id,channel",
        "includes_refund": "only_refund",
        "refund_label": "仅退款金额",
        "formula_note": (
            "退款金额 = SUM(refund_amount)（筛选 refund_amount > 0，"
            "按原订单支付日期 pay_time 归属，含部分退款与全额退款）。"
        ),
        "source_table": "dwd_order_item_rt",
        "view_name": "ads_metric_refund_amount",
        "view_sql": (
            "SELECT DATE(pay_time) AS dt, store_id, category_id, channel, "
            "ROUND(SUM(refund_amount), 2) AS metric_value "
            "FROM dwd_order_item_rt "
            "WHERE refund_amount > 0 AND pay_time IS NOT NULL "
            "GROUP BY DATE(pay_time), store_id, category_id, channel"
        ),
        "owner": "售后风控组",
        "is_sensitive": 0,
    },
    {
        "code": "order_cnt",
        "name": "支付订单数",
        "domain": "电商交易",
        "metric_type": "atomic",
        "unit": "单",
        "agg_func": "SUM",
        "grain": "dt,store_id,category_id,channel",
        "includes_refund": "include",
        "refund_label": "含已退款原订单，不含未支付",
        "formula_note": (
            "支付订单数 = COUNT(DISTINCT order_id)（筛选 status IN ('paid','refunded')，"
            "未支付及取消订单不计入；一单多商品明细只计一次）。"
        ),
        "source_table": "dwd_order_item_rt",
        "view_name": "ads_metric_order_cnt",
        "view_sql": (
            "SELECT DATE(pay_time) AS dt, store_id, category_id, channel, "
            "COUNT(DISTINCT order_id) AS metric_value "
            "FROM dwd_order_item_rt "
            "WHERE status IN ('paid', 'refunded') AND pay_time IS NOT NULL "
            "GROUP BY DATE(pay_time), store_id, category_id, channel"
        ),
        "owner": "经营分析组",
        "is_sensitive": 0,
    },
    {
        "code": "aov",
        "name": "客单价",
        "domain": "电商交易",
        "metric_type": "ratio",
        "unit": "元/单",
        "agg_func": "RATIO",
        "grain": "dt,store_id,category_id,channel",
        "includes_refund": "net",
        "refund_label": "同净 GMV（已扣退款）",
        "formula_note": (
            "客单价 = 净 GMV / 支付订单数（按加权口径 SUM(numerator)/NULLIF(SUM(denominator),0) 上卷，"
            "严禁对子维度客单价直接求平均；分母为 0 返回空）。"
        ),
        "source_table": "dwd_order_item_rt",
        "view_name": "ads_metric_aov",
        "view_sql": (
            "SELECT DATE(pay_time) AS dt, store_id, category_id, channel, "
            "ROUND(SUM(pay_amount) - SUM(refund_amount), 2) AS numerator, "
            "COUNT(DISTINCT order_id) AS denominator, "
            "ROUND((SUM(pay_amount) - SUM(refund_amount)) / NULLIF(COUNT(DISTINCT order_id), 0), 2) AS metric_value "
            "FROM dwd_order_item_rt "
            "WHERE status IN ('paid', 'refunded') AND pay_time IS NOT NULL "
            "GROUP BY DATE(pay_time), store_id, category_id, channel"
        ),
        "owner": "经营分析组",
        "is_sensitive": 0,
    },
    {
        "code": "refund_rate",
        "name": "退款率",
        "domain": "售后风控",
        "metric_type": "ratio",
        "unit": "%",
        "agg_func": "RATIO",
        "grain": "dt,store_id,category_id,channel",
        "includes_refund": "only_refund",
        "refund_label": "退款金额 / 支付 GMV",
        "formula_note": (
            "退款率 = 退款金额 / 支付 GMV * 100%（按加权口径 SUM(numerator)/NULLIF(SUM(denominator),0)*100 上卷）。"
            "依据 POL-001 制度，连续 3 日超过 15% 触发复盘预警，超过 25% 暂停投放。"
        ),
        "source_table": "dwd_order_item_rt",
        "view_name": "ads_metric_refund_rate",
        "view_sql": (
            "SELECT DATE(pay_time) AS dt, store_id, category_id, channel, "
            "ROUND(SUM(refund_amount), 2) AS numerator, "
            "ROUND(SUM(pay_amount), 2) AS denominator, "
            "ROUND(SUM(refund_amount) / NULLIF(SUM(pay_amount), 0) * 100, 2) AS metric_value "
            "FROM dwd_order_item_rt "
            "WHERE status IN ('paid', 'refunded') AND pay_time IS NOT NULL "
            "GROUP BY DATE(pay_time), store_id, category_id, channel"
        ),
        "owner": "售后风控组",
        "is_sensitive": 0,
    },
    {
        "code": "refund_order_cnt",
        "name": "退款订单数",
        "domain": "售后风控",
        "metric_type": "atomic",
        "unit": "单",
        "agg_func": "SUM",
        "grain": "dt,store_id,category_id,channel",
        "includes_refund": "only_refund",
        "refund_label": "仅含发生退款的订单",
        "formula_note": (
            "退款订单数 = COUNT(DISTINCT order_id)（筛选 refund_amount > 0，"
            "按原订单支付日期 pay_time 归属，统计产生实际退款金额的去重订单数）。"
        ),
        "source_table": "dwd_order_item_rt",
        "view_name": "ads_metric_refund_order_cnt",
        "view_sql": (
            "SELECT DATE(pay_time) AS dt, store_id, category_id, channel, "
            "COUNT(DISTINCT order_id) AS metric_value "
            "FROM dwd_order_item_rt "
            "WHERE refund_amount > 0 AND pay_time IS NOT NULL "
            "GROUP BY DATE(pay_time), store_id, category_id, channel"
        ),
        "owner": "售后风控组",
        "is_sensitive": 0,
    },
    {
        "code": "item_cnt",
        "name": "支付明细件数",
        "domain": "电商交易",
        "metric_type": "atomic",
        "unit": "件",
        "agg_func": "SUM",
        "grain": "dt,store_id,category_id,channel",
        "includes_refund": "include",
        "refund_label": "不含未支付，含已退款原明细",
        "formula_note": (
            "支付明细件数 = COUNT(order_item_id)（筛选 status IN ('paid','refunded')，"
            "统计已支付商品明细行数量，衡量商品动销规模）。"
        ),
        "source_table": "dwd_order_item_rt",
        "view_name": "ads_metric_item_cnt",
        "view_sql": (
            "SELECT DATE(pay_time) AS dt, store_id, category_id, channel, "
            "COUNT(order_item_id) AS metric_value "
            "FROM dwd_order_item_rt "
            "WHERE status IN ('paid', 'refunded') AND pay_time IS NOT NULL "
            "GROUP BY DATE(pay_time), store_id, category_id, channel"
        ),
        "owner": "经营分析组",
        "is_sensitive": 0,
    },
]

DEFAULT_TERMS = [
    ("GMV", "成交额,交易额,销售额,净销售额,净成交额", "gmv_net", "默认指净 GMV（已扣除退款）；若问题明确说“含退款/毛GMV/支付额”则改用 gmv_pay。"),
    ("支付GMV", "毛GMV,支付额,支付金额,毛成交额,流水,含退款GMV", "gmv_pay", "支付 GMV，包含已退款订单的原支付金额，不扣减退款。"),
    ("退款金额", "退款额,退货金额,退单金额,售后退款", "refund_amount", "发生退款的总金额，含部分退款与全额退款。"),
    ("订单数", "支付订单数,成交单量,单量,下单量,订单量", "order_cnt", "已支付有效订单去重数量，不含未支付与已取消。"),
    ("客单价", "平均订单金额,笔单价,人均消费,AOV", "aov", "净 GMV 除以支付订单数，多维度汇总时采用加权计算。"),
    ("退款率", "退货率,退单率,售后率", "refund_rate", "退款金额除以支付 GMV 的百分比。"),
    ("退款单量", "退款订单数,退单数,退款笔数", "refund_order_cnt", "发生退款的去重订单数。"),
    ("件数", "支付件数,动销件数,明细件数,销量件数", "item_cnt", "已支付订单明细行数。"),
    ("直播", "直播间,带货直播,抖音直播", None, "对应 channel = '直播' 维度过滤值。"),
    ("搜索", "搜索渠道,自然搜索,站内搜索", None, "对应 channel = '搜索' 维度过滤值。"),
    ("私域", "小程序,企微,社群,私域渠道", None, "对应 channel = '私域' 维度过滤值。"),
    ("活动页", "大促页,会场,活动渠道", None, "对应 channel = '活动页' 维度过滤值。"),
]

DEFAULT_EXAMPLES = [
    (
        "各渠道净 GMV 对比",
        "gmv_net",
        {"metric_code": "gmv_net", "dims": ["channel"], "chart": "bar"},
        "SELECT channel, ROUND(SUM(metric_value), 2) AS metric_value FROM ads_metric_gmv_net GROUP BY channel ORDER BY metric_value DESC LIMIT 1000",
        "按渠道维度对比净 GMV，适合柱状图",
    ),
    (
        "最近 30 天每日净 GMV 趋势",
        "gmv_net",
        {"metric_code": "gmv_net", "dims": ["dt"], "chart": "line"},
        "SELECT dt, ROUND(SUM(metric_value), 2) AS metric_value FROM ads_metric_gmv_net GROUP BY dt ORDER BY dt ASC LIMIT 1000",
        "按日趋势观察净 GMV 波动，适合折线图",
    ),
    (
        "各渠道退款率是多少",
        "refund_rate",
        {"metric_code": "refund_rate", "dims": ["channel"], "chart": "bar"},
        "SELECT channel, ROUND(SUM(numerator) / NULLIF(SUM(denominator), 0) * 100, 2) AS metric_value FROM ads_metric_refund_rate GROUP BY channel ORDER BY metric_value DESC LIMIT 1000",
        "复合比率指标按分子分母加权计算退款率（%）",
    ),
    (
        "各门店支付订单数排行",
        "order_cnt",
        {"metric_code": "order_cnt", "dims": ["store_id"], "chart": "bar"},
        "SELECT store_id, SUM(metric_value) AS metric_value FROM ads_metric_order_cnt GROUP BY store_id ORDER BY metric_value DESC LIMIT 1000",
        "按门店统计支付订单数，受行权限 store_id 过滤",
    ),
    (
        "直播渠道的支付 GMV（含退款）总额是多少",
        "gmv_pay",
        {"metric_code": "gmv_pay", "dims": [], "filters": [{"field": "channel", "op": "=", "value": "直播"}], "chart": "kpi"},
        "SELECT ROUND(SUM(metric_value), 2) AS metric_value FROM ads_metric_gmv_pay WHERE channel = '直播' LIMIT 1000",
        "明确询问含退款时选用 gmv_pay 并以 KPI 指标卡展示",
    ),
    (
        "各渠道客单价对比",
        "aov",
        {"metric_code": "aov", "dims": ["channel"], "chart": "bar"},
        "SELECT channel, ROUND(SUM(numerator) / NULLIF(SUM(denominator), 0), 2) AS metric_value FROM ads_metric_aov GROUP BY channel ORDER BY metric_value DESC LIMIT 1000",
        "客单价采用净 GMV / 支付订单数加权计算",
    ),
]

DEFAULT_DOC_PERMISSIONS = [
    {
        "doc_name": "policy_01_ecommerce_metrics_spec.md",
        "doc_code": "POL-001",
        "title": "电商核心经营指标口径规范（V2.1）",
        "category": "数据规范",
        "department": "数据中台与经营分析部",
        "access_level": "public",
        "allowed_roles": ["admin", "analyst", "user"],
        "version": "V2.1",
        "remark": "全员公开：GMV、净GMV、退款率、客单价、订单数口径规范",
    },
    {
        "doc_name": "policy_02_aftersales_refund_rules.md",
        "doc_code": "POL-002",
        "title": "电商售后退款与赔付管理制度（V1.4）",
        "category": "业务制度",
        "department": "客户体验与售后管理部",
        "access_level": "internal",
        "allowed_roles": ["admin", "analyst"],
        "version": "V1.4",
        "remark": "内部制度：仅管理员与业务分析师可查阅",
    },
    {
        "doc_name": "policy_03_data_security_access.md",
        "doc_code": "POL-003",
        "title": "数据中台权限与 SQL 安全管理规范（V1.2）",
        "category": "安全规范",
        "department": "数据安全与架构委员会",
        "access_level": "internal",
        "allowed_roles": ["admin", "analyst"],
        "version": "V1.2",
        "remark": "内部规范：严禁直连业务库、只读视图白名单、行级权限与审计",
    },
    {
        "doc_name": "policy_04_finance_settlement_confidential.md",
        "doc_code": "POL-004",
        "title": "财务对账与渠道返点机密协议（2026 绝密）",
        "category": "财务机密",
        "department": "财务管理中心",
        "access_level": "confidential",
        "allowed_roles": ["admin"],
        "version": "V1.0",
        "remark": "机密文档：仅 admin 管理员可检索与问答，普通员工与分析师严禁访问",
    },
]


# --------------------------------------------------------------------------- #
# 初始化种子数据
# --------------------------------------------------------------------------- #
def ensure_default_metrics_and_semantics():
    """幂等初始化 8 个指标、术语、SQL 示例、权限策略、演示账号及制度文档权限。"""
    from utils.auth import hash_password

    # 1. 演示账号：analyst（受限门店 1,2）与 viewer（无问数权限，仅公开制度）
    for uname, pwd, nick, role in [
        ("analyst", "analyst123", "华东分析师（门店1-2）", "analyst"),
        ("viewer", "viewer123", "普通访客（无问数权限）", "user"),
    ]:
        exists = query("SELECT id FROM sys_user WHERE username=%s", (uname,), one=True)
        if not exists:
            insert("sys_user", {
                "username": uname,
                "password": hash_password(pwd),
                "nickname": nick,
                "role": role,
                "status": 1,
            })

    # 2. 8 个核心指标（先迁移历史指标的口径标签，再补种子）
    migrate_caliber_tags()
    for m in DEFAULT_METRICS:
        row = query("SELECT id FROM metric_definition WHERE code=%s", (m["code"],), one=True)
        if not row:
            insert("metric_definition", {
                **m,
                "caliber_tags": dumps(normalize_caliber_tags(m.get("refund_label"))),
                "publish_status": "draft",
                "version": 1,
                "status": 1,
            })

    # 3. 术语同义词
    existing_terms = query("SELECT COUNT(*) AS c FROM semantic_term WHERE status=1", one=True)
    if not existing_terms or int(existing_terms.get("c") or 0) == 0:
        for term, synonyms, mcode, desc in DEFAULT_TERMS:
            insert("semantic_term", {
                "term": term,
                "synonyms": synonyms,
                "metric_code": mcode,
                "description": desc,
                "enabled": 1,
                "status": 1,
            })

    # 4. SQL 示例
    existing_ex = query("SELECT COUNT(*) AS c FROM semantic_sql_example WHERE status=1", one=True)
    if not existing_ex or int(existing_ex.get("c") or 0) == 0:
        for q, mcode, intent, sql_text, desc in DEFAULT_EXAMPLES:
            insert("semantic_sql_example", {
                "question": q,
                "metric_code": mcode,
                "intent_json": dumps(intent),
                "sql_text": sql_text,
                "description": desc,
                "enabled": 1,
                "status": 1,
            })

    # 5. 默认权限策略
    existing_pol = query("SELECT COUNT(*) AS c FROM ask_policy WHERE status=1", one=True)
    if not existing_pol or int(existing_pol.get("c") or 0) == 0:
        insert("ask_policy", {
            "user_id": None,
            "username": "*",
            "role": "admin",
            "scope_name": "管理员全量权限（全部门店 & 全部指标）",
            "store_ids_json": dumps(["*"]),
            "allowed_metrics_json": dumps(["*"]),
            "denied_columns_json": dumps([]),
            "max_rows": 5000,
            "enabled": 1,
            "status": 1,
        })
        analyst_user = query("SELECT id, username FROM sys_user WHERE username='analyst'", one=True)
        insert("ask_policy", {
            "user_id": analyst_user["id"] if analyst_user else None,
            "username": "analyst",
            "role": "analyst",
            "scope_name": "华东分析师权限（仅门店 1, 2）",
            "store_ids_json": dumps([1, 2]),
            "allowed_metrics_json": dumps(["gmv_net", "gmv_pay", "order_cnt", "aov", "refund_rate", "item_cnt"]),
            "denied_columns_json": dumps([]),
            "max_rows": 1000,
            "enabled": 1,
            "status": 1,
        })

    # 6. 制度文档权限元数据
    for dp in DEFAULT_DOC_PERMISSIONS:
        row = query("SELECT id FROM doc_permission WHERE doc_name=%s", (dp["doc_name"],), one=True)
        if not row:
            insert("doc_permission", {
                "doc_name": dp["doc_name"],
                "doc_code": dp["doc_code"],
                "title": dp["title"],
                "category": dp["category"],
                "department": dp["department"],
                "access_level": dp["access_level"],
                "allowed_roles_json": dumps(dp["allowed_roles"]),
                "version": dp["version"],
                "remark": dp["remark"],
                "status": 1,
            })


# --------------------------------------------------------------------------- #
# 指标目录 CRUD & 发布至 Doris 视图
# --------------------------------------------------------------------------- #
def _serialize_metric(row):
    if not row:
        return None
    d = row_to_dict(row)
    d["grain_list"] = [x.strip() for x in (d.get("grain") or "").split(",") if x.strip()]
    d["caliber_tags"] = normalize_caliber_tags(d.get("caliber_tags")) or normalize_caliber_tags(d.get("refund_label"))
    d["caliber_label"] = caliber_text(d)
    return d


def list_metrics(published_only=False, keyword=None, domain=None, freshness=None):
    sql = "SELECT * FROM metric_definition WHERE status=1"
    args = []
    if published_only:
        sql += " AND publish_status='published'"
    if domain:
        sql += " AND domain=%s"
        args.append(domain)
    if freshness in ("realtime", "offline"):
        if freshness == "realtime":
            sql += " AND (freshness IS NULL OR freshness='' OR freshness='realtime')"
        else:
            sql += " AND freshness='offline'"
    if keyword:
        sql += " AND (code LIKE %s OR name LIKE %s OR formula_note LIKE %s)"
        kw = f"%{keyword.strip()}%"
        args.extend([kw, kw, kw])
    sql += " ORDER BY id ASC"
    ds_map = {d["id"]: d for d in source_service.list_sources()}
    out = []
    for r in query(sql, tuple(args)):
        d = _serialize_metric(r)
        d["freshness"] = d.get("freshness") or "realtime"
        d["engine"] = d.get("engine") or "doris"
        d["materialize_type"] = d.get("materialize_type") or "view"
        d["schedule_cycle"] = d.get("schedule_cycle") or ("realtime" if d["freshness"] == "realtime" else "T+1")
        sid = d.get("source_id")
        d["source_name"] = ds_map[sid]["name"] if sid and sid in ds_map else ("内置 Apache Doris" if d["engine"] == "doris" else "-")
        out.append(d)
    return out


def get_metric(code):
    row = query("SELECT * FROM metric_definition WHERE code=%s AND status=1", (code,), one=True)
    if not row:
        return None
    d = _serialize_metric(row)
    d["freshness"] = d.get("freshness") or "realtime"
    d["engine"] = d.get("engine") or "doris"
    d["materialize_type"] = d.get("materialize_type") or "view"
    d["schedule_cycle"] = d.get("schedule_cycle") or ("realtime" if d["freshness"] == "realtime" else "T+1")
    if d.get("source_id"):
        ds = source_service.get_source(int(d["source_id"]), with_secret=False)
        d["source_name"] = ds["name"] if ds else f"数据源#{d['source_id']}"
    else:
        d["source_name"] = "内置 Apache Doris"
    return d


@_invalidates("metric")
def save_metric(payload, mid=None):
    code = (payload.get("code") or "").strip().lower()
    if not mid:
        if not _CODE_RE.match(code):
            raise ValueError("指标编码仅允许小写字母、数字和下划线，且以字母开头")
    name = (payload.get("name") or "").strip()
    if not name:
        raise ValueError("指标名称不能为空")
    formula_note = (payload.get("formula_note") or "").strip()
    if not formula_note:
        raise ValueError("口径说明不能为空")
    view_sql = (payload.get("view_sql") or "").strip().rstrip(";")
    if not view_sql or not view_sql.upper().lstrip().startswith(("SELECT", "WITH")):
        raise ValueError("指标 SQL 必须是以 SELECT 或 WITH 开头的查询语句")

    freshness = (payload.get("freshness") or "realtime").strip().lower()
    if freshness not in ("realtime", "offline"):
        freshness = "realtime"

    source_id = payload.get("source_id") or None
    engine = (payload.get("engine") or ("doris" if freshness == "realtime" else "hive")).strip().lower()
    database_name = (payload.get("database_name") or "").strip() or None
    if freshness == "offline" and source_id:
        src = source_service.get_source(int(source_id), with_secret=False)
        if not src:
            raise ValueError(f"绑定的离线数据源 #{source_id} 不存在")
        eng = (src.get("engine") or "hive").lower().strip()
        engine = "mysql" if eng == "mariadb" else eng
        if engine not in ("hive", "mysql", "doris"):
            raise ValueError(f"离线指标暂不支持 {engine} 数据源，请选择 Hive / MySQL / Doris")
        if not database_name:
            database_name = src.get("database_name") or ("default" if engine == "hive" else "")
    elif freshness == "realtime":
        engine = "doris"
        source_id = None
        database_name = doris_service.DORIS_DATABASE

    materialize_type = (payload.get("materialize_type") or "view").strip().lower()
    if materialize_type not in ("view", "table"):
        materialize_type = "view"
    if freshness == "realtime":
        materialize_type = "view"

    schedule_cycle = (payload.get("schedule_cycle") or ("realtime" if freshness == "realtime" else "T+1")).strip()

    default_prefix = "ads_metric_" if freshness == "realtime" else "ads_offline_metric_"
    view_name = (payload.get("view_name") or f"{default_prefix}{code}").strip().lower()
    if freshness == "realtime" and not view_name.startswith("ads_metric_"):
        raise ValueError("实时 Doris 指标视图名必须以 ads_metric_ 开头")
    if freshness == "offline" and not re.match(r"^[a-z][a-z0-9_]{2,63}$", view_name):
        raise ValueError("离线指标视图/表名仅允许小写字母、数字和下划线")

    # 口径标签：优先取新字段 caliber_tags，兼容旧前端仅传 refund_label 的情况
    raw_tags = payload.get("caliber_tags")
    if raw_tags is None:
        raw_tags = payload.get("refund_label")
    caliber_tags = normalize_caliber_tags(raw_tags)

    data = {
        "name": name,
        "domain": (payload.get("domain") or "电商交易").strip(),
        "metric_type": (payload.get("metric_type") or "atomic").strip(),
        "unit": (payload.get("unit") or "").strip(),
        "agg_func": "RATIO" if payload.get("metric_type") == "ratio" else "SUM",
        "grain": (payload.get("grain") or "dt,store_id,category_id,channel").strip(),
        "caliber_tags": dumps(caliber_tags),
        "refund_label": "、".join(caliber_tags)[:64],
        "formula_note": formula_note,
        "source_table": (payload.get("source_table") or ("dwd_order_item_rt" if freshness == "realtime" else "")).strip(),
        "view_name": view_name,
        "view_sql": view_sql,
        "owner": (payload.get("owner") or "数据中台").strip(),
        "freshness": freshness,
        "engine": engine,
        "source_id": int(source_id) if source_id else None,
        "database_name": database_name,
        "materialize_type": materialize_type,
        "schedule_cycle": schedule_cycle,
        "is_sensitive": int(bool(payload.get("is_sensitive"))),
    }
    if mid:
        update("metric_definition", data, "id=%s", (mid,))
        row = query("SELECT code FROM metric_definition WHERE id=%s", (mid,), one=True)
        return get_metric(row["code"]) if row else _serialize_metric(query("SELECT * FROM metric_definition WHERE id=%s", (mid,), one=True))

    exists = query("SELECT id FROM metric_definition WHERE code=%s", (code,), one=True)
    if exists:
        raise ValueError(f"指标编码 {code} 已存在")
    data["code"] = code
    data["publish_status"] = "draft"
    data["version"] = 1
    data["status"] = 1
    insert("metric_definition", data)
    return get_metric(code)


@_invalidates("metric")
def delete_metric(mid):
    update("metric_definition", {"status": 0}, "id=%s", (mid,))


def _publish_offline_metric(m: dict) -> tuple[int, str]:
    """将离线指标发布为 Hive 或 MySQL 视图/物化汇总表，并返回记录数与 DDL。"""
    import pymysql
    eng = (m.get("engine") or "hive").lower()
    sid = m.get("source_id")
    if not sid:
        raise ValueError("离线指标尚未绑定数据源，请先编辑绑定 Hive 或 MySQL 数据源")
    src = source_service.get_source(int(sid), with_secret=True)
    if not src:
        raise ValueError(f"数据源 #{sid} 不存在")
    db = (m.get("database_name") or src.get("database_name") or ("default" if eng == "hive" else "")).strip()
    vname = m["view_name"]
    vsql = (m["view_sql"] or "").strip().rstrip(";")
    mtype = (m.get("materialize_type") or "view").lower()
    qtarget = f"`{db}`.`{vname}`" if db else f"`{vname}`"

    if eng == "mysql":
        conn = pymysql.connect(
            host=src["host"], port=int(src.get("port") or 3306),
            user=src.get("username") or "root", password=src.get("password") or "",
            database=db or None, charset="utf8mb4", connect_timeout=10,
            cursorclass=pymysql.cursors.DictCursor,
        )
        try:
            with conn.cursor() as cur:
                if mtype == "table":
                    ddl = f"DROP TABLE IF EXISTS {qtarget}; CREATE TABLE {qtarget} AS {vsql}"
                    cur.execute(f"DROP VIEW IF EXISTS {qtarget}")
                    cur.execute(f"DROP TABLE IF EXISTS {qtarget}")
                    cur.execute(f"CREATE TABLE {qtarget} AS {vsql}")
                else:
                    ddl = f"CREATE OR REPLACE VIEW {qtarget} AS {vsql}"
                    cur.execute(f"DROP TABLE IF EXISTS {qtarget}")
                    cur.execute(ddl)
                conn.commit()
                cur.execute(f"SELECT COUNT(*) AS cnt FROM {qtarget}")
                cnt = int((cur.fetchone() or {}).get("cnt") or 0)
            return cnt, ddl
        finally:
            conn.close()

    # Hive
    from pyhive import hive as pyhive_mod
    conn = pyhive_mod.connect(
        host=src["host"], port=int(src.get("port") or 10000),
        username=src.get("username") or "hive", auth="NONE",
    )
    try:
        cur = conn.cursor()
        if db:
            cur.execute(f"USE `{db}`")
        if mtype == "table":
            ddl = f"DROP TABLE IF EXISTS {qtarget}; CREATE TABLE {qtarget} AS {vsql}"
            cur.execute(f"DROP VIEW IF EXISTS {qtarget}")
            cur.execute(f"DROP TABLE IF EXISTS {qtarget}")
            cur.execute(f"CREATE TABLE {qtarget} AS {vsql}")
        else:
            ddl = f"CREATE OR REPLACE VIEW {qtarget} AS {vsql}"
            cur.execute(f"DROP TABLE IF EXISTS {qtarget}")
            cur.execute(ddl)
        cur.execute(f"SELECT COUNT(*) FROM {qtarget}")
        row = cur.fetchone()
        cnt = int(row[0] or 0) if row else 0
        return cnt, ddl
    finally:
        conn.close()


@_invalidates("metric")
def publish_metric(code):
    """发布指标视图/汇总表（实时走 Doris，离线走绑定的 Hive/MySQL），并递增版本号。"""
    m = get_metric(code)
    if not m:
        raise ValueError(f"指标 {code} 不存在")
    view_name = m["view_name"]
    view_sql = (m["view_sql"] or "").strip().rstrip(";")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        if m.get("freshness") == "offline" and m.get("engine") in ("hive", "mysql"):
            cnt, ddl = _publish_offline_metric(m)
        else:
            ddl = f"CREATE OR REPLACE VIEW `{view_name}` AS {view_sql}"
            conn = doris_service._conn(timeout=8)
            try:
                with conn.cursor() as cur:
                    cur.execute(ddl)
                    cur.execute(f"SELECT COUNT(*) AS cnt FROM `{view_name}`")
                    row = cur.fetchone() or {}
                    cnt = int(row.get("cnt") or 0)
            finally:
                conn.close()

        new_ver = int(m.get("version") or 0) + (1 if m.get("publish_status") == "published" else 0)
        update("metric_definition", {
            "publish_status": "published",
            "version": max(new_ver, 1),
            "last_publish_time": now,
            "last_publish_error": None,
        }, "id=%s", (m["id"],))
        return {
            "metric": get_metric(code),
            "view_name": view_name,
            "row_count": cnt,
            "ddl": ddl,
        }
    except Exception as e:
        update("metric_definition", {
            "last_publish_error": str(e)[:1000],
        }, "id=%s", (m["id"],))
        raise RuntimeError(f"发布指标 {view_name} 失败: {e}")


def publish_all_metrics():
    """批量发布所有有效指标（实时 Doris + 离线 Hive/MySQL）。"""
    results = []
    for m in list_metrics():
        try:
            res = publish_metric(m["code"])
            results.append({"code": m["code"], "view_name": res["view_name"], "ok": True, "row_count": res["row_count"]})
        except Exception as e:
            results.append({"code": m["code"], "view_name": m["view_name"], "ok": False, "error": str(e)})
    return results


def _preview_offline_metric(m: dict) -> dict:
    import pymysql
    eng = (m.get("engine") or "hive").lower()
    sid = m.get("source_id")
    if not sid:
        raise ValueError("离线指标尚未绑定数据源")
    src = source_service.get_source(int(sid), with_secret=True)
    db = (m.get("database_name") or src.get("database_name") or ("default" if eng == "hive" else "")).strip()
    vname = m["view_name"]
    qtarget = f"`{db}`.`{vname}`" if db else f"`{vname}`"

    sample_rows: list[dict] = []
    rows_cnt = 0
    if eng == "mysql":
        conn = pymysql.connect(
            host=src["host"], port=int(src.get("port") or 3306),
            user=src.get("username") or "root", password=src.get("password") or "",
            database=db or None, charset="utf8mb4", connect_timeout=10,
            cursorclass=pymysql.cursors.DictCursor,
        )
        try:
            with conn.cursor() as cur:
                cur.execute(f"SELECT COUNT(*) AS cnt FROM {qtarget}")
                rows_cnt = int((cur.fetchone() or {}).get("cnt") or 0)
                cur.execute(f"SELECT * FROM {qtarget} LIMIT 20")
                sample_rows = [doris_service._safe_row(r) for r in (cur.fetchall() or [])]
        finally:
            conn.close()
    else:
        from pyhive import hive as pyhive_mod
        conn = pyhive_mod.connect(
            host=src["host"], port=int(src.get("port") or 10000),
            username=src.get("username") or "hive", auth="NONE",
        )
        try:
            cur = conn.cursor()
            if db:
                cur.execute(f"USE `{db}`")
            cur.execute(f"SELECT COUNT(*) FROM {qtarget}")
            r0 = cur.fetchone()
            rows_cnt = int(r0[0] or 0) if r0 else 0
            cur.execute(f"SELECT * FROM {qtarget} LIMIT 20")
            cols = [c[0].split(".")[-1] for c in (cur.description or [])]
            sample_rows = [doris_service._safe_row(dict(zip(cols, row))) for row in (cur.fetchall() or [])]
        finally:
            conn.close()

    # 计算汇总值与维度分布（兼容任意自定义列名）
    total_val = None
    if sample_rows and "metric_value" in sample_rows[0]:
        vals = [float(r["metric_value"]) for r in sample_rows if r.get("metric_value") is not None]
        if vals:
            total_val = round(sum(vals), 2)
    by_channel = []
    if sample_rows and "channel" in sample_rows[0] and "metric_value" in sample_rows[0]:
        agg = {}
        for r in sample_rows:
            k = str(r.get("channel") or "未知")
            agg[k] = agg.get(k, 0.0) + float(r.get("metric_value") or 0)
        by_channel = [{"channel": k, "value": round(v, 2)} for k, v in sorted(agg.items(), key=lambda x: -x[1])[:10]]
    dts = [str(r["dt"]) for r in sample_rows if r.get("dt")] if sample_rows else []
    summary = {
        "total_value": total_val,
        "min_dt": min(dts) if dts else None,
        "max_dt": max(dts) if dts else None,
        "rows_cnt": rows_cnt,
    }
    return {
        "metric": m,
        "summary": summary,
        "by_channel": by_channel,
        "sample_rows": sample_rows,
    }


_FORBIDDEN_SQL_RE = re.compile(
    r"\b(DROP|DELETE|UPDATE|INSERT|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|MERGE|REPLACE)\b",
    re.IGNORECASE,
)


def _static_check_metric_sql(sql: str, metric_type: str = "atomic") -> tuple[str, list[str]]:
    """静态校验指标 SELECT SQL，返回清洗后的 SQL 与规范提示列表；不合法直接抛 ValueError。"""
    cleaned = (sql or "").strip().rstrip(";").strip()
    if not cleaned:
        raise ValueError("指标 SELECT SQL 不能为空")
    if not re.match(r"^(SELECT|WITH)\b", cleaned, re.IGNORECASE):
        raise ValueError("指标 SQL 必须以 SELECT 或 WITH 开头")
    if ";" in cleaned:
        raise ValueError("指标 SQL 仅允许单条查询语句，请勿包含多条语句或多余分号")
    m_bad = _FORBIDDEN_SQL_RE.search(cleaned)
    if m_bad:
        raise ValueError(f"指标 SQL 仅允许只读查询，禁止包含 {m_bad.group(1).upper()} 语句")

    depth = 0
    in_sq = False
    i = 0
    while i < len(cleaned):
        ch = cleaned[i]
        if ch == "'" and (i == 0 or cleaned[i - 1] != "\\"):
            in_sq = not in_sq
        elif not in_sq:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth < 0:
                    raise ValueError("SQL 语法错误：存在多余的右括号 ')'")
        i += 1
    if in_sq:
        raise ValueError("SQL 语法错误：存在未闭合的单引号")
    if depth != 0:
        raise ValueError(f"SQL 语法错误：存在 {depth} 个未闭合的左括号 '('")

    warnings: list[str] = []
    lower = cleaned.lower()
    if metric_type == "ratio":
        if "numerator" not in lower or "denominator" not in lower:
            warnings.append("复合比率指标建议输出 numerator 和 denominator 两列，以便加权上卷汇总")
    else:
        if "metric_value" not in lower:
            warnings.append("汇总指标建议将主指标列命名为 AS metric_value，便于预览与问数统一识别")
    if not re.search(r"\bas\s+dt\b|\bdt\b", lower):
        warnings.append("建议输出时间列 AS dt（如日 yyyy-MM-dd / 月 yyyy-MM / 年 yyyy）")
    return cleaned, warnings


def _resolve_sql_engine(payload: dict) -> tuple[str, dict | None, str]:
    """解析 SQL 执行目标：(engine, source_dict_or_none, database_name)。"""
    freshness = (payload.get("freshness") or "realtime").strip().lower()
    if freshness == "offline":
        sid = payload.get("source_id")
        if not sid:
            raise ValueError("请先在上方选择离线数据源（Hive / MySQL）")
        src = source_service.get_source(int(sid), with_secret=True)
        if not src:
            raise ValueError(f"数据源 #{sid} 不存在")
        eng = (payload.get("engine") or src.get("engine") or "hive").strip().lower()
        if eng not in ("hive", "mysql"):
            eng = "mysql" if (src.get("engine") or "").lower() in ("mysql", "mariadb") else "hive"
        db = (payload.get("database_name") or src.get("database_name") or ("default" if eng == "hive" else "")).strip()
        return eng, src, db
    return "doris", None, (payload.get("database_name") or "").strip()


def validate_metric_sql(payload: dict) -> dict:
    """语法与执行计划校验（静态规范 + 引擎 EXPLAIN）。"""
    import time
    import pymysql

    t0 = time.time()
    cleaned, warnings = _static_check_metric_sql(
        payload.get("view_sql") or "",
        metric_type=(payload.get("metric_type") or "atomic").strip(),
    )
    eng, src, db = _resolve_sql_engine(payload)
    plan_lines: list[str] = []

    if eng == "doris":
        conn = doris_service._conn(timeout=10)
        try:
            with conn.cursor() as cur:
                cur.execute(f"EXPLAIN {cleaned}")
                rows = cur.fetchall() or []
                for r in rows[:12]:
                    plan_lines.append(" ".join(str(v) for v in (r.values() if isinstance(r, dict) else r)))
        finally:
            conn.close()
    elif eng == "mysql":
        conn = pymysql.connect(
            host=src["host"], port=int(src.get("port") or 3306),
            user=src.get("username") or "root", password=src.get("password") or "",
            database=db or None, charset="utf8mb4", connect_timeout=10,
            cursorclass=pymysql.cursors.DictCursor,
        )
        try:
            with conn.cursor() as cur:
                cur.execute(f"EXPLAIN {cleaned}")
                rows = cur.fetchall() or []
                for r in rows[:10]:
                    plan_lines.append(f"table={r.get('table')} type={r.get('type')} rows={r.get('rows')}")
        finally:
            conn.close()
    else:
        from pyhive import hive as pyhive_mod
        conn = pyhive_mod.connect(
            host=src["host"], port=int(src.get("port") or 10000),
            username=src.get("username") or "hive", auth="NONE",
        )
        try:
            cur = conn.cursor()
            if db:
                cur.execute(f"USE `{db}`")
            cur.execute(f"EXPLAIN {cleaned}")
            rows = cur.fetchall() or []
            for r in rows[:12]:
                plan_lines.append(str(r[0]) if r else "")
        finally:
            conn.close()

    return {
        "ok": True,
        "engine": eng,
        "database_name": db,
        "elapsed_ms": int((time.time() - t0) * 1000),
        "warnings": warnings,
        "plan_preview": plan_lines,
        "message": f"{eng.upper()} EXPLAIN 语法与表字段校验通过",
    }


def dry_run_metric_sql(payload: dict) -> dict:
    """直接试跑指标 SELECT SQL（无需先保存或发布），返回前 N 行结果。"""
    import time
    import pymysql

    t0 = time.time()
    cleaned, warnings = _static_check_metric_sql(
        payload.get("view_sql") or "",
        metric_type=(payload.get("metric_type") or "atomic").strip(),
    )
    eng, src, db = _resolve_sql_engine(payload)
    try:
        limit = max(1, min(50, int(payload.get("limit") or 10)))
    except Exception:
        limit = 10

    wrapped_sql = f"SELECT * FROM (\n{cleaned}\n) t_metric_dry_run LIMIT {limit}"
    columns: list[str] = []
    sample_rows: list[dict] = []

    if eng == "doris":
        conn = doris_service._conn(timeout=20)
        try:
            with conn.cursor() as cur:
                cur.execute(wrapped_sql)
                rows = cur.fetchall() or []
                if cur.description:
                    columns = [c[0] for c in cur.description]
                sample_rows = [doris_service._safe_row(r) for r in rows]
        finally:
            conn.close()
    elif eng == "mysql":
        conn = pymysql.connect(
            host=src["host"], port=int(src.get("port") or 3306),
            user=src.get("username") or "root", password=src.get("password") or "",
            database=db or None, charset="utf8mb4", connect_timeout=15,
            cursorclass=pymysql.cursors.DictCursor,
        )
        try:
            with conn.cursor() as cur:
                cur.execute(wrapped_sql)
                rows = cur.fetchall() or []
                if cur.description:
                    columns = [c[0] for c in cur.description]
                sample_rows = [doris_service._safe_row(r) for r in rows]
        finally:
            conn.close()
    else:
        from pyhive import hive as pyhive_mod
        conn = pyhive_mod.connect(
            host=src["host"], port=int(src.get("port") or 10000),
            username=src.get("username") or "hive", auth="NONE",
        )
        try:
            cur = conn.cursor()
            if db:
                cur.execute(f"USE `{db}`")
            cur.execute(wrapped_sql)
            columns = [c[0].split(".")[-1] for c in (cur.description or [])]
            sample_rows = [doris_service._safe_row(dict(zip(columns, row))) for row in (cur.fetchall() or [])]
        finally:
            conn.close()

    return {
        "ok": True,
        "engine": eng,
        "database_name": db,
        "elapsed_ms": int((time.time() - t0) * 1000),
        "columns": columns,
        "rows": sample_rows,
        "row_count": len(sample_rows),
        "warnings": warnings,
    }


def preview_metric(code):
    """查询指标视图/表最新汇总值与样例数据（兼容实时 Doris 与离线 Hive/MySQL）。"""
    m = get_metric(code)
    if not m:
        raise ValueError(f"指标 {code} 不存在")
    if m.get("freshness") == "offline" and m.get("engine") in ("hive", "mysql"):
        return _preview_offline_metric(m)

    view_name = m["view_name"]
    is_ratio = m.get("metric_type") == "ratio"
    if is_ratio:
        mul = " * 100" if m.get("unit") == "%" else ""
        agg_expr = f"ROUND(SUM(numerator) / NULLIF(SUM(denominator), 0){mul}, 2)"
    else:
        agg_expr = "ROUND(SUM(metric_value), 2)"

    conn = doris_service._conn(timeout=8)
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT {agg_expr} AS total_value, MIN(dt) AS min_dt, MAX(dt) AS max_dt, COUNT(*) AS rows_cnt FROM `{view_name}`")
            summary = doris_service._safe_row(cur.fetchone() or {})
            cur.execute(f"SELECT channel, {agg_expr} AS value FROM `{view_name}` GROUP BY channel ORDER BY value DESC LIMIT 10")
            by_channel = [doris_service._safe_row(r) for r in (cur.fetchall() or [])]
            cur.execute(f"SELECT * FROM `{view_name}` ORDER BY dt DESC LIMIT 20")
            sample_rows = [doris_service._safe_row(r) for r in (cur.fetchall() or [])]
    finally:
        conn.close()
    return {
        "metric": m,
        "summary": summary,
        "by_channel": by_channel,
        "sample_rows": sample_rows,
    }


# --------------------------------------------------------------------------- #
# 术语同义词 CRUD
# --------------------------------------------------------------------------- #
def list_terms(enabled_only=False):
    sql = "SELECT * FROM semantic_term WHERE status=1"
    if enabled_only:
        sql += " AND enabled=1"
    sql += " ORDER BY id ASC"
    return [row_to_dict(r) for r in query(sql)]


@_invalidates("term", "metric")
def save_term(payload, tid=None):
    term = (payload.get("term") or "").strip()
    if not term:
        raise ValueError("术语名称不能为空")
    data = {
        "term": term,
        "synonyms": (payload.get("synonyms") or "").strip(),
        "metric_code": (payload.get("metric_code") or "").strip() or None,
        "description": (payload.get("description") or "").strip(),
        "enabled": int(payload.get("enabled", 1)),
    }
    if tid:
        update("semantic_term", data, "id=%s", (tid,))
        return row_to_dict(query("SELECT * FROM semantic_term WHERE id=%s", (tid,), one=True))
    data["status"] = 1
    nid = insert("semantic_term", data)
    return row_to_dict(query("SELECT * FROM semantic_term WHERE id=%s", (nid,), one=True))


@_invalidates("term", "metric")
def delete_term(tid):
    update("semantic_term", {"status": 0}, "id=%s", (tid,))


# --------------------------------------------------------------------------- #
# SQL 示例 CRUD
# --------------------------------------------------------------------------- #
def list_examples(enabled_only=False):
    sql = "SELECT * FROM semantic_sql_example WHERE status=1"
    if enabled_only:
        sql += " AND enabled=1"
    sql += " ORDER BY id ASC"
    rows = []
    for r in query(sql):
        d = row_to_dict(r)
        d["intent"] = loads(d.get("intent_json"), {})
        rows.append(d)
    return rows


@_invalidates("example")
def save_example(payload, eid=None):
    question = (payload.get("question") or "").strip()
    mcode = (payload.get("metric_code") or "").strip()
    sql_text = (payload.get("sql_text") or "").strip()
    if not question or not mcode or not sql_text:
        raise ValueError("示例问题、指标编码和参考 SQL 不能为空")
    intent = payload.get("intent")
    if isinstance(intent, str):
        try:
            intent = json.loads(intent)
        except Exception:
            intent = {}
    data = {
        "question": question,
        "metric_code": mcode,
        "intent_json": dumps(intent or {}),
        "sql_text": sql_text,
        "description": (payload.get("description") or "").strip(),
        "enabled": int(payload.get("enabled", 1)),
    }
    if eid:
        update("semantic_sql_example", data, "id=%s", (eid,))
        return row_to_dict(query("SELECT * FROM semantic_sql_example WHERE id=%s", (eid,), one=True))
    data["status"] = 1
    nid = insert("semantic_sql_example", data)
    return row_to_dict(query("SELECT * FROM semantic_sql_example WHERE id=%s", (nid,), one=True))


@_invalidates("example")
def delete_example(eid):
    update("semantic_sql_example", {"status": 0}, "id=%s", (eid,))


# --------------------------------------------------------------------------- #
# 权限策略 CRUD & 当前用户策略解析
# --------------------------------------------------------------------------- #
def _serialize_policy(row):
    if not row:
        return None
    d = row_to_dict(row)
    d["store_ids"] = loads(d.get("store_ids_json"), [])
    d["allowed_metrics"] = loads(d.get("allowed_metrics_json"), [])
    d["denied_columns"] = loads(d.get("denied_columns_json"), [])
    return d


def list_policies():
    rows = query("SELECT * FROM ask_policy WHERE status=1 ORDER BY id ASC")
    return [_serialize_policy(r) for r in rows]


def save_policy(payload, pid=None):
    store_ids = payload.get("store_ids")
    if isinstance(store_ids, str):
        s = store_ids.strip()
        store_ids = ["*"] if s == "*" else [int(x.strip()) for x in s.split(",") if x.strip().isdigit()]
    allowed_metrics = payload.get("allowed_metrics")
    if isinstance(allowed_metrics, str):
        s = allowed_metrics.strip()
        allowed_metrics = ["*"] if s == "*" else [x.strip() for x in s.split(",") if x.strip()]
    denied_columns = payload.get("denied_columns") or []
    if isinstance(denied_columns, str):
        denied_columns = [x.strip() for x in denied_columns.split(",") if x.strip()]

    uid = payload.get("user_id")
    username = (payload.get("username") or "").strip() or None
    if uid:
        u = query("SELECT id, username, role FROM sys_user WHERE id=%s", (uid,), one=True)
        if u:
            username = u["username"]

    data = {
        "user_id": int(uid) if uid else None,
        "username": username,
        "role": (payload.get("role") or "").strip() or None,
        "scope_name": (payload.get("scope_name") or "自定义权限策略").strip(),
        "store_ids_json": dumps(store_ids if store_ids is not None else []),
        "allowed_metrics_json": dumps(allowed_metrics if allowed_metrics is not None else ["*"]),
        "denied_columns_json": dumps(denied_columns),
        "max_rows": min(max(int(payload.get("max_rows") or 1000), 1), 5000),
        "enabled": int(payload.get("enabled", 1)),
    }
    if pid:
        update("ask_policy", data, "id=%s", (pid,))
        return _serialize_policy(query("SELECT * FROM ask_policy WHERE id=%s", (pid,), one=True))
    data["status"] = 1
    nid = insert("ask_policy", data)
    return _serialize_policy(query("SELECT * FROM ask_policy WHERE id=%s", (nid,), one=True))


def delete_policy(pid):
    update("ask_policy", {"status": 0}, "id=%s", (pid,))


def resolve_user_policy(user: dict | None) -> dict | None:
    """严格在服务端按当前登录用户解析问数权限策略（优先匹配 user_id，其次匹配 role）。"""
    if not user:
        return None
    uid = user.get("id")
    role = (user.get("role") or "").strip().lower()

    row = None
    if uid is not None:
        row = query(
            "SELECT * FROM ask_policy WHERE status=1 AND enabled=1 AND user_id=%s ORDER BY id DESC LIMIT 1",
            (uid,),
            one=True,
        )
    if not row and role:
        row = query(
            "SELECT * FROM ask_policy WHERE status=1 AND enabled=1 AND user_id IS NULL AND role=%s ORDER BY id DESC LIMIT 1",
            (role,),
            one=True,
        )
    if not row:
        return None
    pol = _serialize_policy(row)
    # 标准化 store_ids：None 表示全部门店，list[int] 表示受限门店
    raw_stores = pol.get("store_ids") or []
    if "*" in raw_stores:
        pol["store_ids_scope"] = None
        pol["all_stores"] = True
    else:
        pol["store_ids_scope"] = [int(x) for x in raw_stores if str(x).isdigit()]
        pol["all_stores"] = False
    raw_metrics = pol.get("allowed_metrics") or []
    pol["all_metrics"] = "*" in raw_metrics
    return pol


# --------------------------------------------------------------------------- #
# 制度文档权限元数据（供 RAG 知识库与制度问答调用）
# --------------------------------------------------------------------------- #
def _serialize_doc_perm(row):
    if not row:
        return None
    d = row_to_dict(row)
    d["allowed_roles"] = loads(d.get("allowed_roles_json"), ["admin", "analyst", "user"])
    return d


def list_doc_permissions() -> dict[str, dict]:
    rows = query("SELECT * FROM doc_permission WHERE status=1 ORDER BY id ASC")
    return {r["doc_name"]: _serialize_doc_perm(r) for r in rows}


def get_doc_permission(doc_name: str) -> dict:
    row = query("SELECT * FROM doc_permission WHERE doc_name=%s AND status=1", (doc_name,), one=True)
    if row:
        return _serialize_doc_perm(row)
    # 未登记的旧文档默认公开（例如历史电力知识库文档）
    return {
        "doc_name": doc_name,
        "doc_code": "",
        "title": doc_name,
        "category": "参考知识",
        "department": "公共知识库",
        "access_level": "public",
        "allowed_roles": ["admin", "analyst", "user"],
        "version": "V1.0",
        "remark": "",
    }


def save_doc_permission(doc_name: str, payload: dict) -> dict:
    doc_name = (doc_name or "").strip()
    if not doc_name:
        raise ValueError("文档名不能为空")
    access_level = (payload.get("access_level") or "public").strip().lower()
    if access_level not in ("public", "internal", "confidential"):
        raise ValueError("密级仅支持 public / internal / confidential")
    roles = payload.get("allowed_roles")
    if not roles:
        if access_level == "confidential":
            roles = ["admin"]
        elif access_level == "internal":
            roles = ["admin", "analyst"]
        else:
            roles = ["admin", "analyst", "user"]
    data = {
        "doc_code": (payload.get("doc_code") or "").strip(),
        "title": (payload.get("title") or doc_name).strip(),
        "category": (payload.get("category") or "业务制度").strip(),
        "department": (payload.get("department") or "数据中台").strip(),
        "access_level": access_level,
        "allowed_roles_json": dumps(roles),
        "version": (payload.get("version") or "V1.0").strip(),
        "remark": (payload.get("remark") or "").strip(),
        "status": 1,
    }
    row = query("SELECT id FROM doc_permission WHERE doc_name=%s", (doc_name,), one=True)
    if row:
        update("doc_permission", data, "id=%s", (row["id"],))
    else:
        data["doc_name"] = doc_name
        insert("doc_permission", data)
    return get_doc_permission(doc_name)


def can_user_access_doc(doc_name: str, user: dict | None) -> bool:
    """判断用户是否有权访问某篇制度文档。"""
    perm = get_doc_permission(doc_name)
    role = ((user or {}).get("role") or "user").strip().lower()
    if role == "admin":
        return True
    allowed = [str(r).lower() for r in (perm.get("allowed_roles") or [])]
    if perm.get("access_level") == "confidential" and role != "admin":
        return False
    return role in allowed
