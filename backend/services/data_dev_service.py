# -*- coding: utf-8 -*-
"""数据开发服务（对齐 Taier 任务开发：开发大类 -> 目录树 -> 画布/SQL 双模式 + 多引擎执行）。

支持引擎：
- doris: 内置 Apache Doris 实时数仓
- mysql / mariadb: 数据源管理中配置的 MySQL 实例
- hive: 数据源管理中配置的 Apache HiveServer2

画布支持 9 大常用 ETL 算子（对齐 Taier / DataWorks）：
- source:   源表输入
- filter:   条件过滤（WHERE）
- select:   字段映射 / 衍生计算 / 重命名
- distinct: 数据去重（DISTINCT）
- join:     多表关联（LEFT / INNER / RIGHT / FULL JOIN）
- agg:      分组聚合（GROUP BY + 聚合指标 + HAVING）
- union:    上下合并（UNION / UNION ALL）
- sort:     排序与 TopN（ORDER BY + LIMIT）
- sink:     目标落表（覆盖重建 / 追加写入 / 创建视图）
"""
from __future__ import annotations

import re
import time

import pymysql

from services import doris_service, source_service
from utils.db import execute, insert, query
from utils.jsonx import dumps, loads, row_to_dict

_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_QUALIFIED_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*(\.[a-zA-Z_][a-zA-Z0-9_]*)?$")
_FORBIDDEN_SQL_RE = re.compile(r"\b(DROP\s+DATABASE|SHUTDOWN|GRANT|REVOKE|ALTER\s+USER)\b", re.IGNORECASE)


def _check_ident(name: str, label: str = "标识符", allow_dot: bool = False) -> str:
    s = (name or "").strip().strip("`")
    pat = _QUALIFIED_IDENT_RE if allow_dot else _IDENT_RE
    if not s or not pat.match(s):
        raise ValueError(f"非法{label}：{name!r}")
    return s


def _quote_table(name: str, database: str = "") -> str:
    s = _check_ident(name, "表名", allow_dot=True)
    if "." in s:
        d, t = s.split(".", 1)
        return f"`{d}`.`{t}`"
    if database:
        d = _check_ident(database, "库名")
        return f"`{d}`.`{s}`"
    return f"`{s}`"


# ---------------------------------------------------------------------------
# 多引擎连接与元数据读取（Doris / MySQL / Hive）
# ---------------------------------------------------------------------------
def _resolve_engine_conn(source_id: int | None = None, database: str | None = None) -> dict:
    """解析执行引擎与连接参数。source_id 为空默认走内置 Doris。"""
    if not source_id:
        return {
            "engine": "doris",
            "source_id": None,
            "source_name": "内置 Apache Doris",
            "database": (database or doris_service.DORIS_DATABASE).strip(),
            "src": None,
        }
    src = source_service.get_source(int(source_id), with_secret=True)
    if not src:
        raise ValueError(f"绑定的数据源 #{source_id} 不存在")
    eng = (src.get("engine") or "mysql").lower().strip()
    if eng == "mariadb":
        eng = "mysql"
    if eng not in ("mysql", "hive", "doris"):
        raise ValueError(f"数据开发暂不支持 {eng} 引擎，请绑定 MySQL / Hive / Doris 数据源")
    db = (database or src.get("database_name") or ("default" if eng == "hive" else "")).strip()
    return {
        "engine": eng,
        "source_id": int(source_id),
        "source_name": src.get("name") or f"数据源#{source_id}",
        "database": db,
        "src": src,
    }


def list_databases(source_id: int | None = None) -> list[str]:
    """返回库名字符串数组（前端下拉框直接使用）。source_service 返回 {items, default}，这里统一展开为库名列表。"""
    if not source_id:
        return [doris_service.DORIS_DATABASE]
    res = source_service.list_databases(int(source_id))
    if isinstance(res, dict):
        names = [str(it.get("name")) for it in (res.get("items") or []) if isinstance(it, dict) and it.get("name")]
        return names
    return [str(x) for x in (res or []) if x]


def list_tables(source_id: int | None = None, database: str | None = None) -> list[dict]:
    """按绑定数据源列出表和视图（兼容 Doris / MySQL / Hive）。"""
    info = _resolve_engine_conn(source_id, database)
    eng = info["engine"]
    db = info["database"]

    if eng == "doris":
        conn = doris_service._conn(timeout=8)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT TABLE_NAME AS table_name, TABLE_TYPE AS table_type, TABLE_COMMENT AS table_comment "
                    "FROM information_schema.tables WHERE TABLE_SCHEMA=%s ORDER BY TABLE_NAME",
                    (db or doris_service.DORIS_DATABASE,),
                )
                return cur.fetchall()
        finally:
            conn.close()

    if eng == "mysql":
        src = info["src"]
        # 先不指定 database 连接，避免目标库尚未创建时直接 1049
        conn = pymysql.connect(
            host=src["host"], port=int(src.get("port") or 3306),
            user=src.get("username") or "root", password=src.get("password") or "",
            charset="utf8mb4", connect_timeout=8,
            cursorclass=pymysql.cursors.DictCursor,
        )
        try:
            with conn.cursor() as cur:
                if db:
                    cur.execute(
                        "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s",
                        (db,),
                    )
                    if not cur.fetchone():
                        return []
                cur.execute(
                    "SELECT TABLE_NAME AS table_name, TABLE_TYPE AS table_type, TABLE_COMMENT AS table_comment "
                    "FROM information_schema.tables WHERE TABLE_SCHEMA=%s ORDER BY TABLE_NAME",
                    (db,),
                )
                return cur.fetchall()
        finally:
            conn.close()

    # Hive
    from pyhive import hive as pyhive_mod
    src = info["src"]
    db_name = db or "default"
    conn = pyhive_mod.connect(
        host=src["host"], port=int(src.get("port") or 10000),
        username=src.get("username") or "hive", auth="NONE",
    )
    try:
        cur = conn.cursor()
        try:
            cur.execute(f"SHOW TABLES IN `{_check_ident(db_name, '库名')}`")
        except Exception as e:
            if "does not exist" in str(e).lower() or "Unknown database" in str(e):
                return []
            raise
        rows = cur.fetchall()
        return [{"table_name": str(r[0]), "table_type": "HIVE TABLE", "table_comment": ""} for r in rows if r and r[0]]
    finally:
        conn.close()


