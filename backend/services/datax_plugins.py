# -*- coding: utf-8 -*-
"""
DataX 插件分派与类型映射（结构对齐 DataX Web：datax-admin/tool/datax/{reader,writer}）。

分派规则（同 DataX Web 的 build / buildHive 两套）：
- 关系型（MySQL / MariaDB / Doris 的 MySQL 协议）：reader = mysqlreader（JDBC），
  writer = mysqlwriter（Doris）。
- HDFS 系（Hive 外部表 / HDFS 文件）：reader = hdfsreader，writer = hdfswriter。

列类型四层推导（DataX Web 不做自动推导，由用户选择；这里用映射表补齐）：
  源原生类型 -> 统一中间类型(LONG/DOUBLE/DECIMAL/STRING/BOOL/DATE/TIMESTAMP/BYTES)
            -> 目标逻辑类型（下拉可选，如 bigint / decimal(18,2) / timestamp）
            -> DataX 插件写入类型（hdfswriter 只接受文档列出的类型，见 HDFSWRITER_TYPES）

类型依据 DataX 官方文档：
- hdfswriter 支持 TINYINT/SMALLINT/INT/BIGINT/FLOAT/DOUBLE/STRING/VARCHAR/CHAR/BOOLEAN/DATE/TIMESTAMP，
  文档明确“目前不支持 decimal、binary、arrays、maps、structs、union”。
- hdfsreader 以 String 为基础读取，列类型支持 long / double / boolean / string 等转换。
"""

import re

CANONICAL_TYPES = ("LONG", "DOUBLE", "DECIMAL", "STRING", "BOOL", "DATE", "TIMESTAMP", "BYTES")

# hdfswriter 文档支持的写入类型（小写）
HDFSWRITER_TYPES = {
    "tinyint", "smallint", "int", "bigint", "float", "double",
    "string", "varchar", "char", "boolean", "date", "timestamp",
}

# ---------------------------------------------------------------------------
# 1. 源原生类型 -> 统一中间类型
# ---------------------------------------------------------------------------
_MYSQL_CANON = {
    "tinyint": "LONG", "smallint": "LONG", "mediumint": "LONG", "int": "LONG",
    "integer": "LONG", "bigint": "LONG", "year": "LONG",
    "float": "DOUBLE", "double": "DOUBLE", "real": "DOUBLE",
    "decimal": "DECIMAL", "numeric": "DECIMAL",
    "bit": "BOOL", "bool": "BOOL", "boolean": "BOOL",
    "date": "DATE",
    "datetime": "TIMESTAMP", "timestamp": "TIMESTAMP",
    "binary": "BYTES", "varbinary": "BYTES", "blob": "BYTES",
    "tinyblob": "BYTES", "mediumblob": "BYTES", "longblob": "BYTES",
}

_HIVE_CANON = {
    "tinyint": "LONG", "smallint": "LONG", "int": "LONG", "integer": "LONG", "bigint": "LONG",
    "float": "DOUBLE", "double": "DOUBLE",
    "decimal": "DECIMAL", "numeric": "DECIMAL",
    "boolean": "BOOL",
    "date": "DATE", "timestamp": "TIMESTAMP",
    "binary": "BYTES",
    "string": "STRING", "varchar": "STRING", "char": "STRING",
}


def _base_type(raw: str) -> str:
    """'decimal(18,2)' / 'bigint unsigned' -> 'decimal' / 'bigint'。"""
    return re.split(r"[\s(]", (raw or "").strip().lower(), maxsplit=1)[0]


def canonical_of(engine: str, raw_type: str) -> str:
    """按源引擎把原生类型归一为统一中间类型，未知类型按 STRING 处理。"""
    table = _HIVE_CANON if (engine or "").lower() == "hive" else _MYSQL_CANON
    return table.get(_base_type(raw_type), "STRING")


# ---------------------------------------------------------------------------
# 2. 目标逻辑类型（下拉可选项 + 默认映射）
# ---------------------------------------------------------------------------
TARGET_TYPES = {
    "hdfs": {
        "options": [
            "tinyint", "smallint", "int", "bigint", "float", "double", "decimal(18,2)",
            "string", "varchar(255)", "char(16)", "boolean", "date", "timestamp",
        ],
        "default": {
            "LONG": "bigint", "DOUBLE": "double", "DECIMAL": "decimal(18,2)", "STRING": "string",
            "BOOL": "boolean", "DATE": "date", "TIMESTAMP": "timestamp", "BYTES": "string",
        },
    },
    "hive": {
        "options": [
            "tinyint", "smallint", "int", "bigint", "float", "double", "decimal(18,2)",
            "string", "varchar(255)", "char(16)", "boolean", "date", "timestamp", "binary",
        ],
        "default": {
            "LONG": "bigint", "DOUBLE": "double", "DECIMAL": "decimal(18,2)", "STRING": "string",
            "BOOL": "boolean", "DATE": "date", "TIMESTAMP": "timestamp", "BYTES": "binary",
        },
    },
    "doris": {
        "options": [
            "tinyint", "smallint", "int", "bigint", "largeint", "float", "double", "decimal(18,2)",
            "varchar(255)", "string", "boolean", "date", "datetime",
        ],
        "default": {
            "LONG": "bigint", "DOUBLE": "double", "DECIMAL": "decimal(18,2)", "STRING": "string",
            "BOOL": "boolean", "DATE": "date", "TIMESTAMP": "datetime", "BYTES": "string",
        },
    },
}


