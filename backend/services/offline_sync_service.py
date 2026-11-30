# -*- coding: utf-8 -*-
"""离线数据同步服务（DataX: MySQL -> Hadoop HDFS / Doris）。

提供：
1. Hadoop HDFS / DataX 集群健康探测与 WebHDFS 目录/文件预览；
2. 源 MySQL 库表元数据读取与字段类型映射；
3. 向导配置 -> 标准 DataX JSON 生成（同时支持脚本模式直接编辑 JSON）；
4. 调用 DataX 容器执行离线同步，解析读写行数与耗时并持久化运行日志。
"""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

import pymysql

from config import STORAGE_DIR
from services import datax_plugins as dxp, doris_service, source_service
from utils.db import execute, insert, query
from utils.jsonx import dumps, loads, row_to_dict

HDFS_WEBHDFS_URL = (os.environ.get("HDFS_WEBHDFS_URL") or "http://192.168.139.10:9870").rstrip("/")
HDFS_DEFAULT_FS = (os.environ.get("HDFS_DEFAULT_FS") or "hdfs://namenode:9000").rstrip("/")
HDFS_USER = os.environ.get("HDFS_USER") or "hadoop"
DATAX_CONTAINER = os.environ.get("DATAX_CONTAINER") or "offline-datax"
DATAX_JVM = os.environ.get("DATAX_JVM") or "-Xms128m -Xmx512m"

# 源 MySQL（默认指向实时数仓的 realtime-mysql，DataX 容器内用容器名访问）
DEFAULT_SRC_MYSQL_HOST_LOCAL = os.environ.get("RT_MYSQL_HOST") or "127.0.0.1"
DEFAULT_SRC_MYSQL_PORT_LOCAL = int(os.environ.get("RT_MYSQL_PORT") or 3307)
DEFAULT_SRC_MYSQL_HOST_IN_DOCKER = os.environ.get("DATAX_MYSQL_HOST") or "realtime-mysql"
DEFAULT_SRC_MYSQL_PORT_IN_DOCKER = int(os.environ.get("DATAX_MYSQL_PORT") or 3306)
DEFAULT_SRC_MYSQL_USER = os.environ.get("RT_MYSQL_USER") or "root"
DEFAULT_SRC_MYSQL_PASSWORD = os.environ.get("RT_MYSQL_PASSWORD") or "root123"
DEFAULT_SRC_MYSQL_DB = os.environ.get("RT_MYSQL_DATABASE") or "ecommerce"


def _ssh_creds() -> tuple[str, str, str] | None:
    """获取用于远端执行 DataX 容器的 SSH 凭据（仅本地开发桥接服务器时使用）。"""
    host = os.environ.get("OFFLINE_SSH_HOST") or ""
    user = os.environ.get("OFFLINE_SSH_USER") or ""
    pwd = os.environ.get("OFFLINE_SSH_PASSWORD") or ""
    if host and user and pwd:
        return host, user, pwd
    helper = r"C:\Users\shita\AppData\Local\Temp\duck_realtime_upload.py"
    if os.path.exists(helper):
        try:
            txt = open(helper, encoding="utf-8").read()
            h = re.search(r'HOST\s*=\s*"([^"]+)"', txt)
            u = re.search(r'USER\s*=\s*"([^"]+)"', txt)
            p = re.search(r'PASSWORD\s*=\s*"([^"]+)"', txt)
            if h and u and p:
                return h.group(1), u.group(1), p.group(1)
        except Exception:
            pass
    return None


def _run_in_datax_container(shell_cmd: str, stdin_text: str | None = None, timeout: int = 180) -> tuple[int, str, str]:
    """在 DataX 容器内执行命令：优先本机 docker exec，回退到 SSH 桥接服务器。"""
    # 1. 本机直接有 docker 且容器在本地运行
    try:
        chk = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", DATAX_CONTAINER],
            capture_output=True, text=True, timeout=4,
        )
        if chk.returncode == 0 and chk.stdout.strip() == "true":
            proc = subprocess.run(
                ["docker", "exec", "-i", DATAX_CONTAINER, "bash", "-c", shell_cmd],
                input=stdin_text, capture_output=True, text=True, timeout=timeout,
            )
            return proc.returncode, proc.stdout, proc.stderr
    except Exception:
        pass

    # 2. SSH 桥接到服务器上的 offline-datax 容器
    creds = _ssh_creds()
    if not creds:
        raise RuntimeError("未检测到本地 DataX 容器，且未配置远端 OFFLINE_SSH_HOST")
    import paramiko

    host, user, pwd = creds
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(host, username=user, password=pwd, timeout=15, allow_agent=False, look_for_keys=False)
    try:
        full_cmd = f"docker exec -i {DATAX_CONTAINER} bash -c {json.dumps(shell_cmd)}"
        stdin, stdout, stderr = client.exec_command(full_cmd, timeout=timeout)
        if stdin_text is not None:
            stdin.write(stdin_text)
            stdin.channel.shutdown_write()
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        rc = stdout.channel.recv_exit_status()
        return rc, out, err
    finally:
        client.close()


