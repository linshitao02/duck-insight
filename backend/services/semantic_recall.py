# -*- coding: utf-8 -*-
"""通道 A 语义召回：指标 / 术语 / 示例 统一走混合索引（hybrid_index），表召回复用 table_catalog_service。

每类召回 = 精确命中（子串匹配，优先保留，保证既有行为不退化）+ 混合召回 Top-K（语义/字面近似补充）。
精确命中项标记 recall=exact，只有它们可以参与规则解析的指标映射，混合命中仅作为 LLM 上下文。
"""
from __future__ import annotations

from services import hybrid_index, metric_service


# ---------------------------------------------------------------------------
# 文档加载器（写操作后由 metric_service 的 _invalidates 装饰器触发重建）
# ---------------------------------------------------------------------------
def _term_docs() -> list[dict]:
    docs = []
    for t in metric_service.list_terms(enabled_only=True):
        text = f"{t.get('term') or ''} {t.get('synonyms') or ''} {t.get('description') or ''} {t.get('metric_code') or ''}"
        docs.append({"id": t["id"], "text": text, "field_text": f"{t.get('term') or ''} {t.get('synonyms') or ''}", "payload": t})
    return docs


def _metric_docs() -> list[dict]:
    syn_by_metric: dict[str, list[str]] = {}
    for t in metric_service.list_terms(enabled_only=True):
        code = t.get("metric_code")
        if code:
            syn_by_metric.setdefault(code, []).append(f"{t.get('term') or ''} {t.get('synonyms') or ''}")
    docs = []
    for m in metric_service.list_metrics(published_only=True):
        syn = " ".join(syn_by_metric.get(m["code"], []))
        text = f"{m.get('name') or ''} {m['code']} {m.get('domain') or ''} {m.get('formula_note') or ''} {m.get('caliber_label') or ''} {syn}"
        docs.append({"id": m["code"], "text": text, "field_text": f"{m.get('name') or ''} {m['code']} {syn}", "payload": m})
    return docs


def _example_docs() -> list[dict]:
    docs = []
    for e in metric_service.list_examples(enabled_only=True):
        text = f"{e.get('question') or ''} {e.get('metric_code') or ''} {e.get('description') or ''}"
        docs.append({"id": e["id"], "text": text, "field_text": e.get("question") or "", "payload": e})
    return docs


# ---------------------------------------------------------------------------
# 精确命中（子串）
# ---------------------------------------------------------------------------
def exact_term_hits(question: str, terms: list[dict]) -> list[dict]:
    q_low = (question or "").lower()
    out = []
    for t in terms:
        words = [t.get("term") or ""] + [x.strip() for x in (t.get("synonyms") or "").split(",") if x.strip()]
        hits = [w for w in words if w and w.lower() in q_low]
        if hits:
            out.append({**t, "matched_words": hits, "recall": "exact"})
    return out


# ---------------------------------------------------------------------------
# 对外召回接口
# ---------------------------------------------------------------------------
def recall_terms(question: str, top_k: int = 6) -> list[dict]:
    exact = exact_term_hits(question, metric_service.list_terms(enabled_only=True))
    seen = {t["id"] for t in exact}
    out = list(exact)
    res = hybrid_index.collection("term").search(_term_docs, question, top_k=top_k, min_score=0.12)
    for it in res["items"]:
        p = it["payload"]
        if p["id"] in seen:
            continue
        seen.add(p["id"])
        out.append({**p, "recall": "hybrid", "hybrid_score": it["hybrid_score"], "matched_words": it["matched_keywords"]})
    return out


def recall_metrics(question: str, extra_terms: list[dict] | None = None, top_k: int = 6) -> list[dict]:
    """返回混合召回的已发布指标（未做权限过滤，由调用方按 visible 集合过滤）。"""
    extra = []
    for t in (extra_terms or []):
        extra.append(t.get("term") or "")
        extra.extend([x.strip() for x in (t.get("synonyms") or "").split(",") if x.strip()])
    res = hybrid_index.collection("metric").search(_metric_docs, question, extra_words=extra, top_k=top_k, min_score=0.08)
    return [{**it["payload"], "hybrid_score": it["hybrid_score"]} for it in res["items"]]


def recall_examples(question: str, top_k: int = 3) -> list[dict]:
    res = hybrid_index.collection("example").search(_example_docs, question, top_k=top_k, min_score=0.08)
    return [{**it["payload"], "hybrid_score": it["hybrid_score"]} for it in res["items"]]
