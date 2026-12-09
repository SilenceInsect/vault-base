#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vault_backfill_class_scope.py — 存量知识分类 / 分级回填 + 索引 + 标签染色。

knowledge_class（分类）：
  local_sensitive | general | skill_usage_tip | biz_decision | biz_hard_case

knowledge_scope（分级 / 可见范围，替换 share_scope 语义）：
  local | skill:{id} | project:{名} | biz:{类} | industry

流程：
  python scripts/vault_backfill_class_scope.py --dry-run   # 草案 + 报告，不写 MD
  python scripts/vault_backfill_class_scope.py --apply     # 写回 frontmatter + 刷新索引

规则（自动，可人工改草案后再 --apply）：
  1) vault_redact 命中密钥/本机路径 → class=local_sensitive, scope=local
  2) share_scope=private 或 is_candidate_shared=false 且无其它强信号 → 默认 scope=local
     （若 redact 未命中，class 仍按内容启发，但 scope 保持 local）
  3) 可共享候选 → 默认 scope=skill:{skill_id}（技能硬过滤标签）
  4) 正文/标题启发 class；项目名仅映射到 teams/*/team.yml 已登记项目（禁止凭空）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vault_archive import iter_live_docs, parse_frontmatter  # noqa: E402
from vault_event_log import CLASS_LABEL, SCOPE_LABEL  # noqa: E402
from vault_paths import vault_root  # noqa: E402
from vault_redact import (  # noqa: E402
    MACHINE_CATEGORIES,
    SECRET_PATTERNS,
    MACHINE_PATTERNS,
    scan as redact_scan,
)

TZ = timezone(timedelta(hours=8))
DOC_DIRS = ("answers", "decisions", "references")
DRAFT_REL = Path("_kb") / "class_scope_draft.json"
INDEX_JSON_REL = Path("_kb") / "class_scope_index.json"
INDEX_MD_REL = Path("_kb") / "class_scope_index.md"
STAIN_MD_REL = Path("_kb") / "class_scope_stain_report.md"

CLASS_IDS = tuple(CLASS_LABEL.keys())
SCOPE_HEADS = tuple(SCOPE_LABEL.keys())

TIP_RE = re.compile(
    r"(技巧|用法|召回|hook|适配|前置|索引策略|命令|MCP|安装|五步|提示)",
    re.I,
)
DECISION_RE = re.compile(r"(决策|口径|判定|定稿|选定|规则|契约|过滤|范围|替换)")
HARD_RE = re.compile(r"(难点|坑|根因|排查|不一致|失效|阻塞|复现)")
BIZ_RE = re.compile(r"(业务|战斗|武魂|副本|热更|对接|配置|伤害|训练场)")


def now_iso() -> str:
    return datetime.now(TZ).replace(microsecond=0).isoformat()


def load_registered_projects(repo_root: Path) -> dict[str, dict]:
    """从 teams/*/team.yml 读取已登记 project（C2，禁止凭空）。"""
    teams = repo_root / "teams"
    out: dict[str, dict] = {}
    if not teams.is_dir():
        return out
    for yml in teams.glob("*/*/team.yml"):
        text = yml.read_text(encoding="utf-8", errors="replace")
        data: dict[str, str] = {}
        for line in text.splitlines():
            if ":" not in line or line.strip().startswith("#"):
                continue
            k, v = line.split(":", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k in ("id", "project", "display_name", "team_name") or k == "project_confirmed":
                data[k] = v
        # 简易 aliases：match_aliases 块
        aliases: list[str] = []
        in_aliases = False
        for line in text.splitlines():
            if line.startswith("match_aliases:"):
                in_aliases = True
                continue
            if in_aliases:
                if line.startswith("  - "):
                    aliases.append(line[4:].strip().strip('"').strip("'"))
                elif line and not line.startswith(" "):
                    in_aliases = False
        proj = (data.get("project") or "").strip()
        if not proj:
            continue
        out[proj] = {
            "team_id": data.get("id") or "",
            "display_name": data.get("display_name") or proj,
            "aliases": aliases or [proj],
            "path": str(yml).replace("\\", "/"),
        }
    return out


def _upsert_fm(text: str, key: str, value: str, *, raw: bool = False) -> str:
    """写 frontmatter。raw=True 时 value 原样写入（用于 tags JSON 数组）。"""
    if raw:
        line = "%s: %s" % (key, value)
    else:
        line = '%s: "%s"' % (key, value.replace('"', "'"))
    pat = re.compile(r"^%s:.*$" % re.escape(key), re.M)
    if pat.search(text):
        return pat.sub(line, text, count=1)
    parts = text.split("---", 2)
    if len(parts) < 3:
        return text
    block = parts[1]
    if not block.endswith("\n"):
        block += "\n"
    block += line + "\n"
    return "---" + block + "---" + parts[2]


def _stain_tags(raw_tags: str, class_id: str, scope_head: str) -> str:
    """在 tags JSON 数组中追加染色标签（去重）。"""
    markers = ["class:%s" % class_id, "scope:%s" % scope_head]
    try:
        tags = json.loads(raw_tags) if raw_tags.strip().startswith("[") else []
        if not isinstance(tags, list):
            tags = []
    except Exception:
        tags = [t for t in re.split(r"[,，\s]+", raw_tags.strip()) if t] if raw_tags else []
    for m in markers:
        if m not in tags:
            tags.append(m)
    return json.dumps(tags, ensure_ascii=False)


# 分类用「正文敏感」：密钥类；或正文中的绝对路径（不含 frontmatter 的 owner/author_ip 误伤）
_SENSITIVE_CLASS_CATS = frozenset(
    name for name, _ in SECRET_PATTERNS
) | frozenset({"WIN_ABS_PATH", "UNIX_HOME_PATH", "MACHINE_ENV_HINT"})


def scan_body_redact(title: str, body: str):
    """只扫标题+正文，避免 frontmatter 的 owner=/author_ip 触发 OWNER_SCOPED/PRIVATE_IP。"""
    return redact_scan("%s\n%s" % (title or "", body or ""))


def infer_class(fm: dict, body: str, body_red) -> tuple[str, str]:
    cats = set(body_red.categories or [])
    if cats & _SENSITIVE_CLASS_CATS:
        return "local_sensitive", "body_secret_or_abs_path:%s" % ",".join(
            sorted(cats & _SENSITIVE_CLASS_CATS)
        )
    blob = "%s\n%s" % (fm.get("title") or "", body or "")
    doc_type = (fm.get("doc_type") or "").strip()
    if HARD_RE.search(blob):
        return "biz_hard_case", "title_or_body_hard"
    if doc_type == "decision" or DECISION_RE.search(blob):
        return "biz_decision", "decision_or_rule"
    if TIP_RE.search(blob):
        return "skill_usage_tip", "usage_tip_signal"
    if BIZ_RE.search(blob):
        return "biz_decision", "biz_signal"
    return "general", "default"


def infer_scope(
    fm: dict,
    body: str,
    *,
    body_red,
    projects: dict[str, dict],
) -> tuple[str, str]:
    # 正文命中密钥/本机路径/内网 IP → 强制 local（不可进共享语义）
    if body_red.hit and (
        set(body_red.categories) & (_SENSITIVE_CLASS_CATS | {"PRIVATE_IP"} | MACHINE_CATEGORIES)
    ):
        return "local", "body_redact_force_local"
    share = (fm.get("share_scope") or "private").strip().lower()
    cand = str(fm.get("is_candidate_shared") or "").strip().lower()
    skill = (fm.get("skill_id") or "").strip()
    blob = "%s\n%s" % (fm.get("title") or "", body or "")

    # 已登记项目命中 → project:{名}（仅库内项目）
    for proj, meta in projects.items():
        aliases = meta.get("aliases") or [proj]
        for a in aliases:
            if a and a.lower() in blob.lower():
                if skill and re.search(r"(技能|skill|召回|适配|金库|vault)", blob, re.I):
                    return "skill:%s" % skill, "skill_over_project"
                return "project:%s" % proj, "registered_project_alias"

    if share == "private" or cand in ("false", "0", "no"):
        # 私有默认 local；可复用 skill 技巧仍打 skill 标签便于本机按技能召回
        if skill and (TIP_RE.search(blob) or DECISION_RE.search(blob)):
            return "skill:%s" % skill, "private_but_skill_tagged"
        if skill:
            return "skill:%s" % skill, "private_default_skill_tag"
        return "local", "private_or_not_shared"

    if skill:
        return "skill:%s" % skill, "shared_default_skill"
    return "industry", "shared_no_skill"


def classify_doc(
    path: Path,
    *,
    projects: dict[str, dict],
) -> dict:
    fm, body, raw = parse_frontmatter(path)
    if not fm:
        return {
            "path": path.as_posix(),
            "uuid": "",
            "skip": "缺少 frontmatter",
        }
    body_red = scan_body_redact(fm.get("title") or "", body)
    # 全量 redact 仅作诊断，不直接决定 class（避免 fm 误伤）
    full_red = redact_scan(raw)
    class_id, class_why = infer_class(fm, body, body_red)
    scope_id, scope_why = infer_scope(
        fm, body, body_red=body_red, projects=projects
    )
    scope_head = scope_id.split(":", 1)[0]
    return {
        "path": path.as_posix(),
        "uuid": fm.get("uuid") or "",
        "skill_id": fm.get("skill_id") or "",
        "doc_type": fm.get("doc_type") or "",
        "title": fm.get("title") or "",
        "share_scope_old": fm.get("share_scope") or "",
        "is_candidate_shared": fm.get("is_candidate_shared") or "",
        "knowledge_class": class_id,
        "knowledge_class_label": CLASS_LABEL.get(class_id, class_id),
        "knowledge_scope": scope_id,
        "knowledge_scope_label": SCOPE_LABEL.get(scope_head, scope_head),
        "class_reason": class_why,
        "scope_reason": scope_why,
        "redact_hit": bool(body_red.hit),
        "redact_categories": list(body_red.categories),
        "full_redact_categories": list(full_red.categories),
        "had_class": bool(fm.get("knowledge_class")),
        "had_scope": bool(fm.get("knowledge_scope")),
        "stain": {
            "class_tag": "class:%s" % class_id,
            "scope_tag": "scope:%s" % scope_head,
            "color": {
                "local_sensitive": "red",
                "general": "gray",
                "skill_usage_tip": "blue",
                "biz_decision": "green",
                "biz_hard_case": "orange",
            }.get(class_id, "gray"),
            "scope_color": {
                "local": "red",
                "skill": "blue",
                "project": "purple",
                "biz": "teal",
                "industry": "gold",
            }.get(scope_head, "gray"),
        },
    }


def collect(root: Path, projects: dict[str, dict]) -> list[dict]:
    items = []
    for p in iter_live_docs(root, DOC_DIRS):
        items.append(classify_doc(p, projects=projects))
    return items


def write_index(root: Path, items: list[dict], projects: dict[str, dict]) -> dict:
    live = [i for i in items if not i.get("skip")]
    by_class = Counter(i["knowledge_class"] for i in live)
    by_scope_head = Counter(i["knowledge_scope"].split(":", 1)[0] for i in live)
    by_skill = Counter(i.get("skill_id") or "(none)" for i in live)

    index = {
        "schema_version": 1,
        "updated_at": now_iso(),
        "doc_count": len(live),
        "skipped": len(items) - len(live),
        "registered_projects": projects,
        "by_class": dict(by_class),
        "by_scope_head": dict(by_scope_head),
        "by_skill": dict(by_skill),
        "items": [
            {
                "uuid": i.get("uuid"),
                "skill_id": i.get("skill_id"),
                "title": i.get("title"),
                "path": i.get("path"),
                "knowledge_class": i.get("knowledge_class"),
                "knowledge_scope": i.get("knowledge_scope"),
                "stain": i.get("stain"),
            }
            for i in live
        ],
    }
    jp = root / INDEX_JSON_REL
    jp.parent.mkdir(parents=True, exist_ok=True)
    jp.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# 知识分类 / 分级索引",
        "",
        "updated_at: `%s`" % index["updated_at"],
        "",
        "## 汇总",
        "",
        "- 条目数：%d（跳过 %d）" % (index["doc_count"], index["skipped"]),
        "- 已登记项目：%s" % (", ".join(projects.keys()) or "（无）"),
        "",
        "### 按分类 knowledge_class",
        "",
    ]
    for k, n in sorted(by_class.items(), key=lambda x: (-x[1], x[0])):
        lines.append("- **%s**（%s）：%d" % (CLASS_LABEL.get(k, k), k, n))
    lines += ["", "### 按分级 knowledge_scope（头）", ""]
    for k, n in sorted(by_scope_head.items(), key=lambda x: (-x[1], x[0])):
        lines.append("- **%s**（%s）：%d" % (SCOPE_LABEL.get(k, k), k, n))
    lines += ["", "## 条目清单", "",
              "| stain | class | scope | skill | title |",
              "|-------|-------|-------|-------|-------|"]
    for i in live:
        st = i.get("stain") or {}
        lines.append(
            "| `%s`/`%s` | %s | `%s` | `%s` | %s |"
            % (
                st.get("color", ""),
                st.get("scope_color", ""),
                i.get("knowledge_class_label") or i.get("knowledge_class"),
                i.get("knowledge_scope"),
                i.get("skill_id") or "",
                (i.get("title") or "")[:48].replace("|", "/"),
            )
        )
    mp = root / INDEX_MD_REL
    mp.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 染色报告（按色桶）
    stain_lines = [
        "# 知识标签染色报告",
        "",
        "updated_at: `%s`" % index["updated_at"],
        "",
        "染色约定：frontmatter `knowledge_class` / `knowledge_scope` + tags 追加 "
        "`class:*` / `scope:*`；颜色仅报告用，不写进 MD。",
        "",
    ]
    buckets: dict[str, list] = {}
    for i in live:
        color = (i.get("stain") or {}).get("color") or "gray"
        buckets.setdefault(color, []).append(i)
    for color in ("red", "orange", "green", "blue", "gray", "purple", "teal", "gold"):
        group = buckets.get(color) or []
        if not group:
            continue
        stain_lines += ["## color=%s（%d）" % (color, len(group)), ""]
        for i in group:
            stain_lines.append(
                "- [%s] `%s` · `%s` · %s"
                % (
                    i.get("knowledge_class_label"),
                    i.get("knowledge_scope"),
                    i.get("skill_id") or "-",
                    (i.get("title") or "")[:60],
                )
            )
        stain_lines.append("")
    sp = root / STAIN_MD_REL
    sp.write_text("\n".join(stain_lines) + "\n", encoding="utf-8")

    return {
        "index_json": str(jp).replace("\\", "/"),
        "index_md": str(mp).replace("\\", "/"),
        "stain_md": str(sp).replace("\\", "/"),
        "by_class": dict(by_class),
        "by_scope_head": dict(by_scope_head),
        "doc_count": len(live),
    }


def apply_one(path: Path, item: dict, *, force: bool) -> str:
    if item.get("skip"):
        return "skip"
    text = path.read_text(encoding="utf-8")
    fm, _body, _raw = parse_frontmatter(path)
    if not force and fm.get("knowledge_class") and fm.get("knowledge_scope"):
        return "already"
    class_id = item["knowledge_class"]
    scope_id = item["knowledge_scope"]
    scope_head = scope_id.split(":", 1)[0]
    text = _upsert_fm(text, "knowledge_class", class_id)
    text = _upsert_fm(text, "knowledge_scope", scope_id)
    text = _upsert_fm(text, "knowledge_class_label", CLASS_LABEL.get(class_id, class_id))
    text = _upsert_fm(
        text, "knowledge_scope_label", SCOPE_LABEL.get(scope_head, scope_head)
    )
    text = _upsert_fm(text, "class_scope_stained_at", now_iso())
    # 不改 updated_at（元数据回填约定）
    new_tags = _stain_tags(fm.get("tags") or "[]", class_id, scope_head)
    text = _upsert_fm(text, "tags", new_tags, raw=True)
    path.write_text(text, encoding="utf-8")
    return "ok"


def cmd_dry_run(root: Path, repo_root: Path, draft_path: Path) -> int:
    projects = load_registered_projects(repo_root)
    items = collect(root, projects)
    draft = {
        "schema_version": 1,
        "generated_at": now_iso(),
        "registered_projects": projects,
        "note": "可改 knowledge_class / knowledge_scope 后再 --apply；空 skip 保留",
        "items": items,
    }
    draft_path.parent.mkdir(parents=True, exist_ok=True)
    draft_path.write_text(
        json.dumps(draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    summary = write_index(root, items, projects)
    out = {
        "ok": True,
        "mode": "dry-run",
        "draft": str(draft_path).replace("\\", "/"),
        "projects": list(projects.keys()),
        **summary,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_apply(root: Path, repo_root: Path, draft_path: Path, *, force: bool) -> int:
    if not draft_path.is_file():
        print(json.dumps({
            "ok": False,
            "error": "missing_draft",
            "hint": "先跑 --dry-run",
            "draft": str(draft_path),
        }, ensure_ascii=False))
        return 2
    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    items = draft.get("items") or []
    projects = draft.get("registered_projects") or load_registered_projects(repo_root)
    stats = Counter()
    details = []
    for it in items:
        if it.get("skip"):
            stats["skipped"] += 1
            continue
        p = Path(it["path"])
        if not p.is_file():
            # 兼容相对 vault 路径
            alt = root / Path(*Path(it["path"]).parts[-3:])
            p = alt if alt.is_file() else p
        if not p.is_file():
            stats["missing"] += 1
            details.append({"uuid": it.get("uuid"), "error": "missing", "path": it.get("path")})
            continue
        # 允许人工改草案中的 class/scope
        res = apply_one(p, it, force=force)
        stats[res] += 1
        details.append({"uuid": it.get("uuid"), "result": res,
                        "class": it.get("knowledge_class"),
                        "scope": it.get("knowledge_scope")})
    # 写回后按磁盘重扫刷新索引（以草案值为准已写入）
    fresh = collect(root, projects if isinstance(projects, dict) else {})
    summary = write_index(root, fresh, projects if isinstance(projects, dict) else {})
    out = {
        "ok": True,
        "mode": "apply",
        "stats": dict(stats),
        "details_sample": details[:20],
        "detail_count": len(details),
        **summary,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="存量知识分类/分级回填与染色索引")
    ap.add_argument("--vault", default="", help="Vault 根目录")
    ap.add_argument("--repo", default="", help="vault-base 仓根（读 teams/*/team.yml）")
    ap.add_argument("--dry-run", action="store_true", help="只生成草案与索引报告")
    ap.add_argument("--apply", action="store_true", help="按草案写回 frontmatter")
    ap.add_argument("--force", action="store_true", help="覆盖已有 knowledge_class/scope")
    args = ap.parse_args()

    root = vault_root(args.vault) if args.vault else vault_root()
    repo_root = Path(args.repo).expanduser().resolve() if args.repo else (
        Path(__file__).resolve().parents[1]
    )
    draft_path = root / DRAFT_REL

    if args.apply:
        return cmd_apply(root, repo_root, draft_path, force=args.force)
    # 默认 dry-run
    return cmd_dry_run(root, repo_root, draft_path)


if __name__ == "__main__":
    raise SystemExit(main())