def get_columns(table_name: str, source_id: int | None = None, database: str | None = None) -> list[dict]:
    """读取指定表字段（兼容 Doris / MySQL / Hive）。"""
    info = _resolve_engine_conn(source_id, database)
    eng = info["engine"]
    db = info["database"]
    tbl = _check_ident(table_name, "表名", allow_dot=True)
    if "." in tbl:
        db, tbl = tbl.split(".", 1)

    if eng == "doris":
        conn = doris_service._conn(timeout=8)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COLUMN_NAME AS name, DATA_TYPE AS data_type, COLUMN_COMMENT AS comment "
                    "FROM information_schema.columns WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s "
                    "ORDER BY ORDINAL_POSITION",
                    (db or doris_service.DORIS_DATABASE, tbl),
                )
                return cur.fetchall()
        finally:
            conn.close()

    if eng == "mysql":
        src = info["src"]
        conn = pymysql.connect(
            host=src["host"], port=int(src.get("port") or 3306),
            user=src.get("username") or "root", password=src.get("password") or "",
            database=db or None, charset="utf8mb4", connect_timeout=8,
            cursorclass=pymysql.cursors.DictCursor,
        )
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COLUMN_NAME AS name, DATA_TYPE AS data_type, COLUMN_COMMENT AS comment "
                    "FROM information_schema.columns WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s "
                    "ORDER BY ORDINAL_POSITION",
                    (db, tbl),
                )
                return cur.fetchall()
        finally:
            conn.close()

    from pyhive import hive as pyhive_mod
    src = info["src"]
    db_name = db or "default"
    conn = pyhive_mod.connect(
        host=src["host"], port=int(src.get("port") or 10000),
        username=src.get("username") or "hive", auth="NONE",
    )
    try:
        cur = conn.cursor()
        cur.execute(f"DESCRIBE `{_check_ident(db_name, '库名')}`.`{_check_ident(tbl, '表名')}`")
        cols = []
        for r in cur.fetchall():
            cname = (r[0] or "").strip()
            if not cname or cname.startswith("#"):
                break
            cols.append({
                "name": cname,
                "data_type": (r[1] or "string").strip(),
                "comment": (r[2] or "").strip() if len(r) > 2 else "",
            })
        return cols
    finally:
        conn.close()


# 兼容旧函数名
def list_doris_tables() -> list[dict]:
    return list_tables(None, None)


def get_doris_columns(table_name: str) -> list[dict]:
    return get_columns(table_name, None, None)


# ---------------------------------------------------------------------------
# 开发大类（Workspace）CRUD
# ---------------------------------------------------------------------------
def list_workspaces() -> list[dict]:
    rows = query("SELECT * FROM dev_workspace ORDER BY id ASC")
    ds_map = {d["id"]: d for d in source_service.list_sources()}
    cnt_rows = query("SELECT workspace_id, COUNT(*) AS c FROM dev_task GROUP BY workspace_id")
    cnt_map = {r["workspace_id"]: int(r["c"] or 0) for r in cnt_rows}
    out = []
    for r in rows:
        d = row_to_dict(r)
        sid = d.get("source_id")
        ds = ds_map.get(sid) if sid else None
        d["source_name"] = ds["name"] if ds else "内置 Apache Doris"
        d["task_count"] = cnt_map.get(d["id"], 0)
        out.append(d)
    return out


def get_workspace(ws_id: int) -> dict | None:
    r = query("SELECT * FROM dev_workspace WHERE id=%s", (int(ws_id),), one=True)
    if not r:
        return None
    d = row_to_dict(r)
    if d.get("source_id"):
        ds = source_service.get_source(int(d["source_id"]), with_secret=False)
        d["source_name"] = ds["name"] if ds else f"数据源#{d['source_id']}"
    else:
        d["source_name"] = "内置 Apache Doris"
    return d


