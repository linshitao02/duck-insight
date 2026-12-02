# -*- coding: utf-8 -*-
import json

from flask import Blueprint, Response, g, request

from services import chat_service, metric_service
from services.llm_service import LLMService
from services.rag_service import get_rag_service
from utils.auth import admin_required, login_required
from utils.paging import paginate_args
from utils.response import fail, ok

llm_bp = Blueprint("llm", __name__, url_prefix="/api")


@llm_bp.route("/llm/list", methods=["GET"])
@login_required
def llm_list():
    return ok(paginate_args(LLMService.list_llm(), request.args))


@llm_bp.route("/llm", methods=["POST"])
@login_required
def llm_create():
    body = request.get_json(silent=True) or {}
    try:
        return ok(LLMService.save_llm(body), "已保存")
    except ValueError as e:
        return fail(str(e))


@llm_bp.route("/llm/<int:cid>", methods=["PUT"])
@login_required
def llm_update(cid):
    body = request.get_json(silent=True) or {}
    try:
        return ok(LLMService.save_llm(body, cid), "已更新")
    except ValueError as e:
        return fail(str(e))


@llm_bp.route("/llm/<int:cid>", methods=["DELETE"])
@login_required
def llm_delete(cid):
    LLMService.delete_llm(cid)
    return ok(message="已删除")


@llm_bp.route("/llm/<int:cid>/test", methods=["POST"])
@login_required
def llm_test(cid):
    body = request.get_json(silent=True) or {}
    message = body.get("message") or "你好，请用一句话介绍你自己。"
    cfg = LLMService.get_llm(cid, with_secret=True)
    if not cfg:
        return fail("配置不存在")

    def generate():
        try:
            for chunk in LLMService.stream_complete(
                [{"role": "user", "content": message}], cfg
            ):
                yield f"data: {json.dumps({'content': chunk}, ensure_ascii=False)}\n\n"
            yield "data: {\"done\": true}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"

    return Response(generate(), mimetype="text/event-stream")


@llm_bp.route("/prompt/list", methods=["GET"])
@login_required
def prompt_list():
    qa = request.args.get("qa_only")
    qa_only = None if qa is None else int(qa)
    return ok(paginate_args(LLMService.list_prompts(
        request.args.get("scene"),
        qa_only,
        request.args.get("prompt_kind"),
    ), request.args))


@llm_bp.route("/prompt", methods=["POST"])
@login_required
def prompt_create():
    body = request.get_json(silent=True) or {}
    return ok(LLMService.save_prompt(body), "已保存")


@llm_bp.route("/prompt/<int:pid>", methods=["PUT"])
@login_required
def prompt_update(pid):
    body = request.get_json(silent=True) or {}
    return ok(LLMService.save_prompt(body, pid), "已更新")


@llm_bp.route("/prompt/<int:pid>", methods=["DELETE"])
@login_required
def prompt_delete(pid):
    LLMService.delete_prompt(pid)
    return ok(message="已删除")


@llm_bp.route("/rag/status", methods=["GET"])
@login_required
def rag_status():
    return ok(get_rag_service().status())


@llm_bp.route("/rag/docs", methods=["GET"])
@login_required
def rag_docs():
    user = dict(getattr(g, "user", {}) or {})
    return ok(get_rag_service().list_docs(
        page=request.args.get("page") or 1,
        page_size=request.args.get("page_size") or 10,
        keyword=request.args.get("keyword"),
        user=user,
    ))


@llm_bp.route("/rag/docs/detail", methods=["GET"])
@login_required
def rag_doc_detail():
    name = request.args.get("name")
    if not name:
        return fail("缺少文件名")
    user = dict(getattr(g, "user", {}) or {})
    try:
        row = get_rag_service().get_doc(name, user=user)
    except PermissionError as e:
        return fail(str(e), code=403)
    return ok(row) if row else fail("文档不存在")


@llm_bp.route("/rag/docs/permission", methods=["PUT"])
@admin_required
def rag_doc_permission():
    body = request.get_json(silent=True) or {}
    name = body.get("doc_name") or body.get("name")
    if not name:
        return fail("缺少文件名")
    try:
        return ok(metric_service.save_doc_permission(name, body), "已更新文档权限")
    except ValueError as e:
        return fail(str(e))