# ---------------------------------------------------------------------------
# WebHDFS 客户端
# ---------------------------------------------------------------------------
def _webhdfs_request(path: str, op: str, method: str = "GET", params: dict | None = None, timeout: int = 10):
    clean = "/" + (path or "/").lstrip("/")
    q = {"op": op, "user.name": HDFS_USER}
    if params:
        q.update(params)
    url = f"{HDFS_WEBHDFS_URL}/webhdfs/v1{urllib.parse.quote(clean)}?{urllib.parse.urlencode(q)}"
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        try:
            return json.loads(raw)
        except Exception:
            return raw


def hdfs_mkdir(path: str) -> bool:
    try:
        res = _webhdfs_request(path, "MKDIRS", method="PUT")
        return bool(isinstance(res, dict) and res.get("boolean"))
    except Exception:
        return False


def hdfs_delete(path: str, recursive: bool = True) -> bool:
    try:
        res = _webhdfs_request(path, "DELETE", method="DELETE", params={"recursive": "true" if recursive else "false"})
        return bool(isinstance(res, dict) and res.get("boolean"))
    except Exception:
        return False


def list_hdfs_dir(path: str = "/warehouse") -> dict:
    clean = "/" + (path or "/").lstrip("/")
    try:
        res = _webhdfs_request(clean, "LISTSTATUS", method="GET")
        statuses = (res or {}).get("FileStatuses", {}).get("FileStatus") or []
        items = [
            {
                "name": s.get("pathSuffix"),
                "path": (clean.rstrip("/") + "/" + s.get("pathSuffix")) if clean != "/" else ("/" + s.get("pathSuffix")),
                "type": s.get("type"),
                "length": s.get("length") or 0,
                "modificationTime": s.get("modificationTime"),
                "replication": s.get("replication"),
            }
            for s in statuses
        ]
        items.sort(key=lambda x: (0 if x["type"] == "DIRECTORY" else 1, x["name"]))
        return {"ok": True, "path": clean, "items": items}
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"ok": True, "path": clean, "items": [], "note": "目录尚未创建"}
        return {"ok": False, "path": clean, "items": [], "error": f"HTTP {e.code}"}
    except Exception as e:
        return {"ok": False, "path": clean, "items": [], "error": str(e)}


def preview_hdfs_file(path: str, max_bytes: int = 8192) -> dict:
    """预览 HDFS 文本文件内容（通过 DataX 容器或 WebHDFS 重定向读取前 8KB）。"""
    clean = "/" + (path or "/").lstrip("/")
    # WebHDFS OPEN 会 307 重定向到容器内 datanode hostname，因此直接用 WebHDFS 替换 host 或容器 curl 更稳
    q = urllib.parse.urlencode({"op": "OPEN", "user.name": HDFS_USER, "length": str(max_bytes)})
    url = f"{HDFS_WEBHDFS_URL}/webhdfs/v1{urllib.parse.quote(clean)}?{q}"
    try:
        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(url, timeout=8) as resp:
                txt = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as he:
            if he.code in (301, 302, 307, 308) and he.headers.get("Location"):
                loc = he.headers["Location"]
                parsed = urllib.parse.urlparse(loc)
                web_host = urllib.parse.urlparse(HDFS_WEBHDFS_URL).hostname
                # 如果 datanode 端口 9864 仅本机监听，则通过 DataX 容器内 curl 读取
                rc, out, err = _run_in_datax_container(f"curl -fsSL {json.dumps(loc)}", timeout=15)
                if rc == 0:
                    txt = out
                else:
                    fixed = parsed._replace(netloc=f"{web_host}:{parsed.port or 9864}").geturl()
                    with urllib.request.urlopen(fixed, timeout=8) as r2:
                        txt = r2.read().decode("utf-8", errors="replace")
            else:
                raise
        lines = txt.splitlines()[:50]
        return {"ok": True, "path": clean, "lines": lines, "total_preview_lines": len(lines)}
    except Exception as e:
        return {"ok": False, "path": clean, "lines": [], "error": str(e)}


def cluster_status() -> dict:
    """探测 Hadoop HDFS、DataX 容器与 DolphinScheduler 集群状态。"""
    hdfs_ok, hdfs_msg = False, ""
    try:
        res = _webhdfs_request("/", "GETFILESTATUS", timeout=5)
        if isinstance(res, dict) and res.get("FileStatus"):
            hdfs_ok = True
            hdfs_msg = f"WebHDFS 正常 ({HDFS_WEBHDFS_URL})"
    except Exception as e:
        hdfs_msg = f"不可达: {e}"

    datax_ok, datax_msg = False, ""
    try:
        rc, out, err = _run_in_datax_container("test -f /opt/datax/bin/datax.py && echo DATAX_READY", timeout=10)
        if rc == 0 and "DATAX_READY" in out:
            datax_ok = True
            datax_msg = f"容器 {DATAX_CONTAINER} 就绪"
        else:
            datax_msg = (err or out or "未就绪").strip()[:120]
    except Exception as e:
        datax_msg = str(e)[:120]

    return {
        "hdfs": {"ok": hdfs_ok, "url": HDFS_WEBHDFS_URL, "default_fs": HDFS_DEFAULT_FS, "message": hdfs_msg},
        "datax": {"ok": datax_ok, "container": DATAX_CONTAINER, "message": datax_msg},
    }


