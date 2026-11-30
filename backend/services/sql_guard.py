# -*- coding: utf-8 -*-
"""受控 SQL 守卫（基于 sqlglot AST 解析与校验）。

对齐 SQLBot 的 7 步安全顺序：
1. 仅允许单条 SELECT 语句，拒绝任何写操作 / DDL / 多语句 / 危险函数。
2. 通过语法树提取真实物理表名（排除 CTE 别名），提不出表名直接拒绝。
3. 所有物理表名必须严格落在本次允许的指标视图白名单内。
4. 强制校验/注入行级门店权限（store_id IN (...)），防止 OR 绕过。
5. 强制 LIMIT 上限（默认 1000，最大 5000）。
"""
from __future__ import annotations

import re
import sqlglot
from sqlglot import exp

DEFAULT_LIMIT = 1000
MAX_LIMIT = 5000

_FORBIDDEN_TYPES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Alter,
    exp.Create,
    exp.Command,
    exp.Grant,
    exp.Revoke,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.Set,
    exp.Union,
    exp.Merge,
)

_FORBIDDEN_KEYWORDS_RE = re.compile(
    r"\b(INTO\s+OUTFILE|LOAD_FILE|BENCHMARK|SLEEP|INFORMATION_SCHEMA|MYSQL\.|SYS\.)\b",
    re.IGNORECASE,
)


def _extract_physical_tables(tree: exp.Expression) -> list[str]:
    """提取 AST 中的物理表名（自动排除 WITH CTE 别名）。"""
    cte_names = set()
    for cte in tree.find_all(exp.CTE):
        alias = cte.alias_or_name
        if alias:
            cte_names.add(alias.lower())

    tables = []
    for tbl in tree.find_all(exp.Table):
        name = (tbl.name or "").strip()
        if not name:
            continue
        if name.lower() in cte_names and not tbl.db:
            continue
        full = f"{tbl.db}.{name}" if tbl.db else name
        tables.append(full)
    # 保序去重
    seen = set()
    uniq = []
    for t in tables:
        key = t.lower()
        if key not in seen:
            seen.add(key)
            uniq.append(t)
    return uniq