def save_workspace(payload: dict, user: dict | None = None, ws_id: int | None = None) -> dict:
    name = (payload.get("name") or "").strip()
    if not name:
        raise ValueError("开发大类名称不能为空")
    source_id = payload.get("source_id") or None
    info = _resolve_engine_conn(source_id, payload.get("database_name"))
    obj = {
        "name": name,
        "description": (payload.get("description") or "").strip(),
        "source_id": info["source_id"],
        "engine": info["engine"],
        "database_name": info["database"],
    }
    if ws_id:
        sets = ", ".join(f"{k}=%s" for k in obj)
        execute(f"UPDATE dev_workspace SET {sets} WHERE id=%s", tuple(obj.values()) + (int(ws_id),))
        # 同步更新该大类下任务的引擎与数据源绑定
        execute(
            "UPDATE dev_task SET source_id=%s, engine=%s WHERE workspace_id=%s",
            (info["source_id"], info["engine"], int(ws_id)),
        )
        return get_workspace(int(ws_id))

    obj["user_id"] = (user or {}).get("id")
    obj["username"] = (user or {}).get("username") or "admin"
    nid = insert("dev_workspace", obj)
    return get_workspace(nid)


def delete_workspace(ws_id: int) -> None:
    wid = int(ws_id)
    tasks = query("SELECT id FROM dev_task WHERE workspace_id=%s", (wid,))
    for t in tasks:
        execute("DELETE FROM dev_task_run WHERE task_id=%s", (int(t["id"]),))
    execute("DELETE FROM dev_task WHERE workspace_id=%s", (wid,))
    execute("DELETE FROM dev_folder WHERE workspace_id=%s", (wid,))
    execute("DELETE FROM dev_workspace WHERE id=%s", (wid,))


# ---------------------------------------------------------------------------
# 二级/多级目录（Folder）CRUD
# ---------------------------------------------------------------------------
def list_folders(workspace_id: int) -> list[dict]:
    rows = query(
        "SELECT * FROM dev_folder WHERE workspace_id=%s ORDER BY sort_order ASC, id ASC",
        (int(workspace_id),),
    )
    return [row_to_dict(r) for r in rows]


def save_folder(payload: dict, folder_id: int | None = None) -> dict:
    name = (payload.get("name") or "").strip()
    if not name:
        raise ValueError("目录名称不能为空")
    ws_id = payload.get("workspace_id")
    parent_id = payload.get("parent_id") or None
    if folder_id:
        if parent_id and int(parent_id) == int(folder_id):
            raise ValueError("不能将目录移动到自身之下")
        execute(
            "UPDATE dev_folder SET name=%s, parent_id=%s WHERE id=%s",
            (name, int(parent_id) if parent_id else None, int(folder_id)),
        )
        return row_to_dict(query("SELECT * FROM dev_folder WHERE id=%s", (int(folder_id),), one=True))
    if not ws_id:
        raise ValueError("缺少所属开发大类 workspace_id")
    fid = insert("dev_folder", {
        "workspace_id": int(ws_id),
        "parent_id": int(parent_id) if parent_id else None,
        "name": name,
        "sort_order": int(payload.get("sort_order") or 0),
    })
    return row_to_dict(query("SELECT * FROM dev_folder WHERE id=%s", (fid,), one=True))


def delete_folder(folder_id: int) -> None:
    fid = int(folder_id)
    cur = query("SELECT parent_id FROM dev_folder WHERE id=%s", (fid,), one=True)
    parent_id = cur.get("parent_id") if cur else None
    # 把该目录下的子目录和任务提升到上一级（或根目录），避免误删任务
    execute("UPDATE dev_folder SET parent_id=%s WHERE parent_id=%s", (parent_id, fid))
    execute("UPDATE dev_task SET folder_id=%s WHERE folder_id=%s", (parent_id, fid))
    execute("DELETE FROM dev_folder WHERE id=%s", (fid,))