# ---------------------------------------------------------------------------
# 源 MySQL 元数据与类型映射
# ---------------------------------------------------------------------------
def _resolve_source_conn(source_id: int | None = None) -> dict:
    """解析源 MySQL 连接信息（优先使用指定 source_id，其次复用 data_source 中已配置的 MySQL 源）。"""
    row = None
    if source_id:
        row = source_service.get_source(int(source_id), with_secret=True)
    if not row:
        r = query(
            "SELECT id FROM data_source WHERE LOWER(engine)='mysql' AND status=1 "
            "ORDER BY CASE WHEN port=3307 OR database_name=%s THEN 0 ELSE 1 END, id DESC LIMIT 1",
            (DEFAULT_SRC_MYSQL_DB,),
            one=True,
        )
        if r:
            row = source_service.get_source(int(r["id"]), with_secret=True)
    if row:
        host = row.get("host") or DEFAULT_SRC_MYSQL_HOST_LOCAL
        port = int(row.get("port") or 3306)
        docker_host = DEFAULT_SRC_MYSQL_HOST_IN_DOCKER if host in ("127.0.0.1", "localhost") and port == 3307 else host
        docker_port = DEFAULT_SRC_MYSQL_PORT_IN_DOCKER if docker_host == DEFAULT_SRC_MYSQL_HOST_IN_DOCKER else port
        return {
            "local_host": host,
            "local_port": port,
            "docker_host": docker_host,
            "docker_port": docker_port,
            "username": row.get("username") or DEFAULT_SRC_MYSQL_USER,
            "password": row.get("password") or row.get("db_password") or DEFAULT_SRC_MYSQL_PASSWORD,
            "database": row.get("database_name") or DEFAULT_SRC_MYSQL_DB,
        }
    return {
        "local_host": DEFAULT_SRC_MYSQL_HOST_LOCAL,
        "local_port": DEFAULT_SRC_MYSQL_PORT_LOCAL,
        "docker_host": DEFAULT_SRC_MYSQL_HOST_IN_DOCKER,
        "docker_port": DEFAULT_SRC_MYSQL_PORT_IN_DOCKER,
        "username": DEFAULT_SRC_MYSQL_USER,
        "password": DEFAULT_SRC_MYSQL_PASSWORD,
        "database": DEFAULT_SRC_MYSQL_DB,
    }


def list_source_tables(source_id: int | None = None, database: str | None = None) -> dict:
    src = source_service.get_source(int(source_id), with_secret=True) if source_id else None
    eng = ((src or {}).get("engine") or "mysql").lower().strip()
    if src and eng not in ("mysql", "mariadb"):
        db_name = database or src.get("database_name") or ("default" if eng == "hive" else "/warehouse")
        res = source_service.list_tables(int(source_id), [db_name])
        tables = [
            {
                "table_name": it.get("table"),
                "table_rows": it.get("rows") or 0,
                "table_comment": it.get("comment") or "",
            }
            for it in (res.get("items") or [])
        ]
        return {"database": db_name, "tables": tables}
    cfg = _resolve_source_conn(source_id)
    db_name = database or cfg["database"]
    conn = pymysql.connect(
        host=cfg["local_host"], port=cfg["local_port"],
        user=cfg["username"], password=cfg["password"],
        database=db_name, charset="utf8mb4", connect_timeout=6,
        cursorclass=pymysql.cursors.DictCursor,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT TABLE_NAME AS table_name, TABLE_ROWS AS table_rows, TABLE_COMMENT AS table_comment "
                "FROM information_schema.tables WHERE TABLE_SCHEMA=%s ORDER BY TABLE_NAME",
                (db_name,),
            )
            tables = cur.fetchall()
        return {"database": db_name, "tables": tables}
    finally:
        conn.close()


def _engine_of(source_id: int | None) -> str:
    """返回源数据源引擎；未指定则视为默认业务 MySQL。"""
    if not source_id:
        return "mysql"
    src = source_service.get_source(int(source_id), with_secret=False)
    return ((src or {}).get("engine") or "mysql").lower().strip()


def _hive_table_meta(source_id: int | None, database: str, table: str) -> dict:
    """读取 Hive 表的 HDFS 位置与字段分隔符（DESCRIBE FORMATTED）。"""
    from pyhive import hive as pyhive_mod
    src = source_service.get_source(int(source_id), with_secret=True)
    conn = pyhive_mod.connect(
        host=src["host"], port=int(src.get("port") or 10000),
        username=src.get("username") or "hive", auth="NONE",
    )
    location, delim = "", None
    try:
        cur = conn.cursor()
        cur.execute(f"DESCRIBE FORMATTED `{database}`.`{table}`")
        for r in cur.fetchall():
            key = (r[0] or "").strip()
            val = r[1] if len(r) > 1 and r[1] is not None else ""
            if key == "Location:":
                location = str(val).strip()
            elif key == "field.delim":
                if val in ("\t", "\\t"):
                    delim = "\t"
                elif val == "":
                    delim = "\x01"
                else:
                    delim = str(val)
    finally:
        conn.close()
    if not location:
        raise ValueError(f"无法获取 Hive 表 {database}.{table} 的 HDFS 位置")
    path = re.sub(r"^hdfs://[^/]+", "", location)
    return {"path": path, "delimiter": delim if delim is not None else "\t"}


