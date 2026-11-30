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

    # 同步定时调度配置（创建/更新并上线，或关闭时下线）
    sched_info = _sync_schedule(
        sid=sid,
        project_code=project_code,
        proc_code=proc_code,
        schedule_enabled=bool(dag.get("schedule_enabled")),
        schedule_cron=(dag.get("schedule_cron") or "").strip(),
    )

    return {
        "project_code": str(project_code),
        "process_code": str(proc_code),
        "ui_url": f"{DS_BASE_URL}/ui/projects/{project_code}/workflow/definitions/{proc_code}",
        **sched_info,
    }


def _normalize_ds_cron(cron: str) -> str:
    """DolphinScheduler 3.x Quartz Cron 需要 7 位（秒 分 时 日 月 周 年），自动补齐 *。"""
    parts = [p for p in (cron or "").strip().split() if p]
    if len(parts) == 6:
        parts.append("*")
    return " ".join(parts)


def _sync_schedule(sid: str, project_code: int, proc_code: int, schedule_enabled: bool, schedule_cron: str) -> dict:
    try:
        q = _ds_req(
            f"/projects/{project_code}/schedules?processDefinitionCode={proc_code}&pageNo=1&pageSize=10",
            method="GET",
            session_id=sid,
        )
        items = ((q.get("data") or {}).get("totalList") or []) if q.get("code") == 0 else []
        existing = items[0] if items else None

        if not schedule_enabled or not schedule_cron:
            if existing and existing.get("releaseState") == "ONLINE":
                _ds_req(
                    f"/projects/{project_code}/schedules/{existing['id']}/offline",
                    method="POST",
                    session_id=sid,
                )
                return {"schedule_id": existing["id"], "schedule_state": "OFFLINE", "schedule_msg": "已下线 DolphinScheduler 定时"}
            return {"schedule_id": existing["id"] if existing else None, "schedule_state": "OFFLINE", "schedule_msg": "未开启定时"}

        cron_7 = _normalize_ds_cron(schedule_cron)
        sched_json = json.dumps({
            "startTime": "2026-01-01 00:00:00",
            "endTime": "2099-12-31 23:59:59",
            "crontab": cron_7,
            "timezoneId": "Asia/Shanghai",
        }, ensure_ascii=False)
        form = {
            "processDefinitionCode": str(proc_code),
            "schedule": sched_json,
            "failureStrategy": "CONTINUE",
            "warningType": "NONE",
            "processInstancePriority": "MEDIUM",
            "workerGroup": "default",
            "environmentCode": "-1",
            "warningGroupId": "0",
        }

        if existing:
            sid_num = existing["id"]
            if existing.get("releaseState") == "ONLINE":
                try:
                    _ds_req(f"/projects/{project_code}/schedules/{sid_num}/offline", method="POST", session_id=sid)
                except Exception:
                    pass
            res = _ds_req(f"/projects/{project_code}/schedules/{sid_num}", method="PUT", form=form, session_id=sid)
            if res.get("code") != 0:
                return {"schedule_id": sid_num, "schedule_state": "ERROR", "schedule_msg": res.get("msg") or "更新定时失败"}
        else:
            res = _ds_req(f"/projects/{project_code}/schedules", method="POST", form=form, session_id=sid)
            if res.get("code") != 0:
                return {"schedule_id": None, "schedule_state": "ERROR", "schedule_msg": res.get("msg") or "创建定时失败"}
            sid_num = (res.get("data") or {}).get("id")

        if sid_num:
            on_res = _ds_req(f"/projects/{project_code}/schedules/{sid_num}/online", method="POST", session_id=sid)
            if on_res.get("code") != 0:
                return {"schedule_id": sid_num, "schedule_state": "OFFLINE", "schedule_msg": on_res.get("msg") or "上线定时失败"}
            return {"schedule_id": sid_num, "schedule_state": "ONLINE", "schedule_msg": f"定时已上线 ({cron_7})"}
        return {"schedule_id": None, "schedule_state": "OFFLINE", "schedule_msg": "定时创建未返回 ID"}
    except Exception as e:
        return {"schedule_id": None, "schedule_state": "ERROR", "schedule_msg": f"同步定时异常: {e}"}


_DS_RUNNING_STATES = {"RUNNING_EXECUTION", "SUBMITTED_SUCCESS", "READY_STOP", "READY_PAUSE", "SERIAL_WAIT"}