# ---------------------------------------------------------------------------
# 画布编译器（9 大 ETL 算子 + 多引擎 DDL）
# ---------------------------------------------------------------------------
def compile_canvas_to_sql(
    canvas: dict,
    target_table: str = "",
    layer: str = "DWD",
    engine: str = "doris",
    database: str = "",
) -> str:
    """将画布节点与连线编译为目标引擎（Doris / MySQL / Hive）标准 SQL。"""
    nodes = canvas.get("nodes") or []
    edges = canvas.get("edges") or []
    if not nodes:
        raise ValueError("画布为空，请至少拖入一个「源表输入」节点")

    node_map = {n["id"]: n for n in nodes if n.get("id")}
    indeg = {nid: 0 for nid in node_map}
    adj = {nid: [] for nid in node_map}
    for e in edges:
        s, t = e.get("source"), e.get("target")
        if s in node_map and t in node_map:
            adj[s].append(t)
            indeg[t] += 1
    queue = [nid for nid, d in indeg.items() if d == 0]
    order = []
    while queue:
        cur = queue.pop(0)
        order.append(node_map[cur])
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)
    seen = {n["id"] for n in order}
    for n in nodes:
        if n.get("id") not in seen:
            order.append(n)

    sources = [n for n in order if n.get("type") == "source"]
    if not sources:
        raise ValueError("画布缺少「源表输入」节点")

    eng = (engine or "doris").lower()
    db_prefix = database if eng == "hive" and database else ""

    base_cfg = sources[0].get("config") or {}
    base_tbl = _quote_table(base_cfg.get("table") or "", db_prefix)
    from_clause = f"{base_tbl} `t0`"

    joins_sql = []
    wheres = []
    select_exprs = []
    distinct_flag = False
    distinct_cols = []
    group_by = []
    havings = []
    unions = []
    order_by = []
    limit_val = None
    sink_tbl = target_table or ""
    sink_mode = "overwrite"

    join_idx = 1
    for n in order:
        ntype = n.get("type")
        cfg = n.get("config") or {}
        if ntype == "join":
            rtbl = _quote_table(cfg.get("right_table") or "", db_prefix)
            jtype = (cfg.get("join_type") or "LEFT").upper()
            if jtype not in ("LEFT", "INNER", "RIGHT", "FULL"):
                jtype = "LEFT"
            lcol = _check_ident(cfg.get("left_col") or "", "左表关联键")
            rcol = _check_ident(cfg.get("right_col") or "", "右表关联键")
            alias = f"t{join_idx}"
            join_idx += 1
            joins_sql.append(f"{jtype} JOIN {rtbl} `{alias}` ON `t0`.`{lcol}` = `{alias}`.`{rcol}`")
        elif ntype == "filter":
            cond = (cfg.get("condition") or "").strip()
            if cond:
                if _FORBIDDEN_SQL_RE.search(cond) or ";" in cond:
                    raise ValueError("过滤条件包含非法关键字")
                wheres.append(f"({cond})")
        elif ntype == "select":
            fields = cfg.get("fields") or []
            for f in fields:
                expr = (f.get("expr") or f.get("name") or "").strip()
                alias = (f.get("alias") or "").strip()
                if not expr:
                    continue
                if ";" in expr:
                    raise ValueError("字段表达式不能包含分号")
                select_exprs.append(f"{expr} AS `{_check_ident(alias, '字段别名')}`" if alias else expr)
        elif ntype == "distinct":
            distinct_flag = True
            cols = [str(x).strip() for x in (cfg.get("columns") or []) if str(x).strip()]
            distinct_cols.extend(cols)
        elif ntype == "agg":
            dims = [x.strip() for x in (cfg.get("group_by") or []) if str(x).strip()]
            aggs = cfg.get("metrics") or []
            for d in dims:
                group_by.append(d)
                if d not in select_exprs:
                    select_exprs.append(d)
            for m in aggs:
                func = (m.get("func") or "SUM").upper()
                if func not in ("SUM", "COUNT", "AVG", "MAX", "MIN", "COUNT_DISTINCT"):
                    func = "SUM"
                field = (m.get("field") or "*").strip()
                alias = _check_ident(m.get("alias") or f"{func.lower()}_val", "聚合别名")
                if func == "COUNT_DISTINCT":
                    select_exprs.append(f"COUNT(DISTINCT {field}) AS `{alias}`")
                else:
                    select_exprs.append(f"{func}({field}) AS `{alias}`")
            hav = (cfg.get("having") or "").strip()
            if hav:
                if _FORBIDDEN_SQL_RE.search(hav) or ";" in hav:
                    raise ValueError("HAVING 条件包含非法关键字")
                havings.append(f"({hav})")
        elif ntype == "union":
            utbl = (cfg.get("table") or "").strip()
            if utbl:
                utype = "UNION" if (cfg.get("union_type") or "UNION ALL").upper() == "UNION" else "UNION ALL"
                ucols = (cfg.get("columns") or "*").strip()
                if ";" in ucols:
                    raise ValueError("UNION 列配置不能包含分号")
                unions.append(f"{utype}\nSELECT {ucols} FROM {_quote_table(utbl, db_prefix)}")
        elif ntype == "sort":
            ob = (cfg.get("order_by") or "").strip()
            if ob and ";" not in ob:
                order_by.append(ob)
            if cfg.get("limit"):
                limit_val = int(cfg["limit"])
        elif ntype == "sink":
            if (cfg.get("table") or "").strip():
                sink_tbl = _check_ident(cfg["table"], "目标表名", allow_dot=True)
            sink_mode = (cfg.get("write_mode") or "overwrite").lower()

    if not select_exprs and distinct_cols:
        select_exprs = distinct_cols

    sel_kw = "SELECT DISTINCT" if distinct_flag else "SELECT"
    sel_sql = ",\n  ".join(select_exprs) if select_exprs else "`t0`.*"
    parts = [f"{sel_kw}\n  {sel_sql}\nFROM {from_clause}"]
    if joins_sql:
        parts.append("\n".join(joins_sql))
    if wheres:
        parts.append("WHERE " + " AND ".join(wheres))
    if group_by:
        parts.append("GROUP BY " + ", ".join(group_by))
    if havings:
        parts.append("HAVING " + " AND ".join(havings))
    if unions:
        parts.append("\n".join(unions))
    if order_by:
        parts.append("ORDER BY " + ", ".join(order_by))
    if limit_val:
        parts.append(f"LIMIT {max(1, min(limit_val, 100000))}")

    select_stmt = "\n".join(parts)
    if sink_tbl:
        st_quoted = _quote_table(sink_tbl, db_prefix)
        if sink_mode == "view":
            return f"CREATE OR REPLACE VIEW {st_quoted} AS\n{select_stmt}"
        if sink_mode == "insert":
            return f"INSERT INTO {st_quoted}\n{select_stmt}"
        if eng == "doris":
            return (
                f"-- [{eng.upper()}] 自动加工落表 {st_quoted}\n"
                f"DROP TABLE IF EXISTS {st_quoted};\n"
                f"CREATE TABLE {st_quoted} PROPERTIES (\"replication_num\" = \"1\") AS\n{select_stmt}"
            )
        # MySQL / Hive 均支持 DROP TABLE IF EXISTS + CREATE TABLE ... AS SELECT
        return (
            f"-- [{eng.upper()}] 自动加工落表 {st_quoted}\n"
            f"DROP TABLE IF EXISTS {st_quoted};\n"
            f"CREATE TABLE {st_quoted} AS\n{select_stmt}"
        )
    return select_stmt


