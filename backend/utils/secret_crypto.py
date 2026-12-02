# -*- coding: utf-8 -*-
"""敏感字段加解密（LLM API Key 等）。

- 密文统一前缀 enc:v1:，便于识别与兼容历史明文迁移
- 密钥优先读环境变量 DUCK_SECRET_KEY；否则持久化到 storage/secrets/app.key
- 绝不把明文密钥写入源码或日志
"""
from __future__ import annotations

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken

from config import STORAGE_DIR

_ENC_PREFIX = "enc:v1:"
_KEY_FILE = os.path.join(STORAGE_DIR, "secrets", "app.key")
_fernet: Fernet | None = None


def _derive_fernet_key(raw: str | bytes) -> bytes:
    """把任意长度密钥材料稳定派生为 Fernet urlsafe 32-byte key。"""
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    digest = hashlib.sha256(raw).digest()
    return base64.urlsafe_b64encode(digest)


def _load_or_create_key() -> bytes:
    env = (os.environ.get("DUCK_SECRET_KEY") or os.environ.get("SECRET_KEY") or "").strip()
    if env:
        return _derive_fernet_key(env)
    os.makedirs(os.path.dirname(_KEY_FILE), exist_ok=True)
    if os.path.isfile(_KEY_FILE):
        with open(_KEY_FILE, "rb") as f:
            data = f.read().strip()
        if data:
            # 兼容：已是 Fernet key，或任意材料
            try:
                Fernet(data)
                return data
            except Exception:
                return _derive_fernet_key(data)
    key = Fernet.generate_key()
    with open(_KEY_FILE, "wb") as f:
        f.write(key)
    try:
        os.chmod(_KEY_FILE, 0o600)
    except Exception:
        pass
    return key


def _get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        _fernet = Fernet(_load_or_create_key())
    return _fernet


def is_encrypted(value: str | None) -> bool:
    return bool(value) and str(value).startswith(_ENC_PREFIX)


def encrypt_secret(plain: str | None) -> str:
    text = (plain or "").strip()
    if not text:
        return ""
    if is_encrypted(text):
        return text
    token = _get_fernet().encrypt(text.encode("utf-8")).decode("ascii")
    return _ENC_PREFIX + token


def decrypt_secret(value: str | None) -> str:
    """解密；历史明文原样返回。解密失败时返回空，避免把密文当 Key 发出去。"""
    text = value or ""
    if not text:
        return ""
    if not is_encrypted(text):
        return text
    token = text[len(_ENC_PREFIX):]
    try:
        return _get_fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError):
        return ""


def mask_secret(value: str | None, keep_head: int = 3, keep_tail: int = 4) -> str:
    """展示用掩码，不暴露中间内容。本地占位 ollama 原样显示。"""
    plain = decrypt_secret(value) if is_encrypted(value) else (value or "")
    if not plain:
        return ""
    if plain.lower() == "ollama":
        return "ollama"
    n = len(plain)
    if n <= keep_head + keep_tail:
        return "•" * max(n, 8)
    return f"{plain[:keep_head]}{'•' * min(12, n - keep_head - keep_tail)}{plain[-keep_tail:]}"


def looks_like_masked_placeholder(value: str | None) -> bool:
    """前端未改密钥时可能提交空串或掩码占位。"""
    text = (value or "").strip()
    if not text:
        return True
    if text.startswith("••••") or set(text) <= {"•", "*"}:
        return True
    if text in ("********", "******", "__KEEP__", "__UNCHANGED__"):
        return True
    return False
