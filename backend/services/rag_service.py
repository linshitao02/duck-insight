# -*- coding: utf-8 -*-
from __future__ import annotations

import hashlib
import os
import pickle
import re
import threading
from datetime import datetime

import faiss
import numpy as np

from config import (
    KNOWLEDGE_DOCS_DIR, RAG_CHUNK_OVERLAP, RAG_CHUNK_SIZE,
    RAG_INDEX_DIR, RAG_SCORE_THRESHOLD, RAG_TOP_K,
)

_LOCK = threading.Lock()
ALLOWED_EXTS = {".pdf", ".md", ".txt", ".docx"}
PROTECTED = {"readme.md"}
CHUNKER_VERSION = "recursive-v3-cite"
INDEX_FILE = "index.faiss"
META_FILE = "meta.pkl"

# LangChain RecursiveCharacterTextSplitter 同款：先大后小的分隔符 + 窗口重叠
_SEPARATORS = ["\n\n", "\n", "。", "！", "？", "；", ". ", "! ", "? ", "; ", "，", ",", " ", ""]


class HashingEmbedder:
    def __init__(self, dim=384):
        self.dim = dim

    def encode(self, texts, normalize_embeddings=True):
        vecs = np.stack([self._embed_one(t) for t in texts]).astype(np.float32)
        if normalize_embeddings:
            norms = np.linalg.norm(vecs, axis=1, keepdims=True)
            vecs = vecs / np.maximum(norms, 1e-8)
        return vecs

    def _embed_one(self, text):
        vec = np.zeros(self.dim, dtype=np.float32)
        raw = (text or "").strip().lower()
        if not raw:
            return vec
        for n in (1, 2, 3):
            for i in range(len(raw) - n + 1):
                gram = raw[i:i + n]
                h = hashlib.md5(gram.encode("utf-8")).digest()
                idx = int.from_bytes(h[:4], "little") % self.dim
                vec[idx] += 1.0 if n == 1 else float(n)
        for token in re.findall(r"[\u4e00-\u9fff]+|[a-zA-Z0-9_]+", raw):
            h = hashlib.md5(token.encode("utf-8")).digest()
            idx = int.from_bytes(h[:4], "little") % self.dim
            vec[idx] += 3.0
        return vec


