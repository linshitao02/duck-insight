# -*- coding: utf-8 -*-
"""离线数仓蓝图 JSON → 方言 SQL 编译器（严禁 LLM 直接出 SQL）。

输入：executable blueprint 中的单表/码表/汇总节点
输出：{ddl, etl, dialect, object_name}
"""
from __future__ import annotations

import re

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _q(ident: str, dialect: str = "hive") -> str:
    name = (ident or "").split(".")[-1]
    if not _IDENT_RE.match(name):
        raise ValueError(f"非法标识符: {ident}")
    if dialect in ("mysql", "doris", "mariadb"):
        return f"`{name}`"
    return f"`{name}`"  # Hive 也可用反引号


def _map_type(col_type: str, dialect: str) -> str:
    t = (col_type or "string").lower()
    if dialect == "hive":
        if any(x in t for x in ("datetime", "timestamp")):
            return "TIMESTAMP"
        if "date" in t:
            return "DATE"
        if any(x in t for x in ("bigint", "long")):
            return "BIGINT"
        if any(x in t for x in ("int", "tinyint", "smallint")):
            return "INT"
        if any(x in t for x in ("decimal", "numeric")):
            m = re.search(r"(\d+)\s*,\s*(\d+)", t)
            return f"DECIMAL({m.group(1)},{m.group(2)})" if m else "DECIMAL(18,2)"
        if any(x in t for x in ("double", "float", "real")):
            return "DOUBLE"
        return "STRING"
    # mysql / doris
    if "datetime" in t or "timestamp" in t:
        return "DATETIME"
    if "date" in t:
        return "DATE"
    if "bigint" in t:
        return "BIGINT"
    if "int" in t:
        return "INT"
    if "decimal" in t or "numeric" in t:
        m = re.search(r"(\d+)\s*,\s*(\d+)", t)
        return f"DECIMAL({m.group(1)},{m.group(2)})" if m else "DECIMAL(18,2)"
    if "double" in t or "float" in t:
        return "DOUBLE"
    if "varchar" in t or "char" in t:
        m = re.search(r"\((\d+)\)", t)
        return f"VARCHAR({m.group(1)})" if m else "VARCHAR(255)"
    return "VARCHAR(255)"


def _cols_ddl(fields: list[dict], dialect: str, extra: list[tuple[str, str]] | None = None) -> str:
    lines = []
    for f in fields or []:
        name = f.get("name")
        if not name:
            continue
        ctype = _map_type(f.get("type") or "string", dialect)
        comment = (f.get("comment") or "").replace("'", "")
        if dialect == "hive" and comment:
            lines.append(f"  {_q(name, dialect)} {ctype} COMMENT '{comment}'")
        else:
            lines.append(f"  {_q(name, dialect)} {ctype}")
    for n, t in (extra or []):
        lines.append(f"  {_q(n, dialect)} {t}")
    if not lines:
        lines.append(f"  {_q('id', dialect)} BIGINT")
    return ",\n".join(lines)


def compile_dict_table(node: dict, *, dialect: str, database: str) -> dict:
    table = node.get("dict_table")
    ddl = (
        f"CREATE TABLE IF NOT EXISTS {_q(database, dialect)}.{_q(table, dialect)} (\n"
        f"  {_q('code', dialect)} INT,\n"
        f"  {_q('name', dialect)} {_map_type('varchar(64)', dialect)},\n"
        f"  {_q('src_value', dialect)} {_map_type('varchar(64)', dialect)}\n"
        f")"
    )
    if dialect == "hive":
        ddl += "\nSTORED AS ORC"
    values = node.get("values") or []
    inserts = []
    for i, v in enumerate(values, start=1):
        name = str(v.get("name") if isinstance(v, dict) else v).replace("'", "''")
        inserts.append(
            f"SELECT {i} AS code, '{name}' AS name, '{name}' AS src_value"
        )
    if not inserts:
        inserts = ["SELECT -1 AS code, '未知' AS name, '未知' AS src_value"]
    etl = (
        f"INSERT OVERWRITE TABLE {_q(database, dialect)}.{_q(table, dialect)}\n"
        + "\nUNION ALL\n".join(inserts)
    )
    return {"object": table, "layer": "DICT", "dialect": dialect, "ddl": ddl + ";", "etl": etl + ";"}