# ---------------------------------------------------------------------------
# 开发任务 CRUD
# ---------------------------------------------------------------------------
def _serialize(r: dict) -> dict:
    d = row_to_dict(r)
    d["canvas"] = loads(d.get("canvas_json"), {"nodes": [], "edges": []})
    return d


def list_tasks(layer: str | None = None, workspace_id: int | None = None, folder_id: int | None = None) -> list[dict]:
    sql = "SELECT * FROM dev_task WHERE 1=1"
    args = []
    if workspace_id:
        sql += " AND workspace_id=%s"
        args.append(int(workspace_id))
    if folder_id is not None:
        sql += " AND folder_id=%s"
        args.append(int(folder_id))
    if layer:
        sql += " AND layer=%s"
        args.append(layer.upper())
    sql += " ORDER BY id DESC"
    rows = query(sql, tuple(args))
    ws_map = {w["id"]: w for w in list_workspaces()}
    out = []
    for r in rows:
        d = _serialize(r)
        ws = ws_map.get(d.get("workspace_id"))
        d["workspace_name"] = ws["name"] if ws else "默认空间"
        out.append(d)
    return out


def get_task(task_id: int) -> dict | None:
    r = query("SELECT * FROM dev_task WHERE id=%s", (int(task_id),), one=True)
    if not r:
        return None
    d = _serialize(r)
    if d.get("workspace_id"):
        ws = get_workspace(int(d["workspace_id"]))
        d["workspace_name"] = ws["name"] if ws else "默认空间"
    return d


def save_task(payload: dict, user: dict | None = None, task_id: int | None = None) -> dict:
    name = (payload.get("name") or "").strip()
    if not name:
        raise ValueError("任务名称不能为空")
    ws_id = payload.get("workspace_id") or None
    folder_id = payload.get("folder_id") if payload.get("folder_id") not in ("", None) else None
    source_id = payload.get("source_id") or None
    engine = (payload.get("engine") or "doris").lower()
    database_name = (payload.get("database_name") or "").strip() or None

    if ws_id:
        ws = get_workspace(int(ws_id))
        if ws:
            source_id = ws.get("source_id")
            engine = ws.get("engine") or engine
            if not database_name:
                database_name = ws.get("database_name")

    layer = (payload.get("layer") or "DWD").upper()
    if layer not in ("ODS", "DWD", "DWS", "ADS"):
        layer = "DWD"
    edit_mode = (payload.get("edit_mode") or "canvas").lower()
    if edit_mode not in ("canvas", "sql"):
        edit_mode = "canvas"
    target_table = (payload.get("target_table") or "").strip() or None
    canvas = payload.get("canvas") or {"nodes": [], "edges": []}
    sql_text = (payload.get("sql_text") or "").strip()

    if edit_mode == "canvas" and canvas.get("nodes"):
        sql_text = compile_canvas_to_sql(
            canvas, target_table=target_table or "", layer=layer,
            engine=engine, database=database_name or "",
        )
    if not sql_text:
        raise ValueError("SQL 脚本为空（请配置画布节点或填写 SQL）")
    if _FORBIDDEN_SQL_RE.search(sql_text):
        raise ValueError("SQL 包含高危系统语句（DROP DATABASE / GRANT 等），已拦截")

    obj = {
        "workspace_id": int(ws_id) if ws_id else None,
        "folder_id": int(folder_id) if folder_id else None,
        "source_id": int(source_id) if source_id else None,
        "database_name": database_name,
        "name": name,
        "layer": layer,
        "engine": engine,
        "edit_mode": edit_mode,
        "description": (payload.get("description") or "").strip(),
        "target_table": target_table,
        "canvas_json": dumps(canvas),
        "sql_text": sql_text,
    }
    if task_id:
        sets = ", ".join(f"{k}=%s" for k in obj)
        execute(f"UPDATE dev_task SET {sets} WHERE id=%s", tuple(obj.values()) + (int(task_id),))
        return get_task(int(task_id))

    obj["user_id"] = (user or {}).get("id")
    obj["username"] = (user or {}).get("username") or "admin"
    tid = insert("dev_task", obj)
    return get_task(tid)


def move_task(task_id: int, folder_id: int | None) -> dict:
    execute(
        "UPDATE dev_task SET folder_id=%s WHERE id=%s",
        (int(folder_id) if folder_id else None, int(task_id)),
    )
    return get_task(int(task_id))


def delete_task(task_id: int) -> None:
    execute("DELETE FROM dev_task_run WHERE task_id=%s", (int(task_id),))
    execute("DELETE FROM dev_task WHERE id=%s", (int(task_id),))