def get_source_columns(source_id: int | None, database: str, table: str, target_type: str = "hdfs") -> list[dict]:
    src = source_service.get_source(int(source_id), with_secret=True) if source_id else None
    eng = ((src or {}).get("engine") or "mysql").lower().strip()
    if src and eng == "hive":
        from pyhive import hive as pyhive_mod
        db_name = database or src.get("database_name") or "default"
        conn = pyhive_mod.connect(
            host=src["host"], port=int(src.get("port") or 10000),
            username=src.get("username") or "hive", auth="NONE",
        )
        try:
            cur = conn.cursor()
            cur.execute(f"DESCRIBE `{db_name}`.`{table}`")
            cols = []
            for r in cur.fetchall():
                cname = (r[0] or "").strip()
                if not cname or cname.startswith("#"):
                    break
                ctype = (r[1] or "string").strip()
                cols.append({
                    "src": cname,
                    "src_type": ctype,
                    "dst": cname,
                    "dst_type": dxp.default_target_type(dxp.canonical_of("hive", ctype), target_type),
                    "comment": (r[2] or "").strip() if len(r) > 2 else "",
                    "is_pk": False,
                    "enabled": True,
                })
            return cols
        finally:
            conn.close()
    if src and eng not in ("mysql", "mariadb", "doris"):
        return []
    cfg = _resolve_source_conn(source_id)
    db_name = database or cfg["database"]
    conn = pymysql.connect(
        host=cfg["local_host"], port=cfg["local_port"],
        user=cfg["username"], password=cfg["password"],
        database=db_name, charset="utf8mb4", connect_timeout=6,
        cursorclass=pymysql.cursors.DictCursor,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COLUMN_NAME AS name, DATA_TYPE AS data_type, COLUMN_TYPE AS column_type, "
                "COLUMN_COMMENT AS comment, COLUMN_KEY AS col_key "
                "FROM information_schema.columns WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s "
                "ORDER BY ORDINAL_POSITION",
                (db_name, table),
            )
            rows = cur.fetchall()
        return [
            {
                "src": r["name"],
                "src_type": r["data_type"],
                "dst": r["name"],
                "dst_type": dxp.default_target_type(dxp.canonical_of(eng, r["data_type"]), target_type),
                "comment": r.get("comment") or "",
                "is_pk": r.get("col_key") == "PRI",
                "enabled": True,
            }
            for r in rows
        ]
    finally:
        conn.close()


def _parse_hive_target(target_path: str, fallback_table: str) -> tuple[str, str, str]:
    """解析 Hive 目标（支持 db.table 或 table），返回 (db, table, hdfs_path)。"""
    raw = (target_path or "").strip().strip("/")
    if "." in raw and not raw.startswith("warehouse"):
        db, tbl = raw.split(".", 1)
    else:
        db, tbl = "ods", (raw or f"ods_{fallback_table}")
    db = db.strip() or "ods"
    tbl = tbl.strip() or f"ods_{fallback_table}"
    hdfs_path = f"/warehouse/{db}.db/{tbl}"
    return db, tbl, hdfs_path


def _register_hive_table(task: dict, hdfs_path: str) -> str:
    """同步写入 HDFS 后，在 Hive 中按需建库建外部表（已存在则跳过），保证 Hive 与 HDFS 同步可见。"""
    from pyhive import hive as pyhive_mod
    hive_row = query(
        "SELECT id FROM data_source WHERE LOWER(engine)='hive' AND status=1 ORDER BY id DESC LIMIT 1",
        one=True,
    )
    hsrc = source_service.get_source(int(hive_row["id"]), with_secret=True) if hive_row else None
    host = (hsrc or {}).get("host") or HDFS_HOST
    port = int((hsrc or {}).get("port") or 10000)
    user = (hsrc or {}).get("username") or "hive"

    db, tbl, _ = _parse_hive_target(task.get("target_path") or "", task.get("source_table") or "synced")
    cols = [c for c in (task.get("columns") or []) if c.get("enabled", True)]
    col_defs = ", ".join(
        f"`{c.get('dst') or c['src']}` {dxp.hive_ddl_type(c.get('dst_type') or 'string')}"
        for c in cols
    ) or "`col1` STRING"
    file_type = (task.get("file_type") or "text").lower()
    if file_type == "orc":
        fmt = "STORED AS ORC"
    else:
        fmt = "ROW FORMAT DELIMITED FIELDS TERMINATED BY '\\t' STORED AS TEXTFILE"

    conn = pyhive_mod.connect(host=host, port=port, username=user, auth="NONE")
    try:
        cur = conn.cursor()
        cur.execute(f"CREATE DATABASE IF NOT EXISTS `{db}` LOCATION '{HDFS_DEFAULT_FS}/warehouse/{db}.db'")
        cur.execute(
            f"CREATE EXTERNAL TABLE IF NOT EXISTS `{db}`.`{tbl}` ({col_defs}) "
            f"{fmt} LOCATION '{HDFS_DEFAULT_FS}{hdfs_path}'"
        )
        # 表已存在时 IF NOT EXISTS 会跳过，此处校验 Location 与本次 DataX 写入路径是否一致，不一致则对齐（外部表仅修改元数据，不删数据）
        target_loc = f"{HDFS_DEFAULT_FS}{hdfs_path}"
        cur.execute(f"DESCRIBE FORMATTED `{db}`.`{tbl}`")
        cur_loc = ""
        for r in cur.fetchall() or []:
            if str(r[0] or "").strip().lower().startswith("location"):
                cur_loc = str(r[1] or "").strip()
                break
        relocated = False
        if cur_loc and cur_loc.rstrip("/") != target_loc.rstrip("/"):
            cur.execute(f"ALTER TABLE `{db}`.`{tbl}` SET LOCATION '{target_loc}'")
            relocated = True
    finally:
        conn.close()
    action = f"已将表位置由 {cur_loc} 对齐到写入路径" if relocated else "已就绪（位置一致）"
    return f"Hive 外部表 `{db}`.`{tbl}` {action} -> {target_loc}"



