"""上传文件落盘：租户/知识库目录 + 随机键，路径不来自用户输入。"""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
from pathlib import Path
from uuid import uuid4

from blissagent.config import Settings

logger = logging.getLogger(__name__)


def _safe_segment(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", value).strip("_")
    if not cleaned:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
    return cleaned[:64]


def _root(settings: Settings) -> Path:
    root = settings.upload_root().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _target(root: Path, key: str) -> Path:
    target = (root / key).resolve()
    if target == root or root not in target.parents:
        raise RuntimeError("非法的存储路径")
    return target


def store_file(
    settings: Settings,
    *,
    tenant_id: str,
    knowledge_base_id: str,
    suffix: str,
    content: bytes,
) -> str:
    root = _root(settings)
    key = f"{_safe_segment(tenant_id)}/{_safe_segment(knowledge_base_id)}/{uuid4().hex}{suffix}"
    target = _target(root, key)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return key


def delete_file(settings: Settings, key: str) -> None:
    if not key:
        return
    try:
        root = _root(settings)
        _target(root, key).unlink(missing_ok=True)
    except (OSError, RuntimeError):
        logger.warning("删除上传文件失败 key=%s", key)


def delete_knowledge_base_files(
    settings: Settings, *, tenant_id: str, knowledge_base_id: str
) -> None:
    try:
        root = _root(settings)
        folder = (root / _safe_segment(tenant_id) / _safe_segment(knowledge_base_id)).resolve()
        if root not in folder.parents:
            return
        shutil.rmtree(folder, ignore_errors=True)
    except OSError:
        logger.warning("删除知识库文件目录失败 knowledge_base_id=%s", knowledge_base_id)
