# -*- coding: utf-8 -*-
"""数据开发离线 DAG 编排服务（独立于模型训练 DAG）。

支持：
1. 将「离线同步任务 (DataX)」和「数据开发任务 (ODS->DWD->DWS)」拖入画布连线编排；
2. 拓扑排序校验（检测环依赖），按依赖顺序依次执行各个节点并记录每个节点的耗时与状态；
3. 一键同步推送至 Apache DolphinScheduler 并上线工作流。
"""
from __future__ import annotations

import time

from services import data_dev_service, dolphinscheduler_service, offline_sync_service
from utils.db import execute, insert, query
from utils.jsonx import dumps, loads, row_to_dict


def _serialize(r: dict) -> dict:
    d = row_to_dict(r)
    d["nodes"] = loads(d.get("nodes_json"), [])
    d["edges"] = loads(d.get("edges_json"), [])
    return d


def list_dags() -> list[dict]:
    return [_serialize(r) for r in query("SELECT * FROM data_dag ORDER BY id DESC")]


def get_dag(dag_id: int) -> dict | None:
    r = query("SELECT * FROM data_dag WHERE id=%s", (int(dag_id),), one=True)
    return _serialize(r) if r else None


def _topo_sort(nodes: list[dict], edges: list[dict]) -> list[dict]:
    nmap = {n["id"]: n for n in nodes if n.get("id")}
    indeg = {nid: 0 for nid in nmap}
    adj = {nid: [] for nid in nmap}
    for e in edges:
        s, t = e.get("source"), e.get("target")
        if s in nmap and t in nmap and s != t:
            adj[s].append(t)
            indeg[t] += 1
    q = [nid for nid, d in indeg.items() if d == 0]
    order = []
    while q:
        cur = q.pop(0)
        order.append(nmap[cur])
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                q.append(nxt)
    if len(order) != len(nmap):
        raise ValueError("DAG 存在循环依赖，请检查连线")
    return order


def _layer_hint(node: dict) -> int:
    """语义层优先级：同步/码表靠左，汇总靠右（同 rank 内排序用）。"""
    label = (node.get("label") or "").upper()
    ntype = (node.get("type") or "").lower()
    for i, key in enumerate(("ODS", "DICT", "DIM", "DWD", "DWS", "ADS")):
        if key in label:
            return i
    if ntype == "sync":
        return 0
    return 3


