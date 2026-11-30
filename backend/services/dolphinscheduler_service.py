# -*- coding: utf-8 -*-
"""Apache DolphinScheduler 3.x OpenAPI 集成客户端。

用于在离线数据开发 DAG 编排中：
1. 探测 DolphinScheduler 集群健康状态与登录态；
2. 自动确保 Duck Insight 项目与默认租户存在；
3. 将平台上的离线数据开发 DAG（包含 DataX 同步节点 + SQL 开发节点）一键推送为 DolphinScheduler 工作流并上线/触发调度。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

DS_BASE_URL = (os.environ.get("DOLPHINSCHEDULER_URL") or "http://192.168.139.10:12345/dolphinscheduler").rstrip("/")
DS_USER = os.environ.get("DOLPHINSCHEDULER_USER") or "admin"
DS_PASSWORD = os.environ.get("DOLPHINSCHEDULER_PASSWORD") or "dolphinscheduler123"
DS_PROJECT_NAME = os.environ.get("DOLPHINSCHEDULER_PROJECT") or "DuckInsight-DataDev"
BACKEND_CALLBACK_URL = (os.environ.get("BACKEND_CALLBACK_URL") or "http://192.168.139.1:5000").rstrip("/")
DS_CALLBACK_TOKEN = os.environ.get("DS_CALLBACK_TOKEN") or "duck-ds-callback-2026"


def _ds_req(path: str, method: str = "GET", form: dict | None = None, token: str | None = None, session_id: str | None = None, timeout: int = 10):
    url = f"{DS_BASE_URL}{path}"
    data = urllib.parse.urlencode(form).encode("utf-8") if form is not None else None
    headers = {}
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if token:
        headers["token"] = token
    if session_id:
        headers["Cookie"] = f"sessionId={session_id}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def login_session() -> str:
    res = _ds_req("/login", method="POST", form={"userName": DS_USER, "userPassword": DS_PASSWORD})
    if res.get("code") != 0:
        raise RuntimeError(res.get("msg") or "DolphinScheduler 登录失败")
    sid = (res.get("data") or {}).get("sessionId")
    if not sid:
        raise RuntimeError("DolphinScheduler 未返回 sessionId")
    return sid


def status() -> dict:
    try:
        sid = login_session()
        proj = _ds_req("/projects/list", method="GET", session_id=sid)
        cnt = len(proj.get("data") or [])
        return {
            "ok": True,
            "url": DS_BASE_URL + "/ui",
            "api_url": DS_BASE_URL,
            "project_count": cnt,
            "message": f"DolphinScheduler 正常（已有 {cnt} 个项目）",
        }
    except Exception as e:
        return {
            "ok": False,
            "url": DS_BASE_URL + "/ui",
            "api_url": DS_BASE_URL,
            "message": f"不可达: {e}",
        }


def ensure_project(sid: str) -> int:
    res = _ds_req("/projects/list", method="GET", session_id=sid)
    for p in (res.get("data") or []):
        if p.get("name") == DS_PROJECT_NAME:
            return int(p["code"])
    created = _ds_req(
        "/projects",
        method="POST",
        form={"projectName": DS_PROJECT_NAME, "description": "Duck Insight 数据同步与离线数据开发调度项目"},
        session_id=sid,
    )
    if created.get("code") != 0:
        raise RuntimeError(created.get("msg") or "创建 DolphinScheduler 项目失败")
    return int(created["data"]["code"])


def _gen_task_codes(sid: str, project_code: int, n: int) -> list[int]:
    res = _ds_req(f"/projects/{project_code}/task-definition/gen-task-codes?genNum={max(1, n)}", method="GET", session_id=sid)
    if res.get("code") != 0:
        raise RuntimeError(res.get("msg") or "生成任务编码失败")
    return [int(x) for x in (res.get("data") or [])]


def sync_dag_to_dolphinscheduler(dag: dict, nodes: list[dict], edges: list[dict]) -> dict:
    """将离线数据开发 DAG 同步到 DolphinScheduler（生成 Shell 任务节点与上下游依赖并上线）。"""
    if not nodes:
        raise ValueError("DAG 至少需要一个节点才能推送到 DolphinScheduler")
    sid = login_session()
    project_code = int(dag.get("ds_project_code") or 0) or ensure_project(sid)
    codes = _gen_task_codes(sid, project_code, len(nodes))
    id_to_code = {n["id"]: codes[i] for i, n in enumerate(nodes)}

    task_defs = []
    locations = []
    for i, n in enumerate(nodes):
        code = codes[i]
        ntype = n.get("type") or "dev"
        ref_id = n.get("ref_id")
        label = (n.get("label") or f"{ntype}_{ref_id}")[:60]
        cb_url = f"{BACKEND_CALLBACK_URL}/api/dev/dags/ds-callback/{ntype}/{ref_id}"
        raw_script = (
            f"set -e\n"
            f"echo '[DuckInsight] DolphinScheduler triggering {ntype} task #{ref_id}: {label}'\n"
            f"curl -fsS -m 300 -X POST -H 'X-DS-Callback-Token: {DS_CALLBACK_TOKEN}' '{cb_url}'\n"
            f"echo ''\n"
        )
        task_defs.append({
            "code": code,
            "name": f"{label}_{i+1}",
            "version": 1,
            "description": f"DuckInsight {ntype} task ref_id={ref_id}",
            "taskType": "SHELL",
            "taskParams": {
                "localParams": [],
                "rawScript": raw_script,
                "resourceList": [],
            },
            "flag": "YES",
            "taskPriority": "MEDIUM",
            "workerGroup": "default",
            "failRetryTimes": 1,
            "failRetryInterval": 1,
            "timeoutFlag": "CLOSE",
            "timeoutNotifyStrategy": None,
            "timeout": 0,
            "delayTime": 0,
            "environmentCode": -1,
            "taskExecuteType": "BATCH",
            "isCache": "NO",
        })
        locations.append({"taskCode": code, "x": int(n.get("x") or (120 + i * 240)), "y": int(n.get("y") or 160)})

    # 构造上下游关系
    upstream_map = {n["id"]: [] for n in nodes}
    for e in edges:
        s, t = e.get("source"), e.get("target")
        if s in id_to_code and t in id_to_code:
            upstream_map[t].append(s)

    relations = []
    for n in nodes:
        tcode = id_to_code[n["id"]]
        ups = upstream_map.get(n["id"]) or []
        if not ups:
            relations.append({
                "name": "", "preTaskCode": 0, "preTaskVersion": 0,
                "postTaskCode": tcode, "postTaskVersion": 1,
                "conditionType": "NONE", "conditionParams": {},
            })
        else:
            for u in ups:
                relations.append({
                    "name": "", "preTaskCode": id_to_code[u], "preTaskVersion": 1,
                    "postTaskCode": tcode, "postTaskVersion": 1,
                    "conditionType": "NONE", "conditionParams": {},
                })

    wf_name = f"duck_dag_{dag['id']}_{dag['name']}"[:80]
    form = {
        "name": wf_name,
        "description": dag.get("description") or "由 Duck Insight 数据开发 DAG 同步",
        "globalParams": "[]",
        "locations": json.dumps(locations, ensure_ascii=False),
        "timeout": "0",
        "executionType": "PARALLEL",
        "taskDefinitionJson": json.dumps(task_defs, ensure_ascii=False),
        "taskRelationJson": json.dumps(relations, ensure_ascii=False),
    }

    existing_code = dag.get("ds_process_code")
    if existing_code:
        # 先下线再更新
        try:
            _ds_req(
                f"/projects/{project_code}/process-definition/{existing_code}/release",
                method="POST", form={"releaseState": "OFFLINE"}, session_id=sid,
            )
        except Exception:
            pass
        res = _ds_req(
            f"/projects/{project_code}/process-definition/{existing_code}",
            method="PUT", form=form, session_id=sid,
        )
    else:
        res = _ds_req(
            f"/projects/{project_code}/process-definition",
            method="POST", form=form, session_id=sid,
        )
    if res.get("code") != 0:
        raise RuntimeError(res.get("msg") or "推送 DolphinScheduler 工作流失败")
    proc_code = int((res.get("data") or {}).get("code") or existing_code)

    # 上线工作流
    _ds_req(
        f"/projects/{project_code}/process-definition/{proc_code}/release",
        method="POST", form={"releaseState": "ONLINE"}, session_id=sid,
    )
    return {
        "project_code": str(project_code),
        "process_code": str(proc_code),
        "ui_url": f"{DS_BASE_URL}/ui/projects/{project_code}/workflow/definitions/{proc_code}",
    }