def list_runs(task_id: int | None = None, limit: int = 30) -> list[dict]:
    lim = min(max(int(limit or 30), 1), 100)
    if task_id:
        rows = query("SELECT * FROM dev_task_run WHERE task_id=%s ORDER BY id DESC LIMIT %s", (int(task_id), lim))
    else:
        rows = query("SELECT * FROM dev_task_run ORDER BY id DESC LIMIT %s", (lim,))
    out = []
    for r in rows:
        d = row_to_dict(r)
        d["preview"] = loads(d.get("preview_json"), [])
        out.append(d)
    return out


# ---------------------------------------------------------------------------
# 多引擎 SQL 执行（Doris / MySQL / Hive）
# ---------------------------------------------------------------------------
def _split_sql_statements(sql_text: str) -> list[str]:
    lines = [ln for ln in (sql_text or "").splitlines() if not ln.strip().startswith("--")]
    blob = "\n".join(lines)
    return [s.strip() for s in blob.split(";") if s.strip()]


def _extract_preview_select(stmts: list[str]) -> str:
    last_sql = stmts[-1]
    m = re.search(r"\bAS\s+(SELECT[\s\S]+)$", last_sql, re.IGNORECASE)
    q_sql = m.group(1) if m else last_sql
    if not re.match(r"^\s*(SELECT|WITH)\b", q_sql, re.IGNORECASE):
        raise ValueError("试跑仅支持 SELECT 或 CREATE ... AS SELECT 语句")
    return q_sql


def _clean_rows(rows: list[dict]) -> list[dict]:
    out = []
    for row in (rows or [])[:30]:
        out.append({
            k: (str(v) if v is not None and not isinstance(v, (int, float, bool, str)) else v)
            for k, v in row.items()
        })
    return out


def _exec_jdbc_pymysql(conn, stmts: list[str], dry_run: bool, target_table: str) -> tuple[int, list[dict]]:
    affected = 0
    preview = []
    with conn.cursor() as cur:
        if dry_run:
            q_sql = _extract_preview_select(stmts)
            cur.execute(f"SELECT * FROM ({q_sql}) AS _dev_preview LIMIT 30")
            preview = cur.fetchall()
            affected = len(preview)
        else:
            for st in stmts:
                cur.execute(st)
                if cur.description:
                    preview = cur.fetchmany(30)
                    affected = len(preview)
                else:
                    affected = max(affected, cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0)
            conn.commit()
            if target_table and _QUALIFIED_IDENT_RE.match(target_table):
                try:
                    qt = _quote_table(target_table)
                    cur.execute(f"SELECT COUNT(*) AS c FROM {qt}")
                    c_row = cur.fetchone()
                    if c_row:
                        affected = int(c_row.get("c") or 0)
                    cur.execute(f"SELECT * FROM {qt} LIMIT 20")
                    preview = cur.fetchall()
                except Exception:
                    pass
    return affected, _clean_rows(preview)


def _hive_fetch_dicts(cur, limit: int = 30) -> list[dict]:
    if not cur.description:
        return []
    cols = [c[0].split(".")[-1] for c in cur.description]
    raw = cur.fetchmany(limit)
    return [dict(zip(cols, row)) for row in raw]


def _exec_hive(src: dict, database: str, stmts: list[str], dry_run: bool, target_table: str) -> tuple[int, list[dict]]:
    from pyhive import hive as pyhive_mod

    last_err = None
    for attempt in range(3):
        conn = None
        affected = 0
        preview = []
        try:
            conn = pyhive_mod.connect(
                host=src["host"], port=int(src.get("port") or 10000),
                username=src.get("username") or "hive", auth="NONE",
            )
            cur = conn.cursor()
            if database:
                cur.execute(f"USE `{_check_ident(database, '库名')}`")
            if dry_run:
                q_sql = _extract_preview_select(stmts).rstrip(";")
                if re.search(r"\bLIMIT\s+\d+\s*$", q_sql, re.IGNORECASE):
                    cur.execute(q_sql)
                else:
                    cur.execute(f"{q_sql}\nLIMIT 30")
                preview = _hive_fetch_dicts(cur, 30)
                affected = len(preview)
            else:
                for st in stmts:
                    cur.execute(st)
                    if cur.description:
                        preview = _hive_fetch_dicts(cur, 30)
                        affected = len(preview)
                if target_table and _QUALIFIED_IDENT_RE.match(target_table):
                    try:
                        qt = _quote_table(target_table, database if "." not in target_table else "")
                        cur.execute(f"SELECT COUNT(*) FROM {qt}")
                        c_row = cur.fetchone()
                        if c_row:
                            affected = int(c_row[0] or 0)
                        cur.execute(f"SELECT * FROM {qt} LIMIT 20")
                        preview = _hive_fetch_dicts(cur, 20)
                    except Exception:
                        pass
            return affected, _clean_rows(preview)
        except Exception as e:
            last_err = e
            msg = str(e)
            transient = any(
                k in msg
                for k in (
                    "TSocket read 0 bytes",
                    "Broken pipe",
                    "Connection reset",
                    "Could not connect",
                    "No route to host",
                    "Connection refused",
                    "EOF",
                )
            )
            # Hive 容器 JVM 崩溃后重启需要更久（schematool + HS2），短 sleep 不够
            if attempt < 2 and transient:
                time.sleep(8 * (attempt + 1))
                continue
            raise
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
    raise last_err