def compile_ods_table(node: dict, *, dialect: str, database: str) -> dict:
    table = node.get("ods_table")
    fields = list(node.get("fields") or [])
    ddl = (
        f"CREATE TABLE IF NOT EXISTS {_q(database, dialect)}.{_q(table, dialect)} (\n"
        f"{_cols_ddl(fields, dialect)}\n)"
    )
    if dialect == "hive":
        ddl += "\nSTORED AS ORC"
    # ODS ETL：从源同构导入由同步任务负责；这里给出占位 SELECT 模板
    cols = ", ".join(_q(f["name"], dialect) for f in fields if f.get("name")) or "*"
    src = node.get("source_table")
    etl = (
        f"-- ODS 由离线同步任务灌入；以下为同构校验模板\n"
        f"SELECT {cols} FROM {_q(src, dialect)} LIMIT 10"
    )
    return {"object": table, "layer": "ODS", "dialect": dialect, "ddl": ddl + ";", "etl": etl + ";"}


def compile_dim_table(node: dict, *, dialect: str, database: str) -> dict:
    table = node.get("dim_table")
    fields = list(node.get("fields") or [])
    extras = []
    for ct in node.get("code_tables") or []:
        cf = ct.get("code_field") or f"{ct.get('source_field')}_code"
        extras.append((cf, "INT"))
    ddl = (
        f"CREATE TABLE IF NOT EXISTS {_q(database, dialect)}.{_q(table, dialect)} (\n"
        f"{_cols_ddl(fields, dialect, extras)}\n)"
    )
    if dialect == "hive":
        ddl += "\nSTORED AS ORC"
    ods = node.get("upstream_ods")
    select_cols = []
    for f in fields:
        n = f.get("name")
        if not n:
            continue
        select_cols.append(f"o.{_q(n, dialect)} AS {_q(n, dialect)}")

    # 码表 LEFT JOIN：禁止把逗号写在 -- 行尾（会被注释吞掉导致 Hive ParseException）
    joins = []
    for i, ct in enumerate(node.get("code_tables") or []):
        sf = ct.get("source_field")
        cf = ct.get("code_field") or f"{sf}_code"
        dict_table = (ct.get("dict_table") or "").split(".")[-1]
        alias = f"d{i}"
        if dict_table and sf:
            joins.append(
                f"LEFT JOIN {_q(database, dialect)}.{_q(dict_table, dialect)} {alias} "
                f"ON CAST(o.{_q(sf, dialect)} AS STRING) = {alias}.{_q('src_value', dialect)}"
            )
            select_cols.append(
                f"COALESCE({alias}.{_q('code', dialect)}, -1) AS {_q(cf, dialect)}"
            )
        else:
            select_cols.append(f"CAST(-1 AS INT) AS {_q(cf, dialect)}")

    from_sql = f"FROM {_q(database, dialect)}.{_q(ods, dialect)} o"
    if joins:
        from_sql += "\n" + "\n".join(joins)
    etl = (
        f"INSERT OVERWRITE TABLE {_q(database, dialect)}.{_q(table, dialect)}\n"
        f"SELECT\n  " + ",\n  ".join(select_cols or ["*"]) + "\n"
        f"{from_sql}"
    )
    return {"object": table, "layer": "DIM", "dialect": dialect, "ddl": ddl + ";", "etl": etl + ";"}


def _t1_date_pred(col_expr: str, dialect: str) -> str:
    """T+1：业务日 = 昨天（Hive/MySQL 方言）。"""
    if dialect == "hive":
        return f"TO_DATE({col_expr}) = DATE_SUB(CURRENT_DATE, 1)"
    return f"DATE({col_expr}) = DATE_SUB(CURDATE(), INTERVAL 1 DAY)"


def _dt_expr(col_ref: str, dialect: str) -> str:
    if dialect == "hive":
        return f"TO_DATE({col_ref})"
    return f"DATE({col_ref})"


def _hive_dyn_part_sets() -> str:
    return (
        "SET hive.exec.dynamic.partition=true;\n"
        "SET hive.exec.dynamic.partition.mode=nonstrict;\n"
    )


