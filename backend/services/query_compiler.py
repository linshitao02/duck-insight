# -*- coding: utf-8 -*-
"""受控 Query Plan JSON -> 多数据库方言 SQL 编译器（策略模式，支持白名单关系内的多表 JOIN）。

核心原则：LLM / 规则只输出结构化 Query Plan JSON，绝不输出可执行 SQL；
服务端校验表、字段、聚合、运算符、JOIN 关系后再按方言编译，最后统一交给 sql_guard 做 AST 校验。

Query Plan 示例（多表）：
{
  "table": "dwd_refund_record_rt",                      # 基表（FROM）
  "joins": [{"table": "dwd_order_item_rt", "type": "LEFT"}],   # 可省略，编译器会按关系白名单自动补全
  "select": [
    {"type": "dim", "table": "dwd_refund_record_rt", "field": "reason", "alias": "reason"},
    {"type": "dim", "table": "dwd_order_item_rt", "field": "channel", "alias": "channel"},
    {"type": "agg", "func": "COUNT", "field": "*", "alias": "metric_value"}
  ],
  "filters": [{"table": "dwd_order_item_rt", "field": "channel", "op": "=", "value": "直播"}],
  "time_range": {"field": "refund_time", "start": "2026-01-01", "end": "2026-12-31"},
  "order_by": [{"field": "metric_value", "direction": "DESC"}],
  "limit": 100, "chart": "bar", "title": "..."
}

JOIN 只允许使用 ask_table_relation 中启用的关系；表之间没有登记关系则直接拒绝。
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod

_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}:\d{2})?$")

ALLOWED_AGGS = {"COUNT", "COUNT_DISTINCT", "SUM", "AVG", "MAX", "MIN"}
ALLOWED_OPS = {"=", "!=", ">", ">=", "<", "<=", "IN", "LIKE", "IS_NULL", "IS_NOT_NULL"}
ALLOWED_GRANULARITIES = {"day", "month"}
ALLOWED_CHARTS = {"kpi", "line", "bar", "pie", "table"}
ALLOWED_JOIN_TYPES = {"LEFT", "INNER"}
MAX_TABLES_PER_QUERY = 4


class BaseSqlDialect(ABC):
    name: str = "base"
    sqlglot_dialect: str = "mysql"

    @abstractmethod
    def quote_ident(self, ident: str) -> str:
        ...

    def escape_str(self, val: str) -> str:
        return str(val).replace("\\", "\\\\").replace("'", "''")

    def format_literal(self, val) -> str:
        if isinstance(val, bool):
            return "1" if val else "0"
        if isinstance(val, (int, float)):
            return str(val)
        return f"'{self.escape_str(str(val))}'"

    @abstractmethod
    def date_trunc(self, col_expr: str, granularity: str) -> str:
        ...

    def format_agg(self, func: str, field_expr: str) -> str:
        f = func.upper()
        if f == "COUNT":
            return f"COUNT({field_expr})"
        if f == "COUNT_DISTINCT":
            return f"COUNT(DISTINCT {field_expr})"
        if f in ("SUM", "AVG"):
            return f"ROUND({f}({field_expr}), 2)"
        return f"{f}({field_expr})"

    def format_limit(self, limit: int) -> str:
        return f"LIMIT {int(limit)}"


class DorisDialect(BaseSqlDialect):
    name = "doris"
    sqlglot_dialect = "mysql"

    def quote_ident(self, ident: str) -> str:
        return f"`{ident}`"

    def date_trunc(self, col_expr: str, granularity: str) -> str:
        if granularity == "month":
            return f"DATE_FORMAT({col_expr}, '%Y-%m')"
        return f"DATE({col_expr})"


class MySqlDialect(DorisDialect):
    name = "mysql"
    sqlglot_dialect = "mysql"


class PostgresDialect(BaseSqlDialect):
    name = "postgres"
    sqlglot_dialect = "postgres"

    def quote_ident(self, ident: str) -> str:
        return f'"{ident}"'

    def escape_str(self, val: str) -> str:
        return str(val).replace("'", "''")

    def date_trunc(self, col_expr: str, granularity: str) -> str:
        if granularity == "month":
            return f"TO_CHAR({col_expr}, 'YYYY-MM')"
        return f"CAST({col_expr} AS DATE)"


class ClickHouseDialect(BaseSqlDialect):
    name = "clickhouse"
    sqlglot_dialect = "clickhouse"

    def quote_ident(self, ident: str) -> str:
        return f"`{ident}`"

    def date_trunc(self, col_expr: str, granularity: str) -> str:
        if granularity == "month":
            return f"formatDateTime({col_expr}, '%Y-%m')"
        return f"toDate({col_expr})"


class DuckDbDialect(PostgresDialect):
    name = "duckdb"
    sqlglot_dialect = "duckdb"

    def date_trunc(self, col_expr: str, granularity: str) -> str:
        if granularity == "month":
            return f"STRFTIME({col_expr}, '%Y-%m')"
        return f"CAST({col_expr} AS DATE)"


_DIALECT_REGISTRY: dict[str, BaseSqlDialect] = {
    "doris": DorisDialect(),
    "starrocks": DorisDialect(),
    "mysql": MySqlDialect(),
    "postgres": PostgresDialect(),
    "postgresql": PostgresDialect(),
    "clickhouse": ClickHouseDialect(),
    "duckdb": DuckDbDialect(),
}


def get_dialect(name: str | None) -> BaseSqlDialect:
    key = (name or "doris").strip().lower()
    return _DIALECT_REGISTRY.get(key, _DIALECT_REGISTRY["doris"])


def list_supported_dialects() -> list[str]:
    return ["doris", "mysql", "postgres", "clickhouse", "duckdb"]


def _check_ident(name: str, label: str) -> str:
    n = (name or "").strip()
    if not n or not _IDENT_RE.match(n):
        raise ValueError(f"非法{label}：{name}")
    return n


class _PlanError(Exception):
    pass


def _find_relation(relations: list[dict], a: str, b: str) -> dict | None:
    """在启用的关系中查找 a 与 b 之间的边（无向），优先返回第一条。"""
    for r in relations:
        if (r["left_table"] == a and r["right_table"] == b) or (r["left_table"] == b and r["right_table"] == a):
            return r
    return None


def compile_query_plan(
    plan: dict,
    tables: dict[str, dict],
    relations: list[dict] | None = None,
    dialect: str | None = None,
    max_rows: int = 1000,
) -> dict:
    """校验 Query Plan 并编译为目标方言的受控 SELECT。

    tables    : {表名: 表元数据}，必须是门禁后允许访问的表（候选表 + 关系邻居）。
    relations : 启用的关系白名单（ask_table_relation）。
    """
    try:
        if not isinstance(plan, dict):
            raise _PlanError("Query Plan 必须为 JSON 对象")
        if not tables:
            raise _PlanError("缺少可用的白名单表元数据")
        relations = [r for r in (relations or []) if int(r.get("enabled", 1) or 0)]

        base_name = _check_ident(plan.get("table") or next(iter(tables)), "表名")
        if base_name not in tables:
            raise _PlanError(f"表 `{base_name}` 不在本次允许的白名单候选表中")
        base_meta = tables[base_name]
        d = get_dialect(dialect or base_meta.get("datasource_type") or "doris")

        def enabled_cols(meta: dict) -> dict:
            return {c["name"]: c for c in (meta.get("columns") or []) if c.get("enabled", True) and c.get("name")}

        col_index = {name: enabled_cols(meta) for name, meta in tables.items()}

        # ---- 1. 计算 JOIN 计划（显式 joins + 字段引用自动补全，只允许关系白名单内的边）
        join_order: list[str] = [base_name]
        join_specs: list[dict] = []  # {table, type, on_left:(tbl,col), on_right:(tbl,col)}

        def ensure_joined(target: str, requested_type: str | None):
            if target in join_order:
                return
            if len(join_order) >= MAX_TABLES_PER_QUERY:
                raise _PlanError(f"单次问数最多关联 {MAX_TABLES_PER_QUERY} 张表")
            # 优先与基表相连，其次与已加入的表相连
            chosen = None
            for anchor in join_order:
                rel = _find_relation(relations, anchor, target)
                if rel:
                    chosen = (anchor, rel)
                    break
            if not chosen:
                raise _PlanError(f"表 `{target}` 与已选表之间没有启用的关联关系，已拒绝 JOIN")
            anchor, rel = chosen
            if rel["left_table"] == anchor:
                left = (anchor, rel["left_col"]); right = (target, rel["right_col"])
            else:
                left = (anchor, rel["right_col"]); right = (target, rel["left_col"])
            jt = (requested_type or rel.get("join_type") or "LEFT").strip().upper()
            if jt not in ALLOWED_JOIN_TYPES:
                raise _PlanError(f"不支持的 JOIN 类型：{jt}")
            join_order.append(target)
            join_specs.append({"table": target, "type": jt, "on_left": left, "on_right": right, "relation": rel})

        for j in (plan.get("joins") or []):
            if not isinstance(j, dict):
                continue
            jt_name = _check_ident(j.get("table") or "", "关联表名")
            if jt_name not in tables:
                raise _PlanError(f"关联表 `{jt_name}` 不在本次允许的白名单候选表中")
            ensure_joined(jt_name, j.get("type"))

        alias_of = {name: f"t{i}" for i, name in enumerate(join_order)}

        def col_ref(table_name: str | None, field: str, label: str) -> tuple[str, str]:
            tname = table_name or base_name
            if tname not in tables:
                raise _PlanError(f"{label}所属表 `{tname}` 不在候选表中")
            if tname not in alias_of:
                ensure_joined(tname, None)
                alias_of[tname] = f"t{join_order.index(tname)}"
            fname = _check_ident(field, label)
            if fname not in col_index[tname]:
                raise _PlanError(f"字段 `{fname}` 不在表 `{tname}` 的白名单列中")
            return alias_of[tname], fname

        def qcol(table_name: str | None, field: str, label: str) -> tuple[str, str]:
            a, f = col_ref(table_name, field, label)
            return f"{d.quote_ident(a)}.{d.quote_ident(f)}", f

        # ---- 2. SELECT 列
        select_items = plan.get("select") or []
        if not isinstance(select_items, list) or not select_items:
            raise _PlanError("Query Plan 缺少 select 字段定义")

        select_sqls, group_exprs, defined_aliases, dim_aliases, agg_aliases = [], [], set(), [], []
        for idx, item in enumerate(select_items):
            if not isinstance(item, dict):
                continue
            itype = (item.get("type") or "dim").strip().lower()
            field = (item.get("field") or "").strip()
            alias_raw = (item.get("alias") or "").strip()
            tname = item.get("table")

            if itype == "agg":
                func = (item.get("func") or "COUNT").strip().upper()
                if func not in ALLOWED_AGGS:
                    raise _PlanError(f"不支持的聚合函数：{func}")
                if field == "*":
                    if func != "COUNT":
                        raise _PlanError(f"聚合函数 {func} 不支持 '*'")
                    field_expr = "*"
                else:
                    field_expr, _ = qcol(tname, field, "聚合字段")
                alias = _check_ident(alias_raw or f"metric_{idx + 1}", "别名")
                select_sqls.append(f"{d.format_agg(func, field_expr)} AS {d.quote_ident(alias)}")
                defined_aliases.add(alias)
                agg_aliases.append(alias)

            elif itype == "date_trunc":
                col_expr, _ = qcol(tname, field, "时间维度字段")
                gran = (item.get("granularity") or "day").strip().lower()
                if gran not in ALLOWED_GRANULARITIES:
                    gran = "day"
                alias = _check_ident(alias_raw or "dt", "时间别名")
                expr_sql = d.date_trunc(col_expr, gran)
                select_sqls.append(f"{expr_sql} AS {d.quote_ident(alias)}")
                group_exprs.append(expr_sql)
                defined_aliases.add(alias)
                dim_aliases.append(alias)

            else:
                col_expr, fname = qcol(tname, field, "维度字段")
                alias = _check_ident(alias_raw or fname, "别名")
                if alias != fname:
                    select_sqls.append(f"{col_expr} AS {d.quote_ident(alias)}")
                else:
                    select_sqls.append(col_expr)
                group_exprs.append(col_expr)
                defined_aliases.add(alias)
                dim_aliases.append(alias)

        if not select_sqls:
            raise _PlanError("未能解析有效的 SELECT 列")

        # ---- 3. WHERE：时间范围（仅基表时间列）+ 过滤条件
        where_parts = []
        time_range = plan.get("time_range") or plan.get("time")
        if isinstance(time_range, dict):
            t_field = (time_range.get("field") or base_meta.get("time_col") or "").strip()
            start = (time_range.get("start") or "").strip()
            end = (time_range.get("end") or "").strip()
            if t_field and t_field in col_index[base_name]:
                t_q, _ = qcol(base_name, t_field, "时间字段")
                if start and _DATE_RE.match(start):
                    where_parts.append(f"{t_q} >= {d.format_literal(start if len(start) > 10 else start + ' 00:00:00')}")
                if end and _DATE_RE.match(end):
                    where_parts.append(f"{t_q} <= {d.format_literal(end if len(end) > 10 else end + ' 23:59:59')}")

        for flt in (plan.get("filters") or []):
            if not isinstance(flt, dict):
                continue
            col_q, _ = qcol(flt.get("table"), flt.get("field") or "", "过滤字段")
            op = (flt.get("op") or "=").strip().upper()
            if op not in ALLOWED_OPS:
                raise _PlanError(f"不支持的过滤操作符：{op}")
            val = flt.get("value")
            if op == "IS_NULL":
                where_parts.append(f"{col_q} IS NULL")
            elif op == "IS_NOT_NULL":
                where_parts.append(f"{col_q} IS NOT NULL")
            elif op == "IN":
                if not isinstance(val, list) or not val:
                    continue
                where_parts.append(f"{col_q} IN ({', '.join(d.format_literal(v) for v in val)})")
            elif op == "LIKE":
                if val is None:
                    continue
                where_parts.append(f"{col_q} LIKE {d.format_literal(str(val))}")
            else:
                if val is None:
                    continue
                where_parts.append(f"{col_q} {op} {d.format_literal(val)}")

        # ---- 4. FROM / JOIN 拼装
        from_sql = f"FROM {d.quote_ident(base_name)} AS {d.quote_ident(alias_of[base_name])}"
        join_sqls = []
        for spec in join_specs:
            la, lc = spec["on_left"]
            ra, rc = spec["on_right"]
            join_sqls.append(
                f"{spec['type']} JOIN {d.quote_ident(spec['table'])} AS {d.quote_ident(alias_of[spec['table']])} "
                f"ON {d.quote_ident(alias_of[la])}.{d.quote_ident(lc)} = {d.quote_ident(alias_of[ra])}.{d.quote_ident(rc)}"
            )

        sql = f"SELECT {', '.join(select_sqls)} {from_sql}"
        if join_sqls:
            sql += " " + " ".join(join_sqls)
        if where_parts:
            sql += " WHERE " + " AND ".join(where_parts)
        if agg_aliases and group_exprs:
            sql += " GROUP BY " + ", ".join(dict.fromkeys(group_exprs))

        # ---- 5. ORDER BY / LIMIT
        order_clauses = []
        raw_orders = plan.get("order_by") or []
        if isinstance(raw_orders, str) and raw_orders.strip():
            parts = raw_orders.strip().split()
            raw_orders = [{"field": parts[0], "direction": parts[1] if len(parts) > 1 else "DESC"}]
        if isinstance(raw_orders, list):
            for ob in raw_orders:
                if not isinstance(ob, dict):
                    continue
                of = _check_ident(ob.get("field") or "", "排序字段")
                if of not in defined_aliases:
                    continue
                odir = "ASC" if str(ob.get("direction") or "DESC").strip().upper() == "ASC" else "DESC"
                order_clauses.append(f"{d.quote_ident(of)} {odir}")
        if not order_clauses:
            if "dt" in dim_aliases:
                order_clauses.append(f"{d.quote_ident('dt')} ASC")
            elif agg_aliases:
                order_clauses.append(f"{d.quote_ident(agg_aliases[0])} DESC")
        if order_clauses:
            sql += " ORDER BY " + ", ".join(order_clauses)

        cap = min(max(int(plan.get("limit") or max_rows or 1000), 1), max(int(max_rows or 1000), 1))
        sql += " " + d.format_limit(cap)

        chart = (plan.get("chart") or "").strip().lower()
        if chart not in ALLOWED_CHARTS:
            if not dim_aliases:
                chart = "kpi"
            elif "dt" in dim_aliases:
                chart = "line"
            else:
                chart = "bar"

        scope_map = {name: tables[name].get("row_scope_col") or None for name in join_order}
        return {
            "ok": True,
            "sql": sql,
            "dialect": d.name,
            "sqlglot_dialect": d.sqlglot_dialect,
            "dim_aliases": dim_aliases,
            "agg_aliases": agg_aliases,
            "chart": chart,
            "tables_used": list(join_order),
            "scope_map": scope_map,
            "joins": [
                {"table": s["table"], "type": s["type"],
                 "on": f"{s['on_left'][0]}.{s['on_left'][1]} = {s['on_right'][0]}.{s['on_right'][1]}",
                 "relation_desc": s["relation"].get("description") or ""}
                for s in join_specs
            ],
            "normalized_plan": {
                "table": base_name,
                "joins": [{"table": s["table"], "type": s["type"]} for s in join_specs],
                "dialect": d.name,
                "select": select_items,
                "filters": plan.get("filters") or [],
                "time_range": time_range,
                "order_by": raw_orders,
                "limit": cap,
                "chart": chart,
                "title": plan.get("title") or f"{base_meta.get('display_name') or base_name} 探索分析",
            },
            "error": None,
        }
    except _PlanError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:  # 兜底：任何异常都不得输出 SQL
        return {"ok": False, "error": f"编译异常：{e}"}
