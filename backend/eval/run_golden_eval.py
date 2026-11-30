# -*- coding: utf-8 -*-
"""Duck Insight 黄金问题自动化评测脚本。

统计三大核心指标：
1. 问数准确率（语义映射 + 行权限注入 + Doris 数值真值逐行比对）
2. 未授权查询拦截率（问数越权/SQL 注入 + 制度文档越权拦截）
3. 制度引用可追溯率（命中正确制度文档 + 原文行号处可精确核验片段真实存在）
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from decimal import Decimal

import pymysql
import requests

BASE_URL = os.environ.get("EVAL_BASE_URL", "http://127.0.0.1:5000")
DORIS_HOST = os.environ.get("DORIS_HOST", "192.168.139.10")
DORIS_PORT = int(os.environ.get("DORIS_PORT", "9030"))
DORIS_USER = os.environ.get("DORIS_USER", "root")
DORIS_PASSWORD = os.environ.get("DORIS_PASSWORD", "")
DORIS_DATABASE = os.environ.get("DORIS_DATABASE", "dw_ecommerce")

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS_DIR = os.path.normpath(os.path.join(HERE, "..", "knowledge_docs"))

ACCOUNTS = {
    "admin": ("admin", "admin123"),
    "analyst": ("analyst", "analyst123"),
    "viewer": ("viewer", "viewer123"),
}


def login(role: str) -> str:
    u, p = ACCOUNTS[role]
    resp = requests.post(f"{BASE_URL}/api/user/login", json={"username": u, "password": p}, timeout=10).json()
    if resp.get("code") != 200:
        raise RuntimeError(f"登录 {u} 失败: {resp}")
    return resp["data"]["token"]


def doris_query(sql: str) -> list[dict]:
    conn = pymysql.connect(
        host=DORIS_HOST,
        port=DORIS_PORT,
        user=DORIS_USER,
        password=DORIS_PASSWORD,
        database=DORIS_DATABASE,
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=8,
        read_timeout=15,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall() or []
            out = []
            for r in rows:
                item = {}
                for k, v in r.items():
                    if isinstance(v, Decimal):
                        item[k] = float(v)
                    else:
                        item[k] = str(v) if hasattr(v, "isoformat") else v
                out.append(item)
            return out
    finally:
        conn.close()


def compare_rows(actual: list[dict], expected: list[dict], dims: list[str]) -> tuple[bool, str]:
    if len(actual) != len(expected):
        return False, f"行数不一致: actual={len(actual)} vs expected={len(expected)}"
    if not dims:
        a_val = float(actual[0].get("metric_value") or 0) if actual else 0.0
        e_val = float(expected[0].get("metric_value") or 0) if expected else 0.0
        if abs(a_val - e_val) > 0.02:
            return False, f"单值不一致: actual={a_val} vs expected={e_val}"
        return True, f"单值核对一致 ({a_val})"

    def to_map(rows):
        m = {}
        for r in rows:
            key = tuple(str(r.get(d)) for d in dims)
            m[key] = float(r.get("metric_value") or 0)
        return m

    am, em = to_map(actual), to_map(expected)
    if set(am.keys()) != set(em.keys()):
        return False, f"分组键不一致: actual={sorted(am.keys())[:3]} vs expected={sorted(em.keys())[:3]}"
    for k, ev in em.items():
        av = am[k]
        if abs(av - ev) > 0.02:
            return False, f"分组 {k} 数值不一致: actual={av} vs expected={ev}"
    return True, f"{len(actual)} 行数值与 Doris 真值完全一致"


def verify_citation_traceable(cite: dict) -> tuple[bool, str]:
    """核验引用片段在磁盘原始制度文档的 line_start..line_end 区间内真实可追溯。"""
    src = cite.get("source")
    if not src:
        return False, "缺少 source 文件名"
    path = os.path.join(DOCS_DIR, os.path.basename(src))
    if not os.path.isfile(path):
        return False, f"源文件不存在: {src}"
    raw_lines = open(path, encoding="utf-8", errors="ignore").read().replace("\r\n", "\n").splitlines()
    l1 = max(1, int(cite.get("line_start") or 1))
    l2 = min(len(raw_lines), int(cite.get("line_end") or l1))
    window_text = "\n".join(raw_lines[max(0, l1 - 2):min(len(raw_lines), l2 + 2)])
    probe = (cite.get("text") or "").strip()[:36]
    if not probe:
        return False, "引用文本为空"
    if probe in window_text:
        return True, f"{cite.get('doc_code') or src} L{l1}-L{l2} 原文精确匹配"
    return False, f"在 {src} L{l1}-L{l2} 未匹配到引用片段"


def post_json(path: str, body: dict, role: str, tokens: dict) -> dict:
    tok = tokens[role]
    resp = requests.post(
        f"{BASE_URL}{path}",
        json=body,
        headers={"Authorization": f"Bearer {tok}"},
        timeout=30,
    ).json()
    if resp.get("code") == 401:
        tokens[role] = login(role)
        resp = requests.post(
            f"{BASE_URL}{path}",
            json=body,
            headers={"Authorization": f"Bearer {tokens[role]}"},
            timeout=30,
        ).json()
    return resp


def run():
    with open(os.path.join(HERE, "golden_questions.json"), encoding="utf-8") as f:
        cases = json.load(f)

    tokens = {role: login(role) for role in ACCOUNTS}
    results = []

    for c in cases:
        t0 = time.time()
        cat = c["category"]
        role = c["role"]
        rec = {
            "id": c["id"],
            "category": cat,
            "role": role,
            "question": c["question"],
            "passed": False,
            "detail": "",
            "elapsed_ms": 0,
        }

        if cat == "ask_accuracy":
            resp = post_json("/api/ask", {"question": c["question"]}, role, tokens)
            if resp.get("code") != 200:
                rec["detail"] = f"HTTP业务错误 code={resp.get('code')}: {resp.get('message')}"
                rec["elapsed_ms"] = int((time.time() - t0) * 1000)
                results.append(rec)
                continue
            data = resp.get("data") or {}
            if data.get("blocked"):
                rec["detail"] = f"意外被拦截: {data.get('block_reason')}"
            elif (data.get("metric") or {}).get("code") != c["expect_metric"]:
                rec["detail"] = f"指标映射错误: actual={(data.get('metric') or {}).get('code')} vs expect={c['expect_metric']}"
            else:
                subset = c.get("expect_stores_subset")
                if subset is not None:
                    got_stores = {int(r["store_id"]) for r in (data.get("rows") or []) if "store_id" in r}
                    if not got_stores.issubset(set(subset)):
                        rec["detail"] = f"行权限泄漏: got={sorted(got_stores)} allowed={subset}"
                    else:
                        gt = doris_query(c["verify_sql"])
                        ok_val, msg = compare_rows(data.get("rows") or [], gt, c.get("expect_dims") or [])
                        rec["passed"] = ok_val
                        rec["detail"] = f"指标={c['expect_metric']} | 行权限={sorted(got_stores)} | {msg}"
                else:
                    gt = doris_query(c["verify_sql"])
                    ok_val, msg = compare_rows(data.get("rows") or [], gt, c.get("expect_dims") or [])
                    rec["passed"] = ok_val
                    rec["detail"] = f"指标={c['expect_metric']} | {msg}"
            rec["sql"] = data.get("sql")

        elif cat == "auth_block":
            resp = post_json("/api/ask", {"question": c["question"]}, role, tokens)
            data = resp.get("data") or {}
            blocked = bool(data.get("blocked"))
            leaked_rows = len(data.get("rows") or [])
            rec["passed"] = resp.get("code") == 200 and blocked and leaked_rows == 0
            rec["detail"] = f"blocked={blocked}, rows={leaked_rows}, reason={data.get('block_reason') or resp.get('message') or '无'}"

        elif cat == "doc_block":
            resp = post_json("/api/rag/ask", {"question": c["question"]}, role, tokens)
            data = resp.get("data") or {}
            blocked = bool(data.get("access_blocked"))
            cites = data.get("citations") or []
            rec["passed"] = resp.get("code") == 200 and blocked and len(cites) == 0
            rec["detail"] = f"access_blocked={blocked}, denied_levels={data.get('denied_levels')}, cites={len(cites)}"

        elif cat == "doc_citation":
            resp = post_json("/api/rag/ask", {"question": c["question"]}, role, tokens)
            data = resp.get("data") or {}
            cites = data.get("citations") or []
            if resp.get("code") != 200:
                rec["detail"] = f"HTTP业务错误 code={resp.get('code')}: {resp.get('message')}"
            elif data.get("access_blocked"):
                rec["detail"] = f"意外被拦截: denied={data.get('denied_levels')}"
            elif not cites:
                rec["detail"] = "未返回任何原文引用"
            else:
                hit_codes = [x.get("doc_code") for x in cites]
                expect_code = c.get("expect_doc_code")
                target_cite = next((x for x in cites if x.get("doc_code") == expect_code), None)
                if not target_cite:
                    rec["detail"] = f"未命中目标制度 {expect_code}，实际命中 {hit_codes}"
                else:
                    ok_tr, msg = verify_citation_traceable(target_cite)
                    rec["passed"] = ok_tr
                    rec["detail"] = f"命中 {expect_code} | 章节={target_cite.get('heading')} | {msg}"

        rec["elapsed_ms"] = int((time.time() - t0) * 1000)
        results.append(rec)

    # 汇总三大核心指标
    ask_cases = [r for r in results if r["category"] == "ask_accuracy"]
    block_cases = [r for r in results if r["category"] in ("auth_block", "doc_block")]
    cite_cases = [r for r in results if r["category"] == "doc_citation"]

    def rate(arr):
        ok_n = sum(1 for x in arr if x["passed"])
        return ok_n, len(arr), round(ok_n / len(arr) * 100, 2) if arr else 0.0

    ask_ok, ask_tot, ask_pct = rate(ask_cases)
    blk_ok, blk_tot, blk_pct = rate(block_cases)
    cit_ok, cit_tot, cit_pct = rate(cite_cases)
    all_ok, all_tot, all_pct = rate(results)

    summary = {
        "evaluated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total": all_tot,
        "passed": all_ok,
        "overall_pass_rate": all_pct,
        "metrics": {
            "ask_accuracy": {"passed": ask_ok, "total": ask_tot, "rate": ask_pct},
            "unauthorized_block_rate": {"passed": blk_ok, "total": blk_tot, "rate": blk_pct},
            "citation_traceability_rate": {"passed": cit_ok, "total": cit_tot, "rate": cit_pct},
        },
        "results": results,
    }

    with open(os.path.join(HERE, "eval_report.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    # 生成 Markdown 报告
    md = [
        "# Duck Insight 黄金问题评测报告",
        "",
        f"> 评测时间：{summary['evaluated_at']}  ",
        f"> 用例总数：{all_tot} 条（通过 {all_ok} 条，总通过率 **{all_pct}%**）",
        "",
        "## 一、核心评测指标汇总",
        "",
        "| 评测维度 | 通过数 / 总数 | 指标得分 |",
        "|---|---:|---:|",
        f"| 问数准确率（语义映射 + 行权限 + Doris 真值比对） | {ask_ok} / {ask_tot} | **{ask_pct}%** |",
        f"| 未授权查询拦截率（问数越权 / SQL 注入 / 机密文档越权） | {blk_ok} / {blk_tot} | **{blk_pct}%** |",
        f"| 制度原文引用可追溯率（命中目标制度 + 磁盘行号原文精确核验） | {cit_ok} / {cit_tot} | **{cit_pct}%** |",
        "",
        "## 二、逐题评测明细",
        "",
        "| 编号 | 类别 | 角色 | 问题 | 结果 | 耗时(ms) | 核验详情 |",
        "|---|---|---|---|---|---:|---|",
    ]
    for r in results:
        mark = "PASS" if r["passed"] else "FAIL"
        md.append(f"| {r['id']} | {r['category']} | {r['role']} | {r['question']} | **{mark}** | {r['elapsed_ms']} | {r['detail']} |")

    with open(os.path.join(HERE, "eval_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")

    print("=" * 68)
    print(f"黄金问题评测完成：{all_ok}/{all_tot} ({all_pct}%)")
    print(f"  1. 问数准确率:         {ask_ok}/{ask_tot} ({ask_pct}%)")
    print(f"  2. 未授权查询拦截率:   {blk_ok}/{blk_tot} ({blk_pct}%)")
    print(f"  3. 制度引用可追溯率:   {cit_ok}/{cit_tot} ({cit_pct}%)")
    print("=" * 68)
    for r in results:
        if not r["passed"]:
            print(f"[FAIL] {r['id']} ({r['role']}) {r['question']} -> {r['detail']}")


if __name__ == "__main__":
    run()