# ---------------------------------------------------------------------------
# DataX JSON 生成
# ---------------------------------------------------------------------------
_DATAX_SECRET_FILE = os.path.join(STORAGE_DIR, "secrets", "datax_writer.secret")


def _datax_writer_password() -> str:
    """专用写入账号口令：优先环境变量 DORIS_DATAX_PASSWORD；否则使用 storage/ 下持久化的随机口令（不入库）。"""
    env_pwd = os.environ.get("DORIS_DATAX_PASSWORD")
    if env_pwd:
        return env_pwd
    if os.path.exists(_DATAX_SECRET_FILE):
        with open(_DATAX_SECRET_FILE, "r", encoding="utf-8") as f:
            saved = f.read().strip()
        if saved:
            return saved
    pwd = secrets.token_urlsafe(18)
    os.makedirs(os.path.dirname(_DATAX_SECRET_FILE), exist_ok=True)
    with open(_DATAX_SECRET_FILE, "w", encoding="utf-8") as f:
        f.write(pwd)
    return pwd


def _resolve_doris_writer_creds() -> tuple[str, str]:
    """DataX mysqlwriter 要求 password 不可为空字符串；若 Doris 默认 root 无密码则自动创建专用账号。"""
    if doris_service.DORIS_PASSWORD:
        return doris_service.DORIS_USER, doris_service.DORIS_PASSWORD
    u = os.environ.get("DORIS_DATAX_USER") or "datax_writer"
    p = _datax_writer_password()
    try:
        conn = doris_service._conn(timeout=8)
        try:
            with conn.cursor() as cur:
                cur.execute(f"CREATE USER IF NOT EXISTS '{u}'@'%' IDENTIFIED BY '{p}'")
                # 保证 Doris 中的口令与本地保存的口令一致（幂等）
                cur.execute(f"ALTER USER '{u}'@'%' IDENTIFIED BY '{p}'")
                cur.execute(f"GRANT ALL ON `{doris_service.DORIS_DATABASE}`.* TO '{u}'@'%'")
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass
    return u, p