def auto_layout_nodes(
    nodes: list[dict],
    edges: list[dict],
    *,
    node_w: int = 228,
    node_h: int = 96,
    h_gap: int = 88,
    v_gap: int = 36,
    margin_x: int = 40,
    margin_y: int = 40,
) -> list[dict]:
    """分层自动美化：按依赖从左到右排层，层内按重心法减少交叉。

    与前端画布端口方向一致（左入右出）。LangGraph / MCP / 画布按钮共用此算法。
    """
    if not nodes:
        return []
    # 浅拷贝，避免改坏调用方原引用之外的结构
    out = [{**n} for n in nodes]
    nmap = {n["id"]: n for n in out if n.get("id")}
    if not nmap:
        return out

    preds: dict[str, list[str]] = {nid: [] for nid in nmap}
    succs: dict[str, list[str]] = {nid: [] for nid in nmap}
    for e in edges or []:
        s, t = e.get("source"), e.get("target")
        if s in nmap and t in nmap and s != t:
            preds[t].append(s)
            succs[s].append(t)

    # 最长路径分层：保证边尽量指向右侧
    rank: dict[str, int] = {nid: 0 for nid in nmap}
    # 按拓扑松弛；有环时仍保留已算 rank，剩余节点排在末尾
    try:
        order = [n["id"] for n in _topo_sort(out, edges or [])]
    except ValueError:
        indeg = {nid: len(preds[nid]) for nid in nmap}
        order = []
        q = [nid for nid, d in indeg.items() if d == 0]
        while q:
            cur = q.pop(0)
            order.append(cur)
            for nxt in succs[cur]:
                indeg[nxt] -= 1
                if indeg[nxt] == 0:
                    q.append(nxt)
        leftovers = [nid for nid in nmap if nid not in order]
        order.extend(leftovers)

    for nid in order:
        if preds[nid]:
            rank[nid] = max(rank[p] for p in preds[nid]) + 1
        else:
            rank[nid] = 0

    max_rank = max(rank.values()) if rank else 0
    layers: list[list[str]] = [[] for _ in range(max_rank + 1)]
    for nid in order:
        layers[rank[nid]].append(nid)

    # 层内初排：sync/语义层 + 标签
    for i, layer in enumerate(layers):
        layer.sort(key=lambda nid: (_layer_hint(nmap[nid]), (nmap[nid].get("label") or ""), nid))
        layers[i] = layer

    # 重心法：向前/向后各扫几轮，减少交叉
    def _bary(nids: list[str], ref_pos: dict[str, int], neighbors: dict[str, list[str]]) -> list[str]:
        scored = []
        for nid in nids:
            refs = [ref_pos[p] for p in neighbors[nid] if p in ref_pos]
            score = sum(refs) / len(refs) if refs else float(ref_pos.get(nid, len(scored)))
            scored.append((score, _layer_hint(nmap[nid]), nmap[nid].get("label") or "", nid))
        scored.sort()
        return [x[-1] for x in scored]

    for _ in range(4):
        # 自上而下（实际是左→右）：按前驱重心排
        for r in range(1, len(layers)):
            pos = {nid: i for i, nid in enumerate(layers[r - 1])}
            layers[r] = _bary(layers[r], pos, preds)
        # 自下而上：按后继重心排
        for r in range(len(layers) - 2, -1, -1):
            pos = {nid: i for i, nid in enumerate(layers[r + 1])}
            layers[r] = _bary(layers[r], pos, succs)

    # 坐标：列=rank，行=层内序号；各列垂直居中对齐
    max_rows = max((len(L) for L in layers), default=1)
    col_w = node_w + h_gap
    row_h = node_h + v_gap
    total_h = max_rows * row_h - v_gap
    for r, layer in enumerate(layers):
        layer_h = len(layer) * row_h - v_gap if layer else 0
        y0 = margin_y + max(0, (total_h - layer_h) // 2)
        for i, nid in enumerate(layer):
            nmap[nid]["x"] = int(margin_x + r * col_w)
            nmap[nid]["y"] = int(y0 + i * row_h)

    return out


def save_dag(payload: dict, user: dict | None = None, dag_id: int | None = None) -> dict:
    name = (payload.get("name") or "").strip()
    if not name:
        raise ValueError("DAG 名称不能为空")
    nodes = payload.get("nodes") or []
    edges = payload.get("edges") or []
    if nodes:
        _topo_sort(nodes, edges)  # 保存时校验无环

    obj = {
        "name": name,
        "description": (payload.get("description") or "").strip(),
        "category": (payload.get("category") or "").strip()[:64],
        "nodes_json": dumps(nodes),
        "edges_json": dumps(edges),
        "schedule_cron": (payload.get("schedule_cron") or "").strip() or None,
        "schedule_enabled": 1 if payload.get("schedule_enabled") else 0,
        "scheduler_engine": (payload.get("scheduler_engine") or "local").lower(),
    }
    if dag_id:
        sets = ", ".join(f"{k}=%s" for k in obj)
        execute(f"UPDATE data_dag SET {sets} WHERE id=%s", tuple(obj.values()) + (int(dag_id),))
        return get_dag(int(dag_id))

    obj["user_id"] = (user or {}).get("id")
    obj["username"] = (user or {}).get("username") or "admin"
    did = insert("data_dag", obj)
    return get_dag(did)


def delete_dag(dag_id: int) -> None:
    execute("DELETE FROM data_dag_run WHERE dag_id=%s", (int(dag_id),))
    execute("DELETE FROM data_dag WHERE id=%s", (int(dag_id),))


def list_runs(dag_id: int | None = None, limit: int = 30) -> list[dict]:
    lim = min(max(int(limit or 30), 1), 100)
    if dag_id:
        rows = query("SELECT * FROM data_dag_run WHERE dag_id=%s ORDER BY id DESC LIMIT %s", (int(dag_id), lim))
    else:
        rows = query("SELECT * FROM data_dag_run ORDER BY id DESC LIMIT %s", (lim,))
    out = []
    for r in rows:
        d = row_to_dict(r)
        d["node_states"] = loads(d.get("node_states_json"), [])
        out.append(d)
    return out


def run_dag(dag_id: int, trigger_by: str = "manual") -> dict:
    """按拓扑顺序执行离线数据开发 DAG（依次触发 DataX 同步节点 + Doris SQL 开发节点）。"""
    dag = get_dag(dag_id)
    if not dag:
        raise ValueError("数据开发 DAG 不存在")
    nodes = dag.get("nodes") or []
    edges = dag.get("edges") or []
    if not nodes:
        raise ValueError("DAG 中还没有节点，请先拖入离线同步或数据开发任务")
    order = _topo_sort(nodes, edges)

    t0 = time.time()
    states = [
        {"node_id": n["id"], "type": n.get("type"), "ref_id": n.get("ref_id"), "label": n.get("label"), "status": "PENDING"}
        for n in order
    ]
    run_id = insert("data_dag_run", {
        "dag_id": int(dag_id),
        "status": "RUNNING",
        "engine": "local",
        "node_states_json": dumps(states),
        "trigger_by": trigger_by,
    })
    execute("UPDATE data_dag SET last_status='RUNNING', last_run_time=CURRENT_TIMESTAMP WHERE id=%s", (int(dag_id),))

    failed_msg = None
    for idx, n in enumerate(order):
        st = states[idx]
        st["status"] = "RUNNING"
        nt0 = time.time()
        try:
            ref_id = int(n.get("ref_id") or 0)
            if n.get("type") == "sync":
                res = offline_sync_service.run_sync_task(ref_id, trigger_by=f"dag:{dag_id}")
                st["run_id"] = res.get("id")
                st["rows"] = res.get("write_rows") or 0
                st["output_path"] = res.get("output_path")
                if res.get("status") != "SUCCESS":
                    raise RuntimeError(res.get("error_msg") or "离线同步节点失败")
            elif n.get("type") == "dev":
                res = data_dev_service.run_task(ref_id, trigger_by=f"dag:{dag_id}")
                st["run_id"] = res.get("id")
                st["rows"] = res.get("affected_rows") or 0
                if res.get("status") != "SUCCESS":
                    raise RuntimeError(res.get("error_msg") or "数据开发节点失败")
            else:
                raise ValueError(f"未知节点类型: {n.get('type')}")
            st["status"] = "SUCCESS"
            st["elapsed_ms"] = int((time.time() - nt0) * 1000)
        except Exception as e:
            st["status"] = "FAILED"
            st["elapsed_ms"] = int((time.time() - nt0) * 1000)
            st["error"] = str(e)[:400]
            failed_msg = f"节点 [{st['label']}] 执行失败: {e}"
            # 后续节点标记为 SKIPPED
            for j in range(idx + 1, len(states)):
                states[j]["status"] = "SKIPPED"
            break
        finally:
            execute("UPDATE data_dag_run SET node_states_json=%s WHERE id=%s", (dumps(states), run_id))

    elapsed_ms = int((time.time() - t0) * 1000)
    final_status = "FAILED" if failed_msg else "SUCCESS"
    execute(
        "UPDATE data_dag_run SET status=%s, node_states_json=%s, elapsed_ms=%s, error_msg=%s, end_time=CURRENT_TIMESTAMP WHERE id=%s",
        (final_status, dumps(states), elapsed_ms, (failed_msg or "")[:600] or None, run_id),
    )
    execute(
        "UPDATE data_dag SET last_status=%s, last_run_time=CURRENT_TIMESTAMP WHERE id=%s",
        (final_status, int(dag_id)),
    )
    rec = row_to_dict(query("SELECT * FROM data_dag_run WHERE id=%s", (run_id,), one=True))
    rec["node_states"] = states
    return rec


def push_to_dolphinscheduler(dag_id: int) -> dict:
    """将当前数据开发 DAG 推送到 DolphinScheduler 并上线。"""
    dag = get_dag(dag_id)
    if not dag:
        raise ValueError("数据开发 DAG 不存在")
    nodes = dag.get("nodes") or []
    edges = dag.get("edges") or []
    _topo_sort(nodes, edges)
    info = dolphinscheduler_service.sync_dag_to_dolphinscheduler(dag, nodes, edges)
    execute(
        "UPDATE data_dag SET scheduler_engine='dolphinscheduler', ds_project_code=%s, ds_process_code=%s WHERE id=%s",
        (info["project_code"], info["process_code"], int(dag_id)),
    )
    return info


def get_ds_state(dag_id: int) -> dict:
    """查询指定 DAG 在 DolphinScheduler 中的实时运行/上线/定时状态。"""
    dag = get_dag(dag_id)
    if not dag:
        raise ValueError("数据开发 DAG 不存在")
    pcode = dag.get("ds_project_code")
    wcode = dag.get("ds_process_code")
    if not pcode or not wcode:
        return {"synced": False, "exists": False, "is_running": False, "workflow_state": "NONE", "schedule_state": "NONE"}
    state = dolphinscheduler_service.get_dag_ds_state(pcode, wcode)
    return {"synced": True, **state}


def offline_from_dolphinscheduler(dag_id: int, withdraw: bool = False) -> dict:
    """停止 DolphinScheduler 运行中实例并下线；withdraw=True 时彻底撤回并切回本地调度。"""
    dag = get_dag(dag_id)
    if not dag:
        raise ValueError("数据开发 DAG 不存在")
    pcode = dag.get("ds_project_code")
    wcode = dag.get("ds_process_code")
    if not pcode or not wcode:
        raise ValueError("当前 DAG 尚未推送到 DolphinScheduler")
    res = dolphinscheduler_service.stop_and_offline_dag(pcode, wcode, withdraw=withdraw)
    if withdraw:
        execute(
            "UPDATE data_dag SET scheduler_engine='local', ds_process_code=NULL, schedule_enabled=0 WHERE id=%s",
            (int(dag_id),),
        )
    else:
        execute(
            "UPDATE data_dag SET schedule_enabled=0 WHERE id=%s",
            (int(dag_id),),
        )
    return res