def validate_and_rewrite(
    sql: str,
    allowed_tables: list[str] | set[str],
    store_ids: list[int] | None = None,
    max_rows: int = DEFAULT_LIMIT,
    require_store_scope: bool = False,
    row_scope_col: str = "store_id",
    dialect: str = "mysql",
    scope_map: dict[str, str | None] | None = None,
) -> dict:
    """校验并按行权限/LIMIT 改写 SQL。

    Parameters
    ----------
    sql : str
        待校验的 SQL（通常由服务端根据指标视图模板或 Query Plan 编译器生成）。
    allowed_tables : list[str] | set[str]
        本次允许访问的物理表/视图白名单（如 {"ads_metric_gmv_net"} 或 {"dwd_shipment_rt"}）。
    store_ids : list[int] | None
        行级门店范围；None 表示全部门店；空列表 [] 表示无任何门店权限（拒绝）。
    max_rows : int
        单次查询最大返回行数。
    require_store_scope : bool
        是否要求强制注入门店行权限过滤。
    row_scope_col : str
        行级权限过滤列名（默认 store_id）。
    dialect : str
        sqlglot 解析与输出方言（doris/mysql/postgres/clickhouse/duckdb）。
    scope_map : dict | None
        {物理表名: 行隔离列或 None}。传入时按表定位隔离列，缺失或为 None 的表对受限账号直接拒绝；
        为 None 时对所有表统一使用 row_scope_col。
    """
    raw = (sql or "").strip().rstrip(";").strip()
    if not raw:
        return {"ok": False, "error": "SQL 不能为空", "tables": []}

    if _FORBIDDEN_KEYWORDS_RE.search(raw):
        return {"ok": False, "error": "SQL 包含被禁止的系统关键字或函数", "tables": []}

    sg_dialect = "mysql" if (dialect or "mysql").lower() in ("doris", "starrocks", "mysql") else (dialect or "mysql").lower()
    try:
        statements = sqlglot.parse(raw, read=sg_dialect)
    except Exception as e:
        return {"ok": False, "error": f"SQL 语法解析失败: {e}", "tables": []}

    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        return {"ok": False, "error": "仅允许执行单条 SELECT 语句，已拒绝多语句", "tables": []}

    tree = statements[0]
    if not isinstance(tree, exp.Select):
        return {"ok": False, "error": f"仅允许 SELECT 查询，已拒绝 {type(tree).__name__}", "tables": []}

    for bad_cls in _FORBIDDEN_TYPES:
        if tree.find(bad_cls) is not None:
            return {"ok": False, "error": f"SQL 包含禁止的语句结构：{bad_cls.__name__}", "tables": []}

    # 检查物理表白名单
    tables = _extract_physical_tables(tree)
    if not tables:
        return {"ok": False, "error": "未能解析出物理表或视图名，已拒绝执行", "tables": []}

    allowed_lower = {t.lower() for t in (allowed_tables or [])}
    allowed_bare = {t.split(".")[-1].lower() for t in (allowed_tables or [])}
    for tbl in tables:
        tl = tbl.lower()
        tb = tl.split(".")[-1]
        if tl not in allowed_lower and tb not in allowed_bare:
            return {
                "ok": False,
                "error": f"表/视图 `{tbl}` 不在本次授权指标白名单内，已拦截",
                "tables": tables,
            }

    # 行级门店权限校验与强制注入（按物理表 + 别名注入，多表 JOIN 时每张表各自加隔离条件）
    injected_policy = None
    if store_ids is not None:
        clean_ids = []
        for x in store_ids:
            try:
                clean_ids.append(int(x))
            except Exception:
                continue
        if not clean_ids:
            return {"ok": False, "error": "当前用户未分配任何可查询门店，已拦截", "tables": tables}
        clean_ids = sorted(set(clean_ids))
        scope_lookup = {k.lower(): v for k, v in (scope_map or {}).items()} if scope_map is not None else None

        conds = []
        table_nodes = list(tree.find_all(exp.Table))
        for node in table_nodes:
            tname = (node.name or "").lower()
            if scope_lookup is not None:
                col = scope_lookup.get(tname)
            else:
                col = row_scope_col or "store_id"
            if not col:
                return {
                    "ok": False,
                    "error": f"表 `{node.name}` 无行级门店隔离列，受限账号禁止查询（请在白名单表中配置 row_scope_col）",
                    "tables": tables,
                }
            if not re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", col):
                return {"ok": False, "error": f"非法的行权限列名：{col}", "tables": tables}
            conds.append(exp.In(
                this=exp.column(col, table=node.alias_or_name),
                expressions=[exp.Literal.number(i) for i in clean_ids],
            ))
        if not conds:
            return {"ok": False, "error": "未能定位需要行权限过滤的表，已拦截", "tables": tables}

        existing_where = tree.args.get("where")
        if existing_where is not None and existing_where.this is not None:
            # 用括号包裹原 WHERE 条件，再逐一 AND 行权限条件，彻底防止 OR 绕过
            tree.set("where", exp.Where(this=exp.and_(exp.Paren(this=existing_where.this), *conds)))
        else:
            tree.set("where", exp.Where(this=exp.and_(*conds) if len(conds) > 1 else conds[0]))
        injected_policy = "; ".join(
            f"{(node.alias_or_name)}.{scope_lookup.get(node.name.lower()) if scope_lookup is not None else (row_scope_col or 'store_id')} IN ({', '.join(str(i) for i in clean_ids)})"
            for node in table_nodes
        )
    elif require_store_scope:
        return {"ok": False, "error": "缺少行级门店权限策略，已拦截", "tables": tables}

    # 强制 LIMIT 上限
    cap = min(max(int(max_rows or DEFAULT_LIMIT), 1), MAX_LIMIT)
    limit_node = tree.args.get("limit")
    if limit_node is None:
        tree = tree.limit(cap)
    else:
        try:
            cur_lim = int(limit_node.expression.name)
            if cur_lim > cap or cur_lim <= 0:
                tree = tree.limit(cap)
        except Exception:
            tree = tree.limit(cap)

    final_sql = tree.sql(dialect=sg_dialect)
    # 二次解析确认改写后的 SQL 依然合法
    try:
        recheck = sqlglot.parse_one(final_sql, read=sg_dialect)
        if not isinstance(recheck, exp.Select):
            return {"ok": False, "error": "改写后 SQL 二次校验失败", "tables": tables}
    except Exception as e:
        return {"ok": False, "error": f"改写后 SQL 二次校验失败: {e}", "tables": tables}

    return {
        "ok": True,
        "sql": final_sql,
        "tables": tables,
        "injected_policy": injected_policy,
        "limit": cap,
        "error": None,
    }
