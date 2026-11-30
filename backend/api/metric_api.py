# -*- coding: utf-8 -*-
"""指标口径目录、术语同义词、SQL 示例、权限策略管理 API。"""
from flask import Blueprint, g, request

from services import metric_service, query_compiler, table_catalog_service
from utils.auth import admin_required, login_required
from utils.db import query
from utils.response import fail, ok

metric_bp = Blueprint("metric", __name__, url_prefix="/api/metric")


@metric_bp.route("", methods=["GET"])
@login_required
def metric_list():
    pub = request.args.get("published_only") in ("1", "true", "yes")
    kw = request.args.get("keyword")
    domain = request.args.get("domain")
    freshness = request.args.get("freshness")
    return ok(metric_service.list_metrics(published_only=pub, keyword=kw, domain=domain, freshness=freshness))


@metric_bp.route("/<code>", methods=["GET"])
@login_required
def metric_detail(code):
    row = metric_service.get_metric(code)
    return ok(row) if row else fail("指标不存在", code=404)


@metric_bp.route("", methods=["POST"])
@admin_required
def metric_create():
    body = request.get_json(silent=True) or {}
    try:
        return ok(metric_service.save_metric(body), "已保存指标草稿")
    except ValueError as e:
        return fail(str(e))


@metric_bp.route("/<int:mid>", methods=["PUT"])
@admin_required
def metric_update(mid):
    body = request.get_json(silent=True) or {}
    try:
        return ok(metric_service.save_metric(body, mid), "已更新指标")
    except ValueError as e:
        return fail(str(e))


@metric_bp.route("/<int:mid>", methods=["DELETE"])
@admin_required
def metric_delete(mid):
    metric_service.delete_metric(mid)
    return ok(message="已删除指标")


@metric_bp.route("/<code>/publish", methods=["POST"])
@admin_required
def metric_publish(code):
    try:
        res = metric_service.publish_metric(code)
        return ok(res, f"已发布指标 {res.get('view_name') or code}")
    except Exception as e:
        return fail(str(e))


@metric_bp.route("/publish-all", methods=["POST"])
@admin_required
def metric_publish_all():
    res = metric_service.publish_all_metrics()
    ok_cnt = sum(1 for r in res if r.get("ok"))
    return ok({"results": res, "published": ok_cnt, "total": len(res)}, f"已发布 {ok_cnt}/{len(res)} 个指标视图")


@metric_bp.route("/sql/validate", methods=["POST"])
@admin_required
def metric_sql_validate():
    body = request.get_json(silent=True) or {}
    try:
        return ok(metric_service.validate_metric_sql(body))
    except Exception as e:
        return fail(str(e))


@metric_bp.route("/sql/dry-run", methods=["POST"])
@admin_required
def metric_sql_dry_run():
    body = request.get_json(silent=True) or {}
    try:
        return ok(metric_service.dry_run_metric_sql(body))
    except Exception as e:
        return fail(str(e))


@metric_bp.route("/<code>/preview", methods=["GET"])
@login_required
def metric_preview(code):
    try:
        return ok(metric_service.preview_metric(code))
    except Exception as e:
        return fail(str(e))


# --- 术语同义词 ---
@metric_bp.route("/terms", methods=["GET"])
@login_required
def term_list():
    return ok(metric_service.list_terms())


@metric_bp.route("/terms", methods=["POST"])
@admin_required
def term_create():
    body = request.get_json(silent=True) or {}
    try:
        return ok(metric_service.save_term(body), "已新增术语")
    except ValueError as e:
        return fail(str(e))


@metric_bp.route("/terms/<int:tid>", methods=["PUT"])
@admin_required
def term_update(tid):
    body = request.get_json(silent=True) or {}
    try:
        return ok(metric_service.save_term(body, tid), "已更新术语")
    except ValueError as e:
        return fail(str(e))


@metric_bp.route("/terms/<int:tid>", methods=["DELETE"])
@admin_required
def term_delete(tid):
    metric_service.delete_term(tid)
    return ok(message="已删除术语")


# --- SQL 示例（Few-shot）---
@metric_bp.route("/examples", methods=["GET"])
@login_required
def example_list():
    return ok(metric_service.list_examples())


@metric_bp.route("/examples", methods=["POST"])
@admin_required
def example_create():
    body = request.get_json(silent=True) or {}
    try:
        return ok(metric_service.save_example(body), "已新增 SQL 示例")
    except ValueError as e:
        return fail(str(e))


@metric_bp.route("/examples/<int:eid>", methods=["PUT"])
@admin_required
def example_update(eid):
    body = request.get_json(silent=True) or {}
    try:
        return ok(metric_service.save_example(body, eid), "已更新 SQL 示例")
    except ValueError as e:
        return fail(str(e))


