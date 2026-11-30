# -*- coding: utf-8 -*-
"""统一混合索引（Vector RAG + 关键词 IDF + 术语扩展）。

被以下几类对象共用，避免通道 A / 通道 B 各自维护一套召回逻辑：
- table   ：白名单探索表（表名、业务名、表注释、启用字段及字段注释）
- metric  ：标准指标（名称、编码、口径说明、退款口径、关联术语同义词）
- term    ：业务术语同义词（term、synonyms、description）
- example ：已审核 SQL 示例（question、metric_code、description）

打分公式与原通道 B 保持一致：
    kw_score     = raw / (raw + 4)，raw = Σ idf(命中词) + 0.8 * Σ idf(字段命中词)
    vec_score    = max(0, cosine)  （FAISS IndexFlatIP，精确检索）
    hybrid_score = 0.55 * kw_score + 0.45 * vec_score

注意：向量来自 HashingEmbedder（字符 n-gram 哈希），不是神经语义模型；
FAISS 只负责近邻检索，语义质量取决于向量生成方式。
"""
from __future__ import annotations

import math
import re
import threading

import faiss
import numpy as np

from services.rag_service import HashingEmbedder

_EMBEDDER = HashingEmbedder(dim=384)


def tokenize(text: str) -> list[str]:
    """中英文词元 + 中文 2/3-gram，用于关键词 IDF 召回。"""
    raw = (text or "").lower()
    tokens: list[str] = []
    for w in re.findall(r"[a-z][a-z0-9_]{1,}", raw):
        tokens.append(w)
        if "_" in w:
            tokens.extend([p for p in w.split("_") if len(p) >= 2])
    for seg in re.findall(r"[\u4e00-\u9fff]{2,}", raw):
        tokens.append(seg)
        for i in range(len(seg) - 1):
            tokens.append(seg[i:i + 2])
        if len(seg) >= 3:
            for i in range(len(seg) - 2):
                tokens.append(seg[i:i + 3])
    return tokens


class HybridCollection:
    """单一索引集合。调用方提供 loader 返回文档列表；写入后调用 invalidate() 触发惰性重建。"""

    def __init__(self, name: str):
        self.name = name
        self._lock = threading.Lock()
        self._dirty = True
        self._index = None
        self._docs: list[dict] = []
        self._idf: dict[str, float] = {}

    def invalidate(self):
        with self._lock:
            self._dirty = True

    def _build(self, raw_docs: list[dict]):
        docs = []
        df: dict[str, int] = {}
        for d in raw_docs:
            text = d.get("text") or ""
            tokens = set(tokenize(text))
            col_tokens = set(tokenize(d.get("field_text") or ""))
            for tok in tokens:
                df[tok] = df.get(tok, 0) + 1
            docs.append({**d, "tokens": tokens, "col_tokens": col_tokens})
        n_docs = max(len(docs), 1)
        self._idf = {tok: math.log((n_docs + 1.0) / (c + 0.5)) + 1.0 for tok, c in df.items()}
        if docs:
            vecs = _EMBEDDER.encode([d.get("text") or "" for d in docs], normalize_embeddings=True)
            index = faiss.IndexFlatIP(vecs.shape[1])
            index.add(vecs)
        else:
            index = faiss.IndexFlatIP(_EMBEDDER.dim)
        self._index = index
        self._docs = docs

    def _ensure(self, loader):
        with self._lock:
            if self._dirty or self._index is None:
                self._build(loader() or [])
                self._dirty = False

    def search(self, loader, query: str, extra_words: list[str] | None = None, top_k: int = 5,
               min_score: float = 0.0) -> dict:
        """返回按 hybrid_score 降序的命中列表（已截断为 top_k，不做权限过滤，由调用方后置过滤）。"""
        self._ensure(loader)
        expanded = f"{query or ''} {' '.join(extra_words or [])}".strip()
        q_tokens = set(tokenize(expanded))
        docs = self._docs
        if not docs:
            return {"items": [], "expanded_keywords": sorted(set(extra_words or []))[:12], "total": 0}

        vec_scores: dict[int, float] = {}
        if expanded:
            q_vec = _EMBEDDER.encode([expanded], normalize_embeddings=True)
            k_search = min(len(docs), max(top_k * 8, 20))
            scores, idxs = self._index.search(q_vec, k_search)
            for sc, idx in zip(scores[0], idxs[0]):
                if idx >= 0:
                    vec_scores[int(idx)] = max(0.0, float(sc))

        items = []
        for idx, d in enumerate(docs):
            kw_hits = q_tokens & d["tokens"]
            col_hits = q_tokens & d["col_tokens"]
            raw = sum(self._idf.get(t, 1.0) for t in kw_hits) + 0.8 * sum(self._idf.get(t, 1.0) for t in col_hits)
            kw_score = raw / (raw + 4.0) if raw > 0 else 0.0
            v_score = vec_scores.get(idx, 0.0)
            hybrid = round(0.55 * kw_score + 0.45 * v_score, 4)
            if hybrid < min_score and not kw_hits:
                continue
            items.append({
                "id": d.get("id"),
                "payload": d.get("payload"),
                "hybrid_score": hybrid,
                "keyword_score": round(kw_score, 4),
                "vector_score": round(v_score, 4),
                "matched_keywords": sorted(kw_hits)[:10],
            })
        items.sort(key=lambda x: x["hybrid_score"], reverse=True)
        return {
            "items": items[: max(1, int(top_k or 5))],
            "expanded_keywords": sorted(set(extra_words or []))[:12],
            "total": len(docs),
        }


_COLLECTIONS: dict[str, HybridCollection] = {}


def collection(name: str) -> HybridCollection:
    if name not in _COLLECTIONS:
        _COLLECTIONS[name] = HybridCollection(name)
    return _COLLECTIONS[name]


def invalidate(name: str):
    collection(name).invalidate()


def invalidate_all():
    for c in _COLLECTIONS.values():
        c.invalidate()