def build_datax_json(task: dict, mask_secret: bool = False) -> dict:
    """按源/目标分派 Reader/Writer 插件生成 DataX Job JSON（结构对齐 DataX Web 的 build / buildHive）。"""
    src_engine = _engine_of(task.get("source_id"))
    table = task.get("source_table") or ""
    all_cols = task.get("columns") or []
    cols = [c for c in all_cols if c.get("enabled", True)]
    if not cols:
        raise ValueError("请至少勾选一个同步字段")

    # ---- Reader：按源引擎分派 ----
    if src_engine in ("mysql", "mariadb", "doris"):
        cfg = _resolve_source_conn(task.get("source_id"))
        db_name = task.get("source_db") or cfg["database"]
        where_parts = []
        if (task.get("where_clause") or "").strip():
            where_parts.append(f"({task['where_clause'].strip()})")
        if task.get("sync_mode") == "incremental" and (task.get("incremental_col") or "").strip():
            col = task["incremental_col"].strip()
            if not where_parts:
                where_parts.append(f"`{col}` IS NOT NULL")
        jdbc_url = (
            f"jdbc:mysql://{cfg['docker_host']}:{cfg['docker_port']}/{db_name}"
            "?useUnicode=true&characterEncoding=utf8&useSSL=false&allowPublicKeyRetrieval=true&serverTimezone=Asia/Shanghai"
        )
        reader = dxp.build_mysql_reader(
            username=cfg["username"],
            password="******" if mask_secret else cfg["password"],
            columns=[c["src"] for c in cols],
            jdbc_url=jdbc_url,
            table=table,
            where=" AND ".join(where_parts) or None,
        )
    elif src_engine == "hive":
        if (task.get("where_clause") or "").strip() or task.get("sync_mode") == "incremental":
            raise ValueError("Hive 源当前通过 hdfsreader 按文件读取，暂不支持 WHERE 过滤与增量同步，请改为全量")
        meta = _hive_table_meta(task.get("source_id"), task.get("source_db") or "default", table)
        # index 取字段在源表中的原始位置（含未勾选列），与 HDFS 文件列严格对齐
        reader_cols = [
            {"index": i, "type": dxp.hdfs_reader_type(dxp.canonical_of("hive", c.get("src_type")))}
            for i, c in enumerate(all_cols) if c.get("enabled", True)
        ]
        reader = dxp.build_hdfs_reader(
            path=f"{meta['path']}/*",
            default_fs=HDFS_DEFAULT_FS,
            delimiter=meta["delimiter"],
            columns=reader_cols,
        )
    else:
        raise ValueError(f"当前 DataX 镜像未内置 {src_engine} 读取插件，请先扩展镜像或选择 MySQL / Hive 源")

    # ---- Writer：按目标分派 ----
    target_type = (task.get("target_type") or "hdfs").lower()
    if target_type in ("hdfs", "hive"):
        bizdate = datetime.now().strftime("%Y%m%d")
        if target_type == "hive":
            _, _, raw_path = _parse_hive_target(task.get("target_path") or "", table)
        else:
            raw_path = (task.get("target_path") or f"/warehouse/ods/ods_{table}").replace("${bizdate}", bizdate)
            raw_path = "/" + raw_path.lstrip("/")
        file_type = (task.get("file_type") or "text").lower()
        if file_type not in ("text", "orc"):
            file_type = "text"
        writer = dxp.build_hdfs_writer(
            default_fs=HDFS_DEFAULT_FS,
            file_type=file_type,
            path=raw_path,
            file_name=f"{table}_{bizdate}",
            columns=[
                {"name": c.get("dst") or c["src"], "type": dxp.hdfs_writer_type(c.get("dst_type") or "string", file_type)}
                for c in cols
            ],
            write_mode=task.get("write_mode") or "truncate",
            delimiter="\t" if file_type == "text" else ",",
        )
    else:
        doris_user, doris_pwd = _resolve_doris_writer_creds()
        doris_url = (
            f"jdbc:mysql://doris-fe:9030/{doris_service.DORIS_DATABASE}"
            "?useUnicode=true&characterEncoding=utf8&useSSL=false"
        )
        writer = dxp.build_mysql_writer(
            username=doris_user,
            password="******" if mask_secret else doris_pwd,
            columns=[c.get("dst") or c["src"] for c in cols],
            jdbc_url=doris_url,
            table=task.get("target_path") or f"ods_{table}",
        )

    return {
        "job": {
            "setting": {
                "speed": {"channel": max(1, min(int(task.get("channel_num") or 1), 4))},
                "errorLimit": {"record": 0, "percentage": 0.02},
            },
            "content": [{"reader": reader, "writer": writer}],
        }
    }


# ---------------------------------------------------------------------------
# 任务 CRUD 与真实执行
# ---------------------------------------------------------------------------
def _serialize_task(r: dict) -> dict:
    d = row_to_dict(r)
    d["columns"] = loads(d.get("columns_json"), [])
    d["category"] = (d.get("category") or "").strip()
    return d


def list_tasks() -> list[dict]:
    return [_serialize_task(r) for r in query("SELECT * FROM offline_sync_task ORDER BY id DESC")]


def get_task(task_id: int) -> dict | None:
    r = query("SELECT * FROM offline_sync_task WHERE id=%s", (int(task_id),), one=True)
    return _serialize_task(r) if r else None


def save_task(payload: dict, user: dict | None = None, task_id: int | None = None) -> dict:
    name = (payload.get("name") or "").strip()
    source_table = (payload.get("source_table") or "").strip()
    target_path = (payload.get("target_path") or "").strip()
    if not name or not source_table or not target_path:
        raise ValueError("任务名称、源表与目标路径/表名不能为空")

    cols = payload.get("columns") or []
    edit_mode = (payload.get("edit_mode") or "wizard").lower()
    task_obj = {
        "name": name,
        "category": (payload.get("category") or "").strip()[:64],
        "description": (payload.get("description") or "").strip(),
        "source_id": payload.get("source_id") or None,
        "source_db": (payload.get("source_db") or DEFAULT_SRC_MYSQL_DB).strip(),
        "source_table": source_table,
        "target_type": (payload.get("target_type") or "hdfs").lower(),
        "target_path": target_path,
        "file_type": (payload.get("file_type") or "text").lower(),
        "write_mode": (payload.get("write_mode") or "truncate").lower(),
        "sync_mode": (payload.get("sync_mode") or "full").lower(),
        "incremental_col": (payload.get("incremental_col") or "").strip() or None,
        "where_clause": (payload.get("where_clause") or "").strip() or None,
        "columns_json": dumps(cols),
        "channel_num": max(1, min(int(payload.get("channel_num") or 1), 4)),
        "edit_mode": edit_mode,
    }
    if edit_mode == "json" and (payload.get("datax_json") or "").strip():
        json.loads(payload["datax_json"])  # 校验合法 JSON
        task_obj["datax_json"] = payload["datax_json"]
    else:
        preview = build_datax_json({**task_obj, "columns": cols}, mask_secret=True)
        task_obj["datax_json"] = json.dumps(preview, ensure_ascii=False, indent=2)

    if task_id:
        sets = ", ".join(f"{k}=%s" for k in task_obj)
        execute(f"UPDATE offline_sync_task SET {sets} WHERE id=%s", tuple(task_obj.values()) + (int(task_id),))
        return get_task(int(task_id))

    task_obj["user_id"] = (user or {}).get("id")
    task_obj["username"] = (user or {}).get("username") or "admin"
    tid = insert("offline_sync_task", task_obj)
    return get_task(tid)