def compile_dwd_table(node: dict, *, dialect: str, database: str, incremental: bool = False) -> dict:
    """DWD：按业务时间落 dt 分区；incremental=False 全量历史，True 仅昨日。"""
    table = node.get("dwd_table")
    fields = list(node.get("fields") or [])
    extras = []
    for ct in node.get("code_tables") or []:
        cf = ct.get("code_field") or f"{ct.get('source_field')}_code"
        extras.append((cf, "INT"))
    if any("异常负值" in str(r) for r in (node.get("clean_rules") or [])):
        extras.append(("is_abnormal_flag", "INT"))

    incr_col = node.get("biz_incr_time_field") or node.get("incremental_col")
    use_part = bool(incr_col) and dialect == "hive"
    # 分区表：列定义不含 dt；非分区方言把 dt 当普通列
    body_fields = [f for f in fields if (f.get("name") or "").lower() != "dt"]
    ddl = (
        f"DROP TABLE IF EXISTS {_q(database, dialect)}.{_q(table, dialect)};\n"
        f"CREATE TABLE {_q(database, dialect)}.{_q(table, dialect)} (\n"
        f"{_cols_ddl(body_fields, dialect, extras)}\n)"
    )
    if use_part:
        ddl += f"\nPARTITIONED BY ({_q('dt', dialect)} DATE)\nSTORED AS ORC"
    elif dialect == "hive":
        ddl += "\nSTORED AS ORC"

    ods = node.get("upstream_ods")
    selects = []
    for f in body_fields:
        n = f.get("name")
        if not n:
            continue
        if f.get("sync") == "clean" and f.get("role") == "measure":
            selects.append(
                f"CASE WHEN o.{_q(n, dialect)} < 0 THEN 0 ELSE o.{_q(n, dialect)} END AS {_q(n, dialect)}"
            )
        else:
            selects.append(f"o.{_q(n, dialect)} AS {_q(n, dialect)}")
    joins = []
    for i, ct in enumerate(node.get("code_tables") or []):
        sf = ct.get("source_field")
        cf = ct.get("code_field") or f"{sf}_code"
        dict_table = (ct.get("dict_table") or "").split(".")[-1]
        alias = f"d{i}"
        if dict_table and sf:
            joins.append(
                f"LEFT JOIN {_q(database, dialect)}.{_q(dict_table, dialect)} {alias} "
                f"ON CAST(o.{_q(sf, dialect)} AS STRING) = {alias}.{_q('src_value', dialect)}"
            )
            selects.append(f"COALESCE({alias}.{_q('code', dialect)}, -1) AS {_q(cf, dialect)}")
        else:
            selects.append(f"CAST(-1 AS INT) AS {_q(cf, dialect)}")
    if any("异常负值" in str(r) for r in (node.get("clean_rules") or [])):
        amt_cols = [f.get("name") for f in body_fields if f.get("role") == "measure"]
        if amt_cols:
            cond = " OR ".join(f"o.{_q(c, dialect)} < 0" for c in amt_cols[:3])
            selects.append(f"CASE WHEN {cond} THEN 1 ELSE 0 END AS {_q('is_abnormal_flag', dialect)}")
        else:
            selects.append(f"0 AS {_q('is_abnormal_flag', dialect)}")

    from_sql = f"FROM {_q(database, dialect)}.{_q(ods, dialect)} o"
    if joins:
        from_sql += "\n" + "\n".join(joins)

    mode = "t1" if incremental else "full"
    where_sql = ""
    if incremental and incr_col:
        where_sql = f"\nWHERE {_t1_date_pred('o.' + _q(incr_col, dialect), dialect)}"

    if incr_col:
        dt_sel = f"{_dt_expr('o.' + _q(incr_col, dialect), dialect)} AS {_q('dt', dialect)}"
        selects.append(dt_sel)

    if use_part:
        insert_head = (
            f"{_hive_dyn_part_sets()}"
            f"INSERT OVERWRITE TABLE {_q(database, dialect)}.{_q(table, dialect)} PARTITION ({_q('dt', dialect)})\n"
        )
    else:
        insert_head = f"INSERT OVERWRITE TABLE {_q(database, dialect)}.{_q(table, dialect)}\n"

    etl = (
        f"{insert_head}"
        f"SELECT\n  " + ",\n  ".join(selects or ["*"]) + "\n"
        f"{from_sql}{where_sql}"
    )
    # 全量任务带建表；增量任务只写分区（表由全量任务创建）
    ddl_out = (ddl + ";") if mode == "full" else ""
    return {
        "object": table, "layer": "DWD", "dialect": dialect,
        "ddl": ddl_out, "etl": etl + ";",
        "load_mode": mode, "biz_incr_time_field": incr_col,
        "partitioned_by": "dt" if use_part else None,
    }