@metric_bp.route("/examples/<int:eid>", methods=["DELETE"])
@admin_required
def example_delete(eid):
    metric_service.delete_example(eid)
    return ok(message="已删除 SQL 示例")


# --- 权限策略 ---
@metric_bp.route("/policies", methods=["GET"])
@login_required
def policy_list():
    user = dict(getattr(g, "user", {}) or {})
    if user.get("role") == "admin":
        users = query("SELECT id, username, nickname, role FROM sys_user WHERE status=1 ORDER BY id ASC")
        return ok({
            "items": metric_service.list_policies(),
            "users": users,
            "my_policy": metric_service.resolve_user_policy(user),
        })
    return ok({
        "items": [],
        "users": [],
        "my_policy": metric_service.resolve_user_policy(user),
    })


@metric_bp.route("/policies", methods=["POST"])
@admin_required
def policy_create():
    body = request.get_json(silent=True) or {}
    try:
        return ok(metric_service.save_policy(body), "已新增权限策略")
    except ValueError as e:
        return fail(str(e))


@metric_bp.route("/policies/<int:pid>", methods=["PUT"])
@admin_required
def policy_update(pid):
    body = request.get_json(silent=True) or {}
    try:
        return ok(metric_service.save_policy(body, pid), "已更新权限策略")
    except ValueError as e:
        return fail(str(e))


@metric_bp.route("/policies/<int:pid>", methods=["DELETE"])
@admin_required
def policy_delete(pid):
    metric_service.delete_policy(pid)
    return ok(message="已删除权限策略")


# --- 白名单探索表目录（Channel B）---
@metric_bp.route("/tables", methods=["GET"])
@login_required
def whitelist_table_list():
    kw = request.args.get("keyword")
    return ok({
        "items": table_catalog_service.list_tables(keyword=kw),
        "dialects": query_compiler.list_supported_dialects(),
    })


@metric_bp.route("/tables/sync", methods=["POST"])
@admin_required
def whitelist_table_sync():
    try:
        res = table_catalog_service.sync_doris_tables()
        return ok(res, f"已同步 {res['synced']} 张 Doris 物理表（跳过 {res['skipped_views']} 个视图）")
    except Exception as e:
        return fail(str(e))


@metric_bp.route("/tables", methods=["POST"])
@admin_required
def whitelist_table_create():
    body = request.get_json(silent=True) or {}
    try:
        return ok(table_catalog_service.save_table(body), "已保存白名单探索表")
    except ValueError as e:
        return fail(str(e))


@metric_bp.route("/tables/<int:tid>", methods=["PUT"])
@admin_required
def whitelist_table_update(tid):
    body = request.get_json(silent=True) or {}
    try:
        return ok(table_catalog_service.save_table(body, tid), "已更新白名单探索表")
    except ValueError as e:
        return fail(str(e))


@metric_bp.route("/tables/<int:tid>", methods=["DELETE"])
@admin_required
def whitelist_table_delete(tid):
    table_catalog_service.delete_table(tid)
    return ok(message="已移除白名单探索表")


# --- 表关系白名单（JOIN 图，仅此处登记的关系允许在长尾探索中关联）---
@metric_bp.route("/relations", methods=["GET"])
@login_required
def relation_list():
    return ok(table_catalog_service.list_relations())


@metric_bp.route("/relations", methods=["POST"])
@admin_required
def relation_create():
    body = request.get_json(silent=True) or {}
    try:
        return ok(table_catalog_service.save_relation(body), "已新增表关联关系")
    except ValueError as e:
        return fail(str(e))


@metric_bp.route("/relations/<int:rid>", methods=["PUT"])
@admin_required
def relation_update(rid):
    body = request.get_json(silent=True) or {}
    try:
        return ok(table_catalog_service.save_relation(body, rid), "已更新表关联关系")
    except ValueError as e:
        return fail(str(e))


@metric_bp.route("/relations/<int:rid>", methods=["DELETE"])
@admin_required
def relation_delete(rid):
    table_catalog_service.delete_relation(rid)
    return ok(message="已删除表关联关系")


@metric_bp.route("/tables/retrieve-test", methods=["POST"])
@login_required
def whitelist_table_retrieve_test():
    body = request.get_json(silent=True) or {}
    question = (body.get("question") or "").strip()
    top_k = int(body.get("top_k") or 3)
    if not question:
        return fail("请输入测试问题")
    user = dict(getattr(g, "user", {}) or {})
    policy = metric_service.resolve_user_policy(user)
    terms = metric_service.list_terms(enabled_only=True)
    q_low = question.lower()
    matched_terms = [
        t for t in terms
        if any(w.strip().lower() in q_low for w in ([t.get("term") or ""] + (t.get("synonyms") or "").split(",")) if w.strip())
    ]
    res = table_catalog_service.retrieve_tables(question, user=user, policy=policy, matched_terms=matched_terms, top_k=top_k)
    return ok(res)