def delete_task(task_id: int) -> None:
    execute("DELETE FROM offline_sync_run WHERE task_id=%s", (int(task_id),))
    execute("DELETE FROM offline_sync_task WHERE id=%s", (int(task_id),))


def list_runs(task_id: int | None = None, limit: int = 30) -> list[dict]:
    lim = min(max(int(limit or 30), 1), 100)
    if task_id:
        rows = query("SELECT * FROM offline_sync_run WHERE task_id=%s ORDER BY id DESC LIMIT %s", (int(task_id), lim))
    else:
        rows = query("SELECT * FROM offline_sync_run ORDER BY id DESC LIMIT %s", (lim,))
    return [row_to_dict(r) for r in rows]


def _parse_datax_stats(log_text: str) -> tuple[int, int, int]:
    """从 DataX 标准日志解析总读出记录数、失败数。"""
    read_rows, err_rows = 0, 0
    m1 = re.search(r"读出记录总数\s*:\s*(\d+)", log_text)
    if m1:
        read_rows = int(m1.group(1))
    m2 = re.search(r"读写失败总数\s*:\s*(\d+)", log_text)
    if m2:
        err_rows = int(m2.group(1))
    return read_rows, max(0, read_rows - err_rows), err_rows


def run_sync_task(task_id: int, trigger_by: str = "manual") -> dict:
    """真正触发 DataX 容器执行 MySQL -> Hadoop HDFS / Doris 离线同步。"""
    task = get_task(task_id)
    if not task:
        raise ValueError("离线同步任务不存在")

    t0 = time.time()
    # 构造带真实密码的执行 JSON
    if task.get("edit_mode") == "json" and task.get("datax_json"):
        # row_to_dict 会把 *_json 字段自动解析为 dict，这里兼容 str / dict 两种形态
        raw_job = task["datax_json"]
        job_dict = raw_job if isinstance(raw_job, dict) else json.loads(raw_job)
        cfg = _resolve_source_conn(task.get("source_id"))
        # 还原脱敏密码
        for item in (job_dict.get("job") or {}).get("content") or []:
            rp = (item.get("reader") or {}).get("parameter") or {}
            if rp.get("password") == "******":
                rp["password"] = cfg["password"]
            wp = (item.get("writer") or {}).get("parameter") or {}
            if wp.get("password") == "******":
                _, doris_pwd = _resolve_doris_writer_creds()
                wp["password"] = doris_pwd
    else:
        job_dict = build_datax_json(task, mask_secret=False)

    masked_dict = build_datax_json(task, mask_secret=True) if task.get("edit_mode") != "json" else job_dict
    output_path = ""
    try:
        wp = job_dict["job"]["content"][0]["writer"]["parameter"]
        output_path = wp.get("path") or (wp.get("connection") or [{}])[0].get("table", [""])[0]
    except Exception:
        output_path = task.get("target_path") or ""

    run_id = insert("offline_sync_run", {
        "task_id": int(task_id),
        "status": "RUNNING",
        "output_path": output_path,
        "datax_json": json.dumps(masked_dict, ensure_ascii=False, indent=2),
        "trigger_by": trigger_by,
    })
    execute("UPDATE offline_sync_task SET last_status='RUNNING', last_run_time=CURRENT_TIMESTAMP WHERE id=%s", (int(task_id),))

    try:
        # 若目标为 HDFS / Hive，先通过 WebHDFS 创建目录（hdfswriter 要求目录已存在）
        ttype = (task.get("target_type") or "hdfs").lower()
        if ttype in ("hdfs", "hive") and output_path.startswith("/"):
            hdfs_mkdir(output_path)

        hive_pre_log = ""
        if ttype == "hive" and output_path.startswith("/"):
            hive_pre_log = _register_hive_table(task, output_path)

        job_file = f"/datax/jobs/job_{task_id}_{run_id}.json"
        job_payload = json.dumps(job_dict, ensure_ascii=False, indent=2)
        cmd = (
            f"cat > {job_file} && "
            f"python /opt/datax/bin/datax.py --jvm={json.dumps(DATAX_JVM)} {job_file}"
        )
        rc, out, err = _run_in_datax_container(cmd, stdin_text=job_payload, timeout=240)
        elapsed_ms = int((time.time() - t0) * 1000)
        combined = ((hive_pre_log + "\n" if hive_pre_log else "") + out + ("\n--- STDERR ---\n" + err if err else ""))[-16000:]
        read_rows, write_rows, err_rows = _parse_datax_stats(combined)

        if rc != 0:
            err_msg = (err or out or f"DataX 退出码 {rc}").strip()[-600:]
            execute(
                "UPDATE offline_sync_run SET status='FAILED', read_rows=%s, write_rows=%s, error_rows=%s, "
                "elapsed_ms=%s, log_text=%s, error_msg=%s, end_time=CURRENT_TIMESTAMP WHERE id=%s",
                (read_rows, write_rows, err_rows, elapsed_ms, combined, err_msg, run_id),
            )
            execute("UPDATE offline_sync_task SET last_status='FAILED', last_run_time=CURRENT_TIMESTAMP WHERE id=%s", (int(task_id),))
            return row_to_dict(query("SELECT * FROM offline_sync_run WHERE id=%s", (run_id,), one=True))

        execute(
            "UPDATE offline_sync_run SET status='SUCCESS', read_rows=%s, write_rows=%s, error_rows=%s, "
            "elapsed_ms=%s, log_text=%s, end_time=CURRENT_TIMESTAMP WHERE id=%s",
            (read_rows, write_rows, err_rows, elapsed_ms, combined, run_id),
        )
        execute(
            "UPDATE offline_sync_task SET last_status='SUCCESS', last_rows=%s, last_run_time=CURRENT_TIMESTAMP WHERE id=%s",
            (write_rows, int(task_id)),
        )
        return row_to_dict(query("SELECT * FROM offline_sync_run WHERE id=%s", (run_id,), one=True))
    except Exception as e:
        elapsed_ms = int((time.time() - t0) * 1000)
        execute(
            "UPDATE offline_sync_run SET status='FAILED', elapsed_ms=%s, error_msg=%s, end_time=CURRENT_TIMESTAMP WHERE id=%s",
            (elapsed_ms, str(e)[:600], run_id),
        )
        execute("UPDATE offline_sync_task SET last_status='FAILED', last_run_time=CURRENT_TIMESTAMP WHERE id=%s", (int(task_id),))
        return row_to_dict(query("SELECT * FROM offline_sync_run WHERE id=%s", (run_id,), one=True))