def target_options(target: str) -> list[str]:
    return list(TARGET_TYPES.get((target or "hdfs").lower(), TARGET_TYPES["hdfs"])["options"])


def default_target_type(canonical: str, target: str) -> str:
    table = TARGET_TYPES.get((target or "hdfs").lower(), TARGET_TYPES["hdfs"])["default"]
    return table.get(canonical, "string")


def _split_logical(logical: str) -> tuple[str, str]:
    """'decimal(18,2)' -> ('decimal', '18,2')；'bigint' -> ('bigint', '')。"""
    s = (logical or "").strip().lower()
    m = re.match(r"^([a-z_]+)\s*(?:\((.*)\))?$", s)
    if not m:
        return s, ""
    return m.group(1), (m.group(2) or "").replace(" ", "")


# ---------------------------------------------------------------------------
# 3. 目标逻辑类型 -> 各插件写入类型
# ---------------------------------------------------------------------------
def hdfs_writer_type(logical: str, file_type: str = "text") -> str:
    """hdfswriter 的 column.type。decimal 不被支持：文本输出写 STRING（保精度），ORC 写 DOUBLE。"""
    base, _ = _split_logical(logical)
    if base in ("decimal", "numeric"):
        return "DOUBLE" if (file_type or "").lower() == "orc" else "STRING"
    if base in ("datetime", "timestamp"):
        return "TIMESTAMP"
    if base in ("binary", "largeint"):
        return "STRING"
    if base in HDFSWRITER_TYPES:
        return base.upper()
    return "STRING"


def hive_ddl_type(logical: str) -> str:
    """Hive 建外部表时使用的 DDL 类型（保留精度参数）。"""
    base, params = _split_logical(logical)
    if base in ("decimal", "numeric"):
        return f"DECIMAL({params})" if params else "DECIMAL(18,2)"
    if base == "varchar":
        return f"VARCHAR({params})" if params else "STRING"
    if base == "char":
        return f"CHAR({params})" if params else "STRING"
    if base == "datetime":
        return "TIMESTAMP"
    if base in ("tinyint", "smallint", "int", "bigint", "float", "double",
                "boolean", "date", "timestamp", "binary", "string"):
        return base.upper()
    return "STRING"


def hdfs_reader_type(canonical: str) -> str:
    """hdfsreader 的 column.type：数值/布尔走原生类型，其余以 string 读取（文本原样保留精度）。"""
    return {"LONG": "long", "DOUBLE": "double", "BOOL": "boolean"}.get(canonical, "string")


# ---------------------------------------------------------------------------
# 4. 插件 JSON 构造（对应 DataX Web 各 Reader/Writer 的 build / buildHive）
# ---------------------------------------------------------------------------
HDFS_HADOOP_CONFIG = {"dfs.client.use.datanode.hostname": "true"}
# 文本源中表示 NULL 的字面量。平台 hdfswriter 写文本时 NULL 即为空字段（不支持配置 NULL 标记），
# 因此 hdfsreader 的 nullFormat 取空串，空字段才会还原为真正的 NULL；否则 TIMESTAMP 等列会被判为脏数据。
HIVE_NULL_FORMAT = ""


def build_mysql_reader(*, username: str, password: str, columns: list[str], jdbc_url: str,
                       table: str, where: str | None) -> dict:
    param = {
        "username": username,
        "password": password,
        "column": columns,
        "connection": [{"table": [table], "jdbcUrl": [jdbc_url]}],
    }
    if where:
        param["where"] = where
    return {"name": "mysqlreader", "parameter": param}


def build_hdfs_reader(*, path: str, default_fs: str, delimiter: str, columns: list[dict],
                      null_format: str = HIVE_NULL_FORMAT) -> dict:
    return {
        "name": "hdfsreader",
        "parameter": {
            "path": path,
            "defaultFS": default_fs,
            "fileType": "text",
            "fieldDelimiter": delimiter,
            # Hive 文本表 NULL 存为 \N，不声明的话会被当成字符串 "\N"，写 TIMESTAMP/数值时变成脏数据
            "nullFormat": null_format,
            "encoding": "UTF-8",
            "column": columns,  # [{"index": i, "type": "long|double|boolean|string"}]
            "hadoopConfig": dict(HDFS_HADOOP_CONFIG),
        },
    }


def build_hdfs_writer(*, default_fs: str, file_type: str, path: str, file_name: str,
                      columns: list[dict], write_mode: str, delimiter: str) -> dict:
    return {
        "name": "hdfswriter",
        "parameter": {
            "defaultFS": default_fs,
            "fileType": file_type,
            "path": path,
            "fileName": file_name,
            "column": columns,  # [{"name": dst, "type": hdfs_writer_type(...)}]
            "writeMode": write_mode,
            "fieldDelimiter": delimiter,
            "hadoopConfig": dict(HDFS_HADOOP_CONFIG),
        },
    }


def build_mysql_writer(*, username: str, password: str, columns: list[str], jdbc_url: str,
                       table: str, write_mode: str = "insert") -> dict:
    return {
        "name": "mysqlwriter",
        "parameter": {
            "username": username,
            "password": password,
            "writeMode": write_mode,
            "column": columns,
            "connection": [{"table": [table], "jdbcUrl": jdbc_url}],
        },
    }
