# -*- coding: utf-8 -*-
"""vault_archive.py — 本地 Vault 归档 / 去重收敛公共动作。

规则：
- 重复条不物理删除，移入 `_archive/{answers|decisions}/`
- frontmatter 打 `status: superseded` + `superseded_by` / `archived_reason`
- 召回 / 审计 / claim_key 扫描默认忽略 `_archive`
"""
from __future__ import annotations

import re
from datetime import datetime, timezone, timedelta
from pathlib import Path

TZ = timezone(timedelta(hours=8))
ARCHIVE_ROOT_NAME = "_archive"
LIVE_DOC_DIRS = ("answers", "decisions", "references")


def now_iso() -> str:
    return datetime.now(TZ).replace(microsecond=0).isoformat()


def is_archived_path(path: Path) -> bool:
    return any(part == ARCHIVE_ROOT_NAME or part.startswith("_archive")
               for part in path.parts)


def parse_frontmatter(path: Path) -> tuple[dict[str, str], str, str]:
    """返回 (fm, body, raw_text)。"""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}, text, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text, text
    fm: dict[str, str] = {}
    for line in parts[1].splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        fm[k.strip()] = v.strip().strip('"').strip("'")
    return fm, parts[2], text


def _upsert_fm_line(text: str, key: str, value: str) -> str:
    line = '%s: "%s"' % (key, value.replace('"', "'"))
    pat = re.compile(r"^%s:.*$" % re.escape(key), re.M)
    if pat.search(text):
        return pat.sub(line, text, count=1)
    # 插在第二个 --- 之前
    parts = text.split("---", 2)
    if len(parts) < 3:
        return text
    block = parts[1]
    if not block.endswith("\n"):
        block += "\n"
    block += line + "\n"
    return "---" + block + "---" + parts[2]


def archive_doc(
    path: Path,
    *,
    vault: Path,
    reason: str,
    superseded_by: str = "",
    merge_into_claim_key: str = "",
) -> dict:
    """把 live 条目移入 _archive，并盖 superseded 戳。"""
    path = path.resolve()
    vault = vault.resolve()
    if not path.exists():
        return {"ok": False, "error": "file_missing", "path": str(path)}
    if is_archived_path(path):
        return {"ok": True, "already_archived": True, "path": str(path)}

    try:
        rel = path.relative_to(vault)
    except ValueError:
        return {"ok": False, "error": "outside_vault", "path": str(path)}

    # answers/xxx.md → _archive/answers/xxx.md
    dest = vault / ARCHIVE_ROOT_NAME / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        return {"ok": False, "error": "archive_exists", "path": str(dest)}

    text = path.read_text(encoding="utf-8")
    text = _upsert_fm_line(text, "status", "superseded")
    text = _upsert_fm_line(text, "archived_at", now_iso())
    text = _upsert_fm_line(text, "archived_reason", reason)
    if superseded_by:
        text = _upsert_fm_line(text, "superseded_by", superseded_by)
    if merge_into_claim_key:
        text = _upsert_fm_line(text, "merge_into_claim_key", merge_into_claim_key)

    dest.write_text(text, encoding="utf-8")
    path.unlink()
    return {
        "ok": True,
        "from": str(rel).replace("\\", "/"),
        "to": str(dest.relative_to(vault)).replace("\\", "/"),
        "superseded_by": superseded_by,
        "merge_into_claim_key": merge_into_claim_key,
        "reason": reason,
    }


def iter_live_docs(vault: Path, subs: tuple[str, ...] = ("answers", "decisions")):
    for sub in subs:
        d = vault / sub
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.md")):
            if is_archived_path(p):
                continue
            yield p