def get_target_columns(target_type: str, database: str = "", table: str = "") -> dict:
    """读取目标表（Hive / Doris）已存在的字段结构，用于两端字段对照与同名自动匹配。"""
    tt = (target_type or "").lower().strip()
    tbl = (table or "").strip().strip("`")
    db = (database or "").strip().strip("`")
    if not tbl or tt not in ("hive", "doris"):
        return {"exists": False, "columns": []}

    if "." in tbl and not db:
        db, tbl = [p.strip().strip("`") for p in tbl.split(".", 1)]

    if tt == "hive":
        try:
            from pyhive import hive as pyhive_mod
        except Exception as e:
            raise RuntimeError(f"未安装 pyhive 驱动: {e}")
        host = os.environ.get("HIVE_HOST") or "192.168.139.10"
        port = int(os.environ.get("HIVE_PORT") or 10000)
        db_name = db or "ods"
        conn = pyhive_mod.connect(host=host, port=port, username=HDFS_USER, database=db_name)
        try:
            cur = conn.cursor()
            try:
                cur.execute(f"DESCRIBE `{db_name}`.`{tbl}`")
                rows = cur.fetchall() or []
            except Exception as e:
                if "Table not found" in str(e) or "SemanticException" in str(e):
                    return {"exists": False, "columns": []}
                raise
            cols = []
            for r in rows:
                name = str(r[0] or "").strip()
                if not name or name.startswith("#"):
                    break
                ctype = str(r[1] or "string").strip()
                comment = str(r[2] or "").strip() if len(r) > 2 else ""
                cols.append({"name": name, "type": ctype, "comment": comment})
            return {"exists": len(cols) > 0, "columns": cols}
        finally:
            conn.close()

    if tt == "doris":
        db_name = db or doris_service.DORIS_DATABASE
        conn = doris_service._conn(timeout=8)
        try:
            with conn.cursor() as cur:
                try:
                    cur.execute(f"SHOW FULL COLUMNS FROM `{db_name}`.`{tbl}`")
                    rows = cur.fetchall() or []
                except Exception as e:
                    if "Unknown table" in str(e) or "doesn't exist" in str(e) or "1105" in str(e):
                        return {"exists": False, "columns": []}
                    raise
                cols = []
                for r in rows:
                    if isinstance(r, dict):
                        name = str(r.get("Field") or r.get("field") or "").strip()
                        ctype = str(r.get("Type") or r.get("type") or "varchar").strip()
                        comment = str(r.get("Comment") or r.get("comment") or "").strip()
                    else:
                        name = str(r[0] or "").strip()
                        ctype = str(r[1] or "varchar").strip()
                        comment = str(r[8] or "").strip() if len(r) > 8 else ""
                    if name:
                        cols.append({"name": name, "type": ctype, "comment": comment})
                return {"exists": len(cols) > 0, "columns": cols}
        finally:
            conn.close()

    return {"exists": False, "columns": []}