def compile_dws_table(node: dict, *, dialect: str, database: str, incremental: bool = False) -> dict:
    """DWS：按业务时间 dt 分区轻度汇总；全量/T+1 两套 ETL。"""
    table = node.get("dws_table")
    grain = node.get("grain") or {}
    time_meta = grain.get("time") or {"field": "dt", "alias": "dt", "grain": "day"}
    dims = [d for d in (grain.get("dimensions") or []) if d.get("source") == "dwd"]
    measures = node.get("core_measures") or []
    dwd = node.get("upstream_dwd")

    tf = (
        node.get("biz_incr_time_field")
        or node.get("incremental_col")
        or time_meta.get("biz_incr_time_field")
        or time_meta.get("field")
        or "dt"
    )
    use_part = bool(tf) and dialect == "hive" and str(tf).lower() != ""

    col_defs = []
    for d in dims:
        col_defs.append((d.get("alias") or d.get("field"), "BIGINT"))
    for m in measures:
        alias = m.get("alias") or f"{m.get('func')}_{m.get('field')}".lower()
        col_defs.append((alias, "DOUBLE"))
    if not use_part:
        col_defs.insert(0, ("dt", _map_type("date", dialect)))

    ddl_lines = ",\n".join(f"  {_q(n, dialect)} {t}" for n, t in col_defs) if col_defs else f"  {_q('id', dialect)} BIGINT"
    ddl = (
        f"DROP TABLE IF EXISTS {_q(database, dialect)}.{_q(table, dialect)};\n"
        f"CREATE TABLE {_q(database, dialect)}.{_q(table, dialect)} (\n{ddl_lines}\n)"
    )
    if use_part:
        ddl += f"\nPARTITIONED BY ({_q('dt', dialect)} DATE)\nSTORED AS ORC"
    elif dialect == "hive":
        ddl += "\nSTORED AS ORC"

    # DWD 已是分区表时，业务时间既可能是原字段，也可能是分区 dt
    # 汇总优先用分区列 dt（若上游已分区）；否则用业务时间字段
    src_dt = _dt_expr(_q(tf, dialect), dialect)
    # 上游 DWD 分区场景：直接用分区列
    if dialect == "hive":
        # 兼容：优先 dwd.dt 分区列；无则回退业务字段
        src_dt = f"COALESCE({_q('dt', dialect)}, {_dt_expr(_q(tf, dialect), dialect)})"

    select_parts = []
    group_parts = []
    for d in dims:
        f = d.get("field") or d.get("alias")
        a = d.get("alias") or f
        select_parts.append(f"{_q(f, dialect)} AS {_q(a, dialect)}")
        group_parts.append(_q(f, dialect))
    for m in measures:
        func = str(m.get("func") or "SUM").upper()
        field = m.get("field") or "*"
        alias = m.get("alias") or f"{func.lower()}_{field}"
        if func == "COUNT" and field == "*":
            expr = "COUNT(*)"
        elif func == "COUNT":
            expr = f"COUNT({_q(field, dialect)})"
        elif func == "COUNT_DISTINCT":
            expr = f"COUNT(DISTINCT {_q(field, dialect)})"
        else:
            expr = f"{func}({_q(field, dialect)})"
        select_parts.append(f"{expr} AS {_q(alias, dialect)}")
    select_parts.append(f"{src_dt} AS {_q('dt', dialect)}")
    group_parts.append(src_dt)

    mode = "t1" if incremental else "full"
    where_sql = ""
    if incremental and tf:
        # T+1：按分区 dt 或业务时间过滤昨天
        where_sql = (
            f"\nWHERE {_q('dt', dialect)} = DATE_SUB(CURRENT_DATE, 1)"
            if dialect == "hive"
            else f"\nWHERE {_t1_date_pred(_q(tf, dialect), dialect)}"
        )

    if use_part:
        insert_head = (
            f"{_hive_dyn_part_sets()}"
            f"INSERT OVERWRITE TABLE {_q(database, dialect)}.{_q(table, dialect)} PARTITION ({_q('dt', dialect)})\n"
        )
    else:
        insert_head = f"INSERT OVERWRITE TABLE {_q(database, dialect)}.{_q(table, dialect)}\n"

    from_block = f"FROM {_q(database, dialect)}.{_q(dwd, dialect)}"
    if where_sql:
        from_block += where_sql
    etl = (
        f"{insert_head}"
        f"SELECT\n  " + ",\n  ".join(select_parts) + "\n"
        f"{from_block}\n"
        f"GROUP BY " + ", ".join(group_parts)
    )
    ddl_out = (ddl + ";") if mode == "full" else ""
    return {
        "object": table, "layer": "DWS", "dialect": dialect,
        "ddl": ddl_out, "etl": etl + ";",
        "load_mode": mode, "biz_incr_time_field": tf,
        "partitioned_by": "dt" if use_part else None,
    }