def _read_file(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in {".md", ".txt"}:
        return open(path, encoding="utf-8", errors="ignore").read()
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(path)
            return "\n".join([(p.extract_text() or "") for p in reader.pages])
        except Exception:
            return ""
    if ext == ".docx":
        try:
            import docx
            doc = docx.Document(path)
            return "\n".join([p.text for p in doc.paragraphs])
        except Exception:
            return ""
    return ""


def _split_keep(text, sep):
    if sep == "":
        return list(text)
    parts = text.split(sep)
    out = []
    for i, part in enumerate(parts):
        if i < len(parts) - 1:
            out.append(part + sep)
        elif part:
            out.append(part)
    return [p for p in out if p]


def _merge_splits(splits, size, overlap):
    chunks = []
    current = []
    total = 0
    for piece in splits:
        plen = len(piece)
        if current and total + plen > size:
            joined = "".join(current).strip()
            if joined:
                chunks.append(joined)
            while current and (total > overlap or total + plen > size):
                dropped = current.pop(0)
                total -= len(dropped)
            if total + plen > size:
                current = []
                total = 0
        current.append(piece)
        total += plen
    if current:
        joined = "".join(current).strip()
        if joined:
            chunks.append(joined)
    return chunks


def _recursive_split(text, separators, size, overlap):
    if len(text) <= size:
        return [text] if text.strip() else []
    sep = ""
    rest = []
    for i, candidate in enumerate(separators):
        if candidate == "" or candidate in text:
            sep = candidate
            rest = separators[i + 1:]
            break
    pieces = _split_keep(text, sep)
    acc = []
    small = []
    for piece in pieces:
        if len(piece) <= size:
            small.append(piece)
            continue
        if small:
            acc.extend(_merge_splits(small, size, overlap))
            small = []
        acc.extend(_recursive_split(piece, rest or [""], size, overlap))
    if small:
        acc.extend(_merge_splits(small, size, overlap))
    return acc


def _chunk_text(text, size=RAG_CHUNK_SIZE, overlap=RAG_CHUNK_OVERLAP):
    raw = (text or "").replace("\r\n", "\n").strip()
    if not raw:
        return []
    return _recursive_split(raw, list(_SEPARATORS), size, overlap)


def _locate_chunk_meta(raw_text: str, part: str, search_from: int = 0) -> tuple[int, int, str, int]:
    """定位切片在原文中的起止行号与所属章节标题，确保原文引用可追溯。"""
    raw = (raw_text or "").replace("\r\n", "\n")
    needle = (part or "").strip()
    if not raw or not needle:
        return 1, 1, "正文", search_from
    probe = needle[:min(len(needle), 64)]
    pos = raw.find(probe, max(0, search_from))
    if pos < 0:
        pos = raw.find(probe)
    if pos < 0:
        return 1, 1, "正文", search_from
    end_pos = min(len(raw), pos + len(needle))
    prefix = raw[:pos]
    line_start = prefix.count("\n") + 1
    line_end = line_start + needle.count("\n")

    # 查找片段内或片段前最近的 Markdown 标题
    heading = "正文"
    for line in (prefix + "\n" + needle.splitlines()[0]).splitlines():
        s = line.strip()
        if s.startswith("#"):
            heading = re.sub(r"^#+\s*", "", s).strip() or heading
    next_cursor = max(pos + 1, end_pos - RAG_CHUNK_OVERLAP)
    return line_start, line_end, heading, next_cursor


class RagService:
    _instance = None

    def __init__(self):
        self.docs_dir = KNOWLEDGE_DOCS_DIR
        self.index_dir = RAG_INDEX_DIR
        self.chunks = []
        self.vectors = None
        self.index = None
        self.embedder = HashingEmbedder()
        self.ready = False
        self.error = None
        os.makedirs(self.docs_dir, exist_ok=True)
        os.makedirs(self.index_dir, exist_ok=True)

    def _files(self):
        if not os.path.isdir(self.docs_dir):
            return []
        files = []
        for name in os.listdir(self.docs_dir):
            if os.path.splitext(name)[1].lower() in ALLOWED_EXTS and name.lower() not in PROTECTED:
                files.append(os.path.join(self.docs_dir, name))
        return sorted(files)

    @classmethod
    def instance(cls):
        if cls._instance is None:
            with _LOCK:
                if cls._instance is None:
                    svc = cls()
                    svc.load_or_build()
                    cls._instance = svc
        return cls._instance

    def _fingerprint(self):
        parts = []
        for path in self._files():
            st = os.stat(path)
            parts.append(f"{os.path.basename(path)}:{int(st.st_mtime)}:{st.st_size}")
        return "|".join(parts) + f"|{CHUNKER_VERSION}|dim={self.embedder.dim}|size={RAG_CHUNK_SIZE}|overlap={RAG_CHUNK_OVERLAP}"

    def status(self):
        return {
            "ready": self.ready,
            "file_count": len(self._files()),
            "chunk_count": len(self.chunks),
            "embedder": "hashing-384",
            "embedder_label": "哈希向量 384 维",
            "index": "faiss",
            "index_label": "FAISS IndexFlatIP",
            "chunker": CHUNKER_VERSION,
            "chunker_label": "Recursive Character Splitter",
            "chunk_size": RAG_CHUNK_SIZE,
            "chunk_overlap": RAG_CHUNK_OVERLAP,
            "supported": ["pdf", "md", "txt", "docx"],
            "error": self.error,
        }

    def _doc_perm_map(self):
        try:
            from services import metric_service
            return metric_service.list_doc_permissions()
        except Exception:
            return {}

    def _can_access(self, name, user):
        if not user:
            return True
        try:
            from services import metric_service
            return metric_service.can_user_access_doc(name, user)
        except Exception:
            return True

    def list_docs(self, page=1, page_size=10, keyword=None, user=None):
        keyword = (keyword or "").strip().lower()
        perm_map = self._doc_perm_map()
        counts = {}
        for c in self.chunks:
            src = c.get("source")
            counts[src] = counts.get(src, 0) + 1
        items = []
        is_admin = (user or {}).get("role") == "admin"
        for path in self._files():
            name = os.path.basename(path)
            perm = perm_map.get(name) or {
                "doc_code": "",
                "title": name,
                "category": "参考知识",
                "department": "公共知识库",
                "access_level": "public",
                "allowed_roles": ["admin", "analyst", "user"],
                "version": "V1.0",
                "remark": "",
            }
            can_access = self._can_access(name, user)
            if user and not is_admin and not can_access:
                continue
            if keyword and keyword not in name.lower() and keyword not in (perm.get("title") or "").lower():
                continue
            st = os.stat(path)
            items.append({
                "name": name,
                "size": st.st_size,
                "mtime": datetime.fromtimestamp(st.st_mtime).isoformat(),
                "chunk_count": counts.get(name, 0),
                "doc_code": perm.get("doc_code") or "",
                "title": perm.get("title") or name,
                "category": perm.get("category") or "参考知识",
                "department": perm.get("department") or "公共知识库",
                "access_level": perm.get("access_level") or "public",
                "allowed_roles": perm.get("allowed_roles") or ["admin", "analyst", "user"],
                "version": perm.get("version") or "V1.0",
                "remark": perm.get("remark") or "",
                "can_access": can_access,
            })
        # 制度文档优先排在前面
        items.sort(key=lambda x: (0 if x.get("doc_code") else 1, x.get("doc_code") or "", x["name"]))
        total = len(items)
        page = max(int(page or 1), 1)
        page_size = min(max(int(page_size or 10), 1), 100)
        start = (page - 1) * page_size
        return {
            "items": items[start:start + page_size],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    def get_doc(self, name, user=None):
        name = os.path.basename(name or "")
        path = os.path.join(self.docs_dir, name)
        if not os.path.isfile(path):
            return None
        if user and not self._can_access(name, user):
            raise PermissionError("无权查看该密级文档")
        perm_map = self._doc_perm_map()
        perm = perm_map.get(name) or {}
        st = os.stat(path)
        chunks = [c for c in self.chunks if c.get("source") == name]
        chunks = sorted(chunks, key=lambda x: int(x.get("idx") or 0))
        return {
            "name": name,
            "size": st.st_size,
            "mtime": datetime.fromtimestamp(st.st_mtime).isoformat(),
            "text": _read_file(path),
            "chunk_count": len(chunks),
            "chunks": chunks,
            "doc_code": perm.get("doc_code") or "",
            "title": perm.get("title") or name,
            "category": perm.get("category") or "参考知识",
            "department": perm.get("department") or "公共知识库",
            "access_level": perm.get("access_level") or "public",
            "allowed_roles": perm.get("allowed_roles") or ["admin", "analyst", "user"],
        }

    def list_chunks(self, source=None, page=1, page_size=20, user=None):
        rows = list(self.chunks)
        if source:
            rows = [c for c in rows if c.get("source") == os.path.basename(source)]
        if user:
            rows = [c for c in rows if self._can_access(c.get("source"), user)]
        total = len(rows)
        page = max(int(page or 1), 1)
        page_size = min(max(int(page_size or 20), 1), 200)
        start = (page - 1) * page_size
        return {
            "items": rows[start:start + page_size],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    def save_doc(self, file_storage):
        name = os.path.basename(file_storage.filename)
        ext = os.path.splitext(name)[1].lower()
        if ext not in ALLOWED_EXTS:
            raise ValueError("仅支持 pdf/md/txt/docx")
        path = os.path.join(self.docs_dir, name)
        file_storage.save(path)
        self.rebuild()
        return {"name": name}

    def delete_doc(self, name):
        path = os.path.join(self.docs_dir, os.path.basename(name))
        if os.path.isfile(path):
            os.remove(path)
        self.rebuild()

    def _index_path(self):
        return os.path.join(self.index_dir, INDEX_FILE)

    def _meta_path(self):
        return os.path.join(self.index_dir, META_FILE)

    def _write_index(self, index):
        blob = faiss.serialize_index(index)
        with open(self._index_path(), "wb") as f:
            np.save(f, blob)

    def _read_index(self):
        with open(self._index_path(), "rb") as f:
            blob = np.load(f)
        return faiss.deserialize_index(blob)

    def _new_index(self):
        return faiss.IndexFlatIP(int(self.embedder.dim))

    def load_or_build(self):
        try:
            if os.path.exists(self._index_path()) and os.path.exists(self._meta_path()):
                with open(self._meta_path(), "rb") as f:
                    payload = pickle.load(f)
                if payload.get("fingerprint") == self._fingerprint() and payload.get("chunks"):
                    self.chunks = payload.get("chunks") or []
                    self.index = self._read_index()
                    self.ready = True
                    return
        except Exception as e:
            self.error = str(e)
        self.rebuild()

    def rebuild(self):
        chunks = []
        for path in self._files():
            name = os.path.basename(path)
            text = _read_file(path)
            cursor = 0
            for i, part in enumerate(_chunk_text(text)):
                line_start, line_end, heading, cursor = _locate_chunk_meta(text, part, cursor)
                chunks.append({
                    "chunk_id": f"{name}#{i}",
                    "source": name,
                    "idx": i,
                    "heading": heading,
                    "line_start": line_start,
                    "line_end": line_end,
                    "text": part,
                    "char_len": len(part),
                })
        self.chunks = chunks
        self.index = self._new_index()
        if chunks:
            vectors = self.embedder.encode([c["text"] for c in chunks])
            self.vectors = np.ascontiguousarray(vectors, dtype=np.float32)
            self.index.add(self.vectors)
        else:
            self.vectors = np.zeros((0, self.embedder.dim), dtype=np.float32)
        self._write_index(self.index)
        with open(self._meta_path(), "wb") as f:
            pickle.dump({
                "chunks": self.chunks,
                "fingerprint": self._fingerprint(),
                "chunker": CHUNKER_VERSION,
            }, f)
        self.ready = True
        self.error = None

    def search(self, query_text, top_k=None, user=None, category=None, return_meta=False):
        if self.index is None or self.index.ntotal == 0 or not self.chunks:
            return {"snippets": [], "denied_count": 0, "denied_levels": []} if return_meta else []
        want = int(top_k or RAG_TOP_K)
        # 多召回一些候选，过滤掉无权访问的文档后仍能凑足 top_k
        probe_k = min(max(want * 5, 24), int(self.index.ntotal))
        q = np.ascontiguousarray(self.embedder.encode([query_text or ""]), dtype=np.float32)
        scores, idxs = self.index.search(q, probe_k)
        perm_map = self._doc_perm_map()
        out = []
        denied_count = 0
        denied_levels = set()
        denied_top_score = 0.0
        for score, i in zip(scores[0].tolist(), idxs[0].tolist()):
            if i < 0:
                continue
            fscore = float(score)
            if fscore < RAG_SCORE_THRESHOLD:
                continue
            chunk = self.chunks[int(i)]
            src = chunk.get("source")
            perm = perm_map.get(src) or {
                "doc_code": "",
                "title": src,
                "category": "参考知识",
                "department": "公共知识库",
                "access_level": "public",
                "allowed_roles": ["admin", "analyst", "user"],
            }
            if category and perm.get("category") != category:
                continue
            if user and not self._can_access(src, user):
                denied_count += 1
                denied_levels.add(perm.get("access_level") or "restricted")
                if fscore > denied_top_score:
                    denied_top_score = fscore
                continue
            item = dict(chunk)
            item["score"] = round(fscore, 4)
            item["ref_no"] = len(out) + 1
            item["doc_code"] = perm.get("doc_code") or ""
            item["doc_title"] = perm.get("title") or src
            item["category"] = perm.get("category") or "参考知识"
            item["department"] = perm.get("department") or "公共知识库"
            item["access_level"] = perm.get("access_level") or "public"
            out.append(item)
            if len(out) >= want:
                break
        allowed_top_score = max((float(x["score"]) for x in out), default=0.0)
        # 若最相关的命中是无权访问的机密/内部文档，则不拿低分无关文档凑数，直接触发权限拦截
        access_blocked = bool(
            denied_count > 0
            and (len(out) == 0 or denied_top_score >= allowed_top_score + 0.06)
        )
        if access_blocked:
            out = []
        if return_meta:
            return {
                "snippets": out,
                "denied_count": denied_count,
                "denied_levels": sorted(denied_levels),
                "access_blocked": access_blocked,
            }
        return out


def get_rag_service():
    return RagService.instance()