# ---------------------------------------------------------------------------
# SQL 语法检查（EXPLAIN 预检，带行号定位）
# ---------------------------------------------------------------------------
_CREATE_TBL_RE = re.compile(
    r"CREATE\s+(?:EXTERNAL\s+|TEMPORARY\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"]?(\w+)[`\"]?(?:\s*\.\s*[`\"]?(\w+)[`\"]?)?",
    re.IGNORECASE,
)
_CTAS_SELECT_RE = re.compile(r"\bAS\s+((?:SELECT|WITH)\b[\s\S]+)$", re.IGNORECASE)
_LINE_COL_RE = re.compile(r"\bline\s+(\d+)(?::(\d+)|,\s*column\s+(\d+))?", re.IGNORECASE)
_TBL_NOT_FOUND_RE = re.compile(r"Table not found\s+'?`?([\w.]+)`?'?", re.IGNORECASE)
_ERR_MSG_RE = re.compile(r"errorMessage=(['\"])(.*?)\1", re.DOTALL)


def _split_sql_with_lines(sql_text: str) -> list[tuple[str, int]]:
    """按分号拆分 SQL（忽略引号、反引号、行注释与块注释内的分号），返回 (语句, 起始行号) 列表。"""
    out: list[tuple[str, int]] = []
    buf: list[str] = []
    line = 1
    start_line = None
    quote = None
    i, n = 0, len(sql_text or "")
    text = sql_text or ""
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            if ch == "\n":
                line += 1
            i += 1
            continue
        if ch == "-" and nxt == "-":
            j = text.find("\n", i)
            i = n if j == -1 else j
            continue
        if ch == "/" and nxt == "*":
            j = text.find("*/", i + 2)
            j = n if j == -1 else j + 2
            line += text.count("\n", i, j)
            i = j
            continue
        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                out.append((stmt, start_line or line))
            buf, start_line = [], None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            quote = ch
        if not ch.isspace() and start_line is None:
            start_line = line
        if ch == "\n":
            line += 1
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        out.append((tail, start_line or line))
    return out


def _clean_engine_error(e: Exception) -> str:
    msg = str(e)
    m = _ERR_MSG_RE.search(msg)
    if m:
        msg = m.group(2)
    msg = msg.replace("Error while compiling statement: FAILED: ", "").strip()
    return msg[:400]


def check_sql(source_id: int | None, database: str | None, sql_text: str) -> dict:
    """对脚本逐条做语法/语义预检（Hive / MySQL / Doris 上执行 EXPLAIN，不会真正执行或改动数据）。

    - SELECT / WITH / INSERT 与 CREATE TABLE ... AS SELECT：通过引擎 EXPLAIN 校验；
    - 普通 CREATE/ALTER/DROP 等 DDL：无法在引擎中预检，仅做本地语法检查并标记为跳过；
    - 引用了本脚本中前序 CREATE 才会建出的表时，报错会标记为「依赖前序建表」，不计入错误。
    """
    info = _resolve_engine_conn(source_id, database)
    eng, db, src = info["engine"], info["database"], info["src"]
    stmts = _split_sql_with_lines(sql_text)
    if not stmts:
        return {"ok": True, "engine": eng, "checked": 0, "errors": [], "skipped": [], "deferred": [],
                "message": "脚本为空，无需检查"}

    created: set[str] = set()
    errors: list[dict] = []
    skipped: list[dict] = []
    deferred: list[dict] = []
    checked = 0
    conn = None
    try:
        if eng == "hive":
            from pyhive import hive as pyhive_mod
            conn = pyhive_mod.connect(
                host=src["host"], port=int(src.get("port") or 10000),
                username=src.get("username") or "hive", auth="NONE",
            )
            cur = conn.cursor()
            if db:
                cur.execute(f"USE `{_check_ident(db, '库名')}`")
        elif eng == "mysql":
            conn = source_service._open(src, database=db or None)
        else:
            conn = doris_service._conn(timeout=8)
            if db:
                with conn.cursor() as _c:
                    _c.execute(f"USE `{_check_ident(db, '库名')}`")

        for idx, (st, start_line) in enumerate(stmts, start=1):
            head = st.lstrip()
            kw = head.split(None, 1)[0].upper() if head else ""
            short = st.replace("\n", " ")[:120]

            check_body = None
            if kw == "CREATE":
                m = _CREATE_TBL_RE.search(st)
                if m:
                    created.add((m.group(2) or m.group(1)).lower())
                ctas = _CTAS_SELECT_RE.search(st)
                if ctas:
                    check_body = ctas.group(1)
                else:
                    skipped.append({"line": start_line, "statement": short, "reason": "建表 DDL 无法在引擎中预检，仅完成本地语法检查"})
                    continue
            elif kw in ("SELECT", "WITH", "INSERT", "FROM", "(") :
                check_body = st
            else:
                skipped.append({"line": start_line, "statement": short, "reason": f"{kw or '语句'} 语句不做预检"})
                continue

            checked += 1
            prefix = "EXPLAIN "
            try:
                c = conn.cursor()
                c.execute(prefix + check_body)
                try:
                    c.fetchall()
                except Exception:
                    pass
            except Exception as e:
                msg = _clean_engine_error(e)
                tm = _TBL_NOT_FOUND_RE.search(msg)
                if tm and tm.group(1).split(".")[-1].lower() in created:
                    deferred.append({"line": start_line, "statement": short,
                                     "reason": f"依赖本脚本中前序建表的表 {tm.group(1)}，需先执行建表语句后再检查"})
                    continue
                body_off = st.find(check_body)
                line_off = st[:body_off].count("\n") if body_off >= 0 else 0
                err_line, err_col = None, 1
                lm = _LINE_COL_RE.search(msg)
                if lm:
                    rel_line = int(lm.group(1))
                    col = int(lm.group(2) or lm.group(3) or 1)
                    if rel_line == 1 and body_off >= 0:
                        col = max(1, col - len(prefix))
                    err_line = start_line + line_off + (rel_line - 1)
                    err_col = col
                errors.append({
                    "line": err_line or start_line,
                    "col": err_col,
                    "message": msg,
                    "statement_index": idx,
                    "statement": short,
                })
    except ValueError:
        raise
    except Exception as e:
        raise RuntimeError(f"连接 {eng} 引擎失败，无法完成预检: {str(e)[:300]}")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    if errors:
        message = f"发现 {len(errors)} 处语法/语义错误"
    else:
        message = f"检查通过：{checked} 条语句已在 {eng} 引擎预检"
    return {
        "ok": len(errors) == 0,
        "engine": eng,
        "checked": checked,
        "errors": errors,
        "skipped": skipped,
        "deferred": deferred,
        "message": message,
    }