def compile_blueprint(blueprint: dict) -> list[dict]:
    """编译整份蓝图：DICT/DIM 全量一份；DWD/DWS 同时产出 FULL + T+1。"""
    bp = blueprint or {}
    dialect = ((bp.get("target") or {}).get("engine") or "hive").lower()
    if dialect == "mariadb":
        dialect = "mysql"
    database = (bp.get("target") or {}).get("database_name") or "dw_offline"
    arts = []
    for n in bp.get("dict_tables") or []:
        a = compile_dict_table(n, dialect=dialect, database=database)
        a["load_mode"] = "full"
        arts.append(a)
    for n in bp.get("ods_tables") or []:
        a = compile_ods_table(n, dialect=dialect, database=database)
        a["load_mode"] = "full"
        arts.append(a)
    for n in bp.get("dim_tables") or []:
        a = compile_dim_table(n, dialect=dialect, database=database)
        a["load_mode"] = "full"
        arts.append(a)
    for n in bp.get("dwd_tables") or []:
        arts.append(compile_dwd_table(n, dialect=dialect, database=database, incremental=False))
        if n.get("biz_incr_time_field") or n.get("incremental_col"):
            arts.append(compile_dwd_table(n, dialect=dialect, database=database, incremental=True))
    for n in bp.get("dws_tables") or []:
        arts.append(compile_dws_table(n, dialect=dialect, database=database, incremental=False))
        if n.get("biz_incr_time_field") or n.get("incremental_col") or ((n.get("grain") or {}).get("time") or {}).get("field"):
            arts.append(compile_dws_table(n, dialect=dialect, database=database, incremental=True))
    return arts


def static_validate_sql(sql: str) -> list[str]:
    """静态门禁：禁 TRUNCATE / 禁多语句写危险操作 / 禁 -- 行尾逗号（会被注释吞掉）。"""
    errors = []
    s = (sql or "").lower()
    if "truncate" in s:
        errors.append("禁止 TRUNCATE（外部表请用 INSERT OVERWRITE）")
    if "drop database" in s or "drop schema" in s:
        errors.append("禁止 DROP DATABASE/SCHEMA")
    # `-- comment,` 会导致下一列丢失分隔符（Hive ParseException missing EOF at CAST）
    for i, line in enumerate((sql or "").splitlines(), 1):
        stripped = line.rstrip()
        if "--" in stripped:
            code, _, _cmt = stripped.partition("--")
            if code.rstrip().endswith(","):
                continue
            # 逗号写在注释里：`expr -- note,`
            if re.search(r"--.*,\s*$", stripped):
                errors.append(f"第{i}行：禁止把 SELECT 分隔逗号写在 -- 注释行尾")
    return errors