def get_dag_ds_state(project_code: str | int, proc_code: str | int) -> dict:
    """查询指定工作流在 DolphinScheduler 上的实时状态（定义上下线、定时状态、是否有实例正在运行）。"""
    sid = login_session()
    pcode = int(project_code)
    wcode = int(proc_code)

    # 1. 工作流定义状态
    wf_res = _ds_req(f"/projects/{pcode}/process-definition/{wcode}", method="GET", session_id=sid)
    if wf_res.get("code") != 0 or not wf_res.get("data"):
        return {
            "exists": False,
            "workflow_state": "MISSING",
            "schedule_state": "NONE",
            "schedule_cron": "",
            "is_running": False,
            "running_count": 0,
            "running_instance_ids": [],
            "latest_instance": None,
            "message": wf_res.get("msg") or "DolphinScheduler 中未找到该工作流",
        }
    wf_def = (wf_res["data"] or {}).get("processDefinition") or {}
    wf_state = wf_def.get("releaseState") or "OFFLINE"

    # 2. 定时调度状态
    sch_res = _ds_req(
        f"/projects/{pcode}/schedules?processDefinitionCode={wcode}&pageNo=1&pageSize=10",
        method="GET",
        session_id=sid,
    )
    sch_list = ((sch_res.get("data") or {}).get("totalList") or []) if sch_res.get("code") == 0 else []
    sch = sch_list[0] if sch_list else None
    sch_state = (sch.get("releaseState") if sch else None) or "NONE"
    sch_cron = (sch.get("crontab") if sch else None) or ""

    # 3. 工作流实例运行状态
    inst_res = _ds_req(
        f"/projects/{pcode}/process-instances?processDefineCode={wcode}&pageNo=1&pageSize=10",
        method="GET",
        session_id=sid,
    )
    inst_list = ((inst_res.get("data") or {}).get("totalList") or []) if inst_res.get("code") == 0 else []
    running_ids = [int(it["id"]) for it in inst_list if (it.get("state") or "") in _DS_RUNNING_STATES]
    latest = None
    if inst_list:
        top = inst_list[0]
        latest = {
            "id": top.get("id"),
            "state": top.get("state"),
            "start_time": top.get("startTime"),
            "end_time": top.get("endTime"),
        }

    return {
        "exists": True,
        "workflow_state": wf_state,
        "schedule_state": sch_state,
        "schedule_cron": sch_cron,
        "is_running": len(running_ids) > 0,
        "running_count": len(running_ids),
        "running_instance_ids": running_ids,
        "latest_instance": latest,
        "ui_url": f"{DS_BASE_URL}/ui/projects/{pcode}/workflow/definitions/{wcode}",
    }


def stop_and_offline_dag(project_code: str | int, proc_code: str | int, withdraw: bool = False) -> dict:
    """停止 DolphinScheduler 上正在运行的实例、下线定时与工作流；withdraw=True 时进一步删除 DS 工作流定义。"""
    sid = login_session()
    pcode = int(project_code)
    wcode = int(proc_code)

    stopped_ids = []
    # 1. 停止所有运行中的实例
    try:
        inst_res = _ds_req(
            f"/projects/{pcode}/process-instances?processDefineCode={wcode}&pageNo=1&pageSize=20",
            method="GET",
            session_id=sid,
        )
        inst_list = ((inst_res.get("data") or {}).get("totalList") or []) if inst_res.get("code") == 0 else []
        for it in inst_list:
            if (it.get("state") or "") in _DS_RUNNING_STATES:
                iid = int(it["id"])
                try:
                    _ds_req(
                        f"/projects/{pcode}/executors/execute",
                        method="POST",
                        form={"processInstanceId": str(iid), "executeType": "STOP"},
                        session_id=sid,
                    )
                    stopped_ids.append(iid)
                except Exception:
                    pass
    except Exception:
        pass

    # 2. 下线定时调度
    schedule_offlined = False
    try:
        sch_res = _ds_req(
            f"/projects/{pcode}/schedules?processDefinitionCode={wcode}&pageNo=1&pageSize=10",
            method="GET",
            session_id=sid,
        )
        sch_list = ((sch_res.get("data") or {}).get("totalList") or []) if sch_res.get("code") == 0 else []
        for sch in sch_list:
            if sch.get("releaseState") == "ONLINE":
                _ds_req(f"/projects/{pcode}/schedules/{sch['id']}/offline", method="POST", session_id=sid)
                schedule_offlined = True
    except Exception:
        pass

    # 3. 下线工作流定义
    try:
        _ds_req(
            f"/projects/{pcode}/process-definition/{wcode}/release",
            method="POST",
            form={"releaseState": "OFFLINE"},
            session_id=sid,
        )
    except Exception:
        pass

    # 4. 若选择彻底撤回，则删除 DS 中的工作流定义
    deleted = False
    if withdraw:
        del_res = _ds_req(f"/projects/{pcode}/process-definition/{wcode}", method="DELETE", session_id=sid)
        if del_res.get("code") != 0:
            raise RuntimeError(del_res.get("msg") or "删除 DolphinScheduler 工作流失败")
        deleted = True

    return {
        "stopped_instance_ids": stopped_ids,
        "schedule_offlined": schedule_offlined,
        "workflow_offlined": True,
        "withdrawn": deleted,
    }