def run_task(task_id: int, trigger_by: str = "manual", dry_run: bool = False) -> dict:
    """按任务绑定引擎（Doris / MySQL / Hive）执行 SQL 或画布编译结果。"""
    task = get_task(task_id)
    if not task:
        raise ValueError("数据开发任务不存在")
    sql_text = (task.get("sql_text") or "").strip()
    if not sql_text:
        raise ValueError("任务 SQL 为空")
    if _FORBIDDEN_SQL_RE.search(sql_text):
        raise ValueError("SQL 包含高危语句，已拦截")

    info = _resolve_engine_conn(task.get("source_id"), task.get("database_name"))
    eng = info["engine"]
    db = info["database"]

    t0 = time.time()
    run_id = insert("dev_task_run", {
        "task_id": int(task_id),
        "workspace_id": task.get("workspace_id"),
        "engine": eng,
        "task_name": task.get("name"),
        "status": "RUNNING",
        "sql_executed": sql_text,
        "trigger_by": f"{trigger_by}:preview" if dry_run else trigger_by,
    })
    if not dry_run:
        execute("UPDATE dev_task SET last_status='RUNNING', last_run_time=CURRENT_TIMESTAMP WHERE id=%s", (int(task_id),))

    try:
        stmts = _split_sql_statements(sql_text)
        tgt = (task.get("target_table") or "").strip()
        if eng == "doris":
            conn = doris_service._conn(timeout=30)
            try:
                affected, clean_preview = _exec_jdbc_pymysql(conn, stmts, dry_run, tgt)
            finally:
                conn.close()
        elif eng == "mysql":
            src = info["src"]
            conn = pymysql.connect(
                host=src["host"], port=int(src.get("port") or 3306),
                user=src.get("username") or "root", password=src.get("password") or "",
                database=db or None, charset="utf8mb4", connect_timeout=15, read_timeout=120,
                cursorclass=pymysql.cursors.DictCursor,
            )
            try:
                affected, clean_preview = _exec_jdbc_pymysql(conn, stmts, dry_run, tgt)
            finally:
                conn.close()
        else:
            affected, clean_preview = _exec_hive(info["src"], db, stmts, dry_run, tgt)

        elapsed_ms = int((time.time() - t0) * 1000)
        execute(
            "UPDATE dev_task_run SET status='SUCCESS', affected_rows=%s, preview_json=%s, elapsed_ms=%s, end_time=CURRENT_TIMESTAMP WHERE id=%s",
            (affected, dumps(clean_preview), elapsed_ms, run_id),
        )
        if not dry_run:
            execute(
                "UPDATE dev_task SET last_status='SUCCESS', last_rows=%s, last_run_time=CURRENT_TIMESTAMP WHERE id=%s",
                (affected, int(task_id)),
            )
        rec = row_to_dict(query("SELECT * FROM dev_task_run WHERE id=%s", (run_id,), one=True))
        rec["preview"] = clean_preview
        return rec
    except Exception as e:
        elapsed_ms = int((time.time() - t0) * 1000)
        execute(
            "UPDATE dev_task_run SET status='FAILED', elapsed_ms=%s, error_msg=%s, end_time=CURRENT_TIMESTAMP WHERE id=%s",
            (elapsed_ms, str(e)[:600], run_id),
        )
        if not dry_run:
            execute("UPDATE dev_task SET last_status='FAILED', last_run_time=CURRENT_TIMESTAMP WHERE id=%s", (int(task_id),))
        rec = row_to_dict(query("SELECT * FROM dev_task_run WHERE id=%s", (run_id,), one=True))
        rec["preview"] = []
        return rec