@llm_bp.route("/rag/chunks", methods=["GET"])
@login_required
def rag_chunks():
    user = dict(getattr(g, "user", {}) or {})
    return ok(get_rag_service().list_chunks(
        source=request.args.get("source"),
        page=request.args.get("page") or 1,
        page_size=request.args.get("page_size") or 20,
        user=user,
    ))


@llm_bp.route("/rag/docs", methods=["POST"])
@login_required
def rag_upload():
    f = request.files.get("file")
    if not f:
        return fail("请选择文档")
    try:
        res = get_rag_service().save_doc(f)
        # 若上传时携带密级/分类则一并保存权限
        if request.form.get("access_level") or request.form.get("category"):
            metric_service.save_doc_permission(res["name"], {
                "doc_code": request.form.get("doc_code") or "",
                "title": request.form.get("title") or res["name"],
                "category": request.form.get("category") or "业务制度",
                "department": request.form.get("department") or "数据中台",
                "access_level": request.form.get("access_level") or "public",
            })
        return ok(res, "已入库并重建索引")
    except Exception as e:
        return fail(str(e))


@llm_bp.route("/rag/docs", methods=["DELETE"])
@login_required
def rag_delete():
    name = (request.get_json(silent=True) or {}).get("name") or request.args.get("name")
    if not name:
        return fail("缺少文件名")
    get_rag_service().delete_doc(name)
    return ok(message="已删除")


@llm_bp.route("/rag/rebuild", methods=["POST"])
@login_required
def rag_rebuild():
    get_rag_service().rebuild()
    return ok(get_rag_service().status(), "索引已重建")


@llm_bp.route("/rag/ask", methods=["POST"])
@login_required
def rag_ask():
    body = request.get_json(silent=True) or {}
    question = (body.get("question") or "").strip()
    if not question:
        return fail("请输入问题")
    user = dict(getattr(g, "user", {}) or {})
    category = body.get("category") or None
    top_k = int(body.get("top_k") or 4)
    try:
        search_res = get_rag_service().search(
            question, top_k=top_k, user=user, category=category, return_meta=True
        )
        snippets = search_res.get("snippets") or []
        denied_count = int(search_res.get("denied_count") or 0)
        denied_levels = search_res.get("denied_levels") or []
        access_blocked = bool(search_res.get("access_blocked")) or (not snippets and denied_count > 0)

        if access_blocked:
            ans = chat_service._blocked_doc_answer(denied_levels, user)
            return ok({
                "answer": ans,
                "snippets": [],
                "citations": [],
                "access_blocked": True,
                "denied_count": denied_count,
                "denied_levels": denied_levels,
            })

        if not snippets:
            return ok({
                "answer": "未在当前账号有权查阅的制度文档中检索到相关条款，请尝试更换关键词或联系管理员补充文档。",
                "snippets": [],
                "citations": [],
                "access_blocked": False,
                "denied_count": denied_count,
                "denied_levels": denied_levels,
            })

        # 构造带 [1] 原文编号的制度问答提示词
        ctx_lines = []
        for s in snippets:
            ctx_lines.append(
                f"[{s['ref_no']}] 《{s.get('doc_title') or s['source']}》({s.get('doc_code') or s['source']}) "
                f"章节:{s.get('heading') or '正文'} 行号:L{s.get('line_start', 1)}-L{s.get('line_end', 1)}\n{s['text']}"
            )
        messages = [
            {
                "role": "system",
                "content": (
                    "你是企业制度文档问答助手。你必须严格依据给定的【制度原文】回答问题，"
                    "每个关键结论和数字末尾必须使用 [1]、[2] 标注引用来源编号，严禁编造原文中不存在的规则或数字。"
                ),
            },
            {
                "role": "user",
                "content": f"【制度原文】\n" + "\n\n".join(ctx_lines) + f"\n\n【问题】\n{question}",
            },
        ]
        cfg, _ = LLMService._resolve(body.get("llm_config_id"), body.get("prompt_id"), None)
        try:
            answer = LLMService.chat_complete(messages, cfg)
        except Exception:
            answer = chat_service._fallback_cited_answer(snippets)

        return ok({
            "answer": answer,
            "snippets": snippets,
            "citations": snippets,
            "access_blocked": False,
            "denied_count": denied_count,
            "denied_levels": denied_levels,
        })
    except Exception as e:
        return fail(str(e))
