#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vault_backfill_claim_key.py — 为存量条目回填 claim_key。

claim_key 是去重锚点：同一判断的多种表述必须收敛到同一个 key。
没有它，重复条目会污染召回，并让 Laya 把「措辞」当成「判据」学进去
（训练集里同义重复 = 隐式过采样）。

流程（两步，中间留人工判定）：

    # 1) 生成草案：机械候选 + 垃圾/重复识别
    python scripts/vault_backfill_claim_key.py --dry-run

    # 2) 人工编辑 references/vault/_kb/claim_key_draft.json 的 claim_key 字段
    #    置空字符串 = 该条跳过；改成 merge:<key> = 并入另一条（不写自身 key）

    # 3) 应用（已存在的 claim_key 一律不覆盖）
    python scripts/vault_backfill_claim_key.py --apply

草案里 claim_key 是机械候选（skill + 标题归一化），**仅供对照**：
机械值区分不了「同义不同述」，真正的收敛必须在第 2 步人工判定。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vault_paths import vault_root                                          # noqa: E402
from vault_archive import archive_doc, iter_live_docs, parse_frontmatter    # noqa: E402

TZ = timezone(timedelta(hours=8))
DOC_DIRS = ("answers", "decisions")
DRAFT_REL = Path("_kb") / "claim_key_draft.json"
KEY_MAX = 64
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]*$")

# 垃圾特征：冒烟/演示/占位条目。这些不该拿到 claim_key —— 它们不是知识。
JUNK_TITLE = re.compile(
    r"(?i)(smoke|do[-_ ]?not[-_ ]?share|^from-ide|^ping$|^hello$|^test$|^tmp)"
)
JUNK_SKILL = re.compile(r"(?i)^zz-")
JUNK_ANSWER = re.compile(r"(?i)^(yes|no|ok|alive\?|a|b|test|smoke\W*)$")


def now_iso() -> str:
    return datetime.now(TZ).replace(microsecond=0).isoformat()


def parse_doc(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    fm: dict[str, str] = {}
    for line in parts[1].splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        fm[k.strip()] = v.strip().strip('"').strip("'")
    return fm, parts[2]


def section(body: str, name: str) -> str:
    m = re.search(r"^## %s\s*\n(.*?)(?=^## |\Z)" % re.escape(name), body, re.S | re.M)
    return " ".join(m.group(1).split()) if m else ""


def slugify(title: str, limit: int = 40) -> str:
    """机械归一化：只做可复现的字符处理，不做语义合并。"""
    s = title.lower()
    s = re.sub(r"[（）()【】\[\]「」《》〈〉:：;；,，.。!！?？\"'“”‘’、/\\|]", "-", s)
    s = re.sub(r"[\s_]+", "-", s)
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s[:limit].strip("-") or "untitled"


def mech_key(fm: dict) -> str:
    skill = (fm.get("skill_id") or "unknown").strip() or "unknown"
    return ("%s/%s" % (skill, slugify(fm.get("title") or "")))[:KEY_MAX]


def junk_reason(fm: dict, body: str) -> str:
    title = fm.get("title") or ""
    skill = fm.get("skill_id") or ""
    answer = section(body, "答案&决策")
    if JUNK_SKILL.search(skill):
        return "skill_id 为演示前缀(%s)" % skill
    if JUNK_TITLE.search(title):
        return "标题命中冒烟/演示特征: %s" % title
    if len(answer) <= 12 and JUNK_ANSWER.search(answer):
        return "答案无实质内容: %r" % answer[:24]
    return ""


def collect(root: Path) -> list[dict]:
    items: list[dict] = []
    for p in iter_live_docs(root, DOC_DIRS):
        fm, body = parse_doc(p)
        if not fm:
            items.append({"path": p.as_posix(), "uuid": "", "skip": "缺少 frontmatter"})
            continue
        ans = section(body, "答案&决策")
        skip = junk_reason(fm, body)
        items.append({
            "path": p.as_posix(),
            "uuid": fm.get("uuid", ""),
            "doc_type": fm.get("doc_type", ""),
            "skill_id": fm.get("skill_id", ""),
            "title": fm.get("title", ""),
            "created_at": fm.get("created_at", ""),
            "content_hash": fm.get("content_hash", ""),
            "is_candidate_shared": fm.get("is_candidate_shared", ""),
            "has_claim_key": bool(fm.get("claim_key")),
            "existing_claim_key": fm.get("claim_key", ""),
            "answer_chars": len(ans),
            "mech_key": "" if skip else (mech_key(fm) if fm else ""),
            # 垃圾条目不参与 key 回填：给它们 key 等于把噪声标成知识
            "claim_key": "" if skip else (fm.get("claim_key") or mech_key(fm)),
            "skip": skip,
        })
    return items


def _norm_title(title: str) -> str:
    return re.sub(r"\s+", "", (title or "").strip())


def _dup_record(group: list[dict], claim_key: str, kind: str) -> dict:
    keep = max(group, key=lambda x: (
        1 if x.get("has_claim_key") or x.get("existing_claim_key") else 0,
        x.get("answer_chars", 0),
        x.get("created_at") or "",
    ))
    return {
        "claim_key": claim_key,
        "kind": kind,
        "count": len(group),
        "keep": {"uuid": keep["uuid"], "path": keep["path"],
                 "answer_chars": keep["answer_chars"],
                 "claim_key": keep.get("existing_claim_key") or keep.get("claim_key") or ""},
        "others": [{"uuid": g["uuid"], "path": g["path"],
                    "answer_chars": g["answer_chars"],
                    "created_at": g["created_at"],
                    "claim_key": g.get("existing_claim_key") or g.get("claim_key") or ""}
                   for g in group if g is not keep],
        "advice": "保留正文最全且已有 claim_key 的一条；其余 --apply 时归档到 _archive（status=superseded）。",
    }


def find_duplicates(items: list[dict], keys: dict[str, str]) -> list[dict]:
    """多信号查重：同 claim_key / 同 skill+标题 / 同 content_hash / merge 目标。"""
    live = [i for i in items if not i.get("skip") and i.get("uuid")]
    out: list[dict] = []
    seen_pairs: set[tuple[str, ...]] = set()

    def add(group: list[dict], claim_key: str, kind: str) -> None:
        if len(group) < 2:
            return
        sig = tuple(sorted(g["uuid"] for g in group))
        if sig in seen_pairs:
            return
        seen_pairs.add(sig)
        out.append(_dup_record(group, claim_key, kind))

    # 1) 草案最终 key（不含 merge:）
    buckets: dict[str, list[dict]] = {}
    for it in live:
        k = keys.get(it["uuid"]) or it.get("existing_claim_key") or it.get("mech_key") or ""
        if not k or k.startswith("merge:"):
            continue
        buckets.setdefault(k, []).append(it)
    for k, group in buckets.items():
        add(group, k, "claim_key")

    # 2) 同 skill + 同标题（捕获「一条有 key、一条无 key」）
    by_title: dict[str, list[dict]] = {}
    for it in live:
        t = _norm_title(it.get("title") or "")
        sid = (it.get("skill_id") or "").strip()
        if not t or not sid:
            continue
        by_title.setdefault("%s||%s" % (sid, t), []).append(it)
    for sig, group in by_title.items():
        sid, _ = sig.split("||", 1)
        keep_key = ""
        for g in group:
            ck = g.get("existing_claim_key") or ""
            if ck and not ck.startswith("merge:"):
                keep_key = ck
                break
        if not keep_key:
            draft_ks = [keys.get(g["uuid"], "") for g in group]
            for dk in draft_ks:
                if dk.startswith("merge:"):
                    keep_key = dk[6:].strip()
                    break
            if not keep_key:
                keep_key = next((k for k in draft_ks if k and not k.startswith("merge:")), "")
        add(group, keep_key or ("%s/title-dup" % sid), "title")

    # 3) 同 content_hash
    by_hash: dict[str, list[dict]] = {}
    for it in live:
        h = (it.get("content_hash") or "").strip()
        if h:
            by_hash.setdefault(h, []).append(it)
    for h, group in by_hash.items():
        add(group, h, "content_hash")

    return out


def resolve_claim_key_owner(root: Path, claim_key: str) -> dict | None:
    """在 live 条目中找 claim_key 的属主。"""
    key = (claim_key or "").strip()
    if not key:
        return None
    for p in iter_live_docs(root, DOC_DIRS):
        fm, _body, _raw = parse_frontmatter(p)
        if (fm.get("claim_key") or "").strip() == key:
            return {"uuid": fm.get("uuid") or p.stem, "path": p.as_posix(),
                    "title": fm.get("title") or "", "claim_key": key}
    return None


def inject_claim_key(path: Path, key: str) -> str:
    text = path.read_text(encoding="utf-8")
    if re.search(r"^claim_key:", text, re.M):
        return "already"
    line = 'claim_key: "%s"\n' % key
    m = re.search(r"^source_ref:.*\n", text, re.M)
    if m:
        text = text[:m.end()] + line + text[m.end():]
    else:
        m2 = re.search(r"^content_hash:.*\n", text, re.M)
        if not m2:
            return "no-anchor"
        text = text[:m2.start()] + line + text[m2.start():]
    path.write_text(text, encoding="utf-8")
    return "ok"


def load_prev_judgement(draft_path: Path) -> dict[str, str]:
    """沿用上一版草案里的人工判定。

    draft 一旦被人编辑过，它就是**人工产物**而不是生成物：
    重跑 dry-run 若直接覆盖，merge 标记和英文 key 会全部丢失，
    下一轮 apply 就会给重复条目补上机械 key —— 把缺陷固化。
    """
    if not draft_path.exists():
        return {}
    try:
        old = json.loads(draft_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    keep: dict[str, str] = {}
    for it in old.get("items", []):
        if it.get("uuid") and (it.get("claim_key") or "").strip():
            keep[it["uuid"]] = it["claim_key"]
    return keep


def cmd_dry_run(root: Path, out: Path, force_regen: bool = False) -> int:
    items = collect(root)
    carried = 0
    if not force_regen:
        prev = load_prev_judgement(out)
        for it in items:
            if (it.get("uuid") in prev and not it.get("skip")
                    and not it.get("has_claim_key")):
                it["claim_key"] = prev[it["uuid"]]
                it["carried_over"] = True
                carried += 1
    keys = {it["uuid"]: it["claim_key"] for it in items if it.get("uuid")}
    dups = find_duplicates(items, keys)
    live = [i for i in items if not i.get("skip")]
    junk = [i for i in items if i.get("skip")]
    had = [i for i in live if i.get("has_claim_key")]
    draft = {
        "generated_at": now_iso(),
        "vault_root": root.as_posix(),
        "policy": {
            "key_format": "{skill_id}/{kebab-slug}，≤%d 字符，小写，仅 [a-z0-9._/-]" % KEY_MAX,
            "editing": "改 claim_key 字段；置空=跳过；改成 merge:<other-key>=并入他条不写自身",
            "caution": "机械候选区分不了同义不同述，收敛判定须人工完成",
        },
        "stats": {
            "total": len(items),
            "live": len(live),
            "junk": len(junk),
            "already_have_key": len(had),
            "to_fill": len([i for i in live if not i.get("has_claim_key")
                            and not (i.get("claim_key") or "")
                            and not (i.get("claim_key") or "").startswith("merge:")]),
            "carried_over": carried,
            "duplicate_groups": len(dups),
        },
        "items": items,
        "duplicates": dups,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"draft": out.as_posix(), **draft["stats"]},
                     ensure_ascii=False, indent=2))
    if dups:
        print("\n重复组：")
        for d in dups:
            print("  [%s] %-48s x%d  保留 %s" % (
                d.get("kind", "?"), d["claim_key"][:48], d["count"],
                d["keep"]["uuid"][:8]))
            for o in d["others"]:
                print("      %s 并入（%d 字）" % (o["uuid"][:8], o["answer_chars"]))
    if junk:
        print("\n疑似垃圾（不写 key，建议归档或删除）：")
        for j in junk:
            print("  %s  %s" % (j["path"].split("/vault/")[-1], j["skip"]))
    return 0


def cmd_apply(root: Path, draft_path: Path, force: bool,
              archive_junk: bool = False) -> int:
    if not draft_path.exists():
        print(json.dumps({"error": "draft 不存在，先跑 --dry-run",
                          "draft": draft_path.as_posix()}, ensure_ascii=False))
        return 1
    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    applied, skipped, invalid, merged, archived_junk = [], [], [], [], []
    for it in draft.get("items", []):
        if it.get("skip"):
            if archive_junk:
                p = Path(it["path"])
                if p.exists():
                    ar = archive_doc(
                        p, vault=root, reason="junk:" + str(it.get("skip") or "junk"),
                    )
                    if ar.get("ok"):
                        archived_junk.append(ar)
                    else:
                        invalid.append({"uuid": it.get("uuid"), "reason": ar})
                else:
                    skipped.append({"uuid": it.get("uuid"), "reason": it["skip"]})
            else:
                skipped.append({"uuid": it.get("uuid"), "reason": it["skip"]})
            continue
        key = (it.get("claim_key") or "").strip()
        if not key:
            skipped.append({"uuid": it.get("uuid"), "reason": "claim_key 置空"})
            continue
        if key.startswith("merge:"):
            into = key[6:].strip()
            owner = resolve_claim_key_owner(root, into)
            if not owner:
                invalid.append({"uuid": it.get("uuid"), "key": key,
                                "reason": "merge 目标 claim_key 不存在: %s" % into})
                continue
            p = Path(it["path"])
            if not p.exists():
                # 可能已被归档
                skipped.append({"uuid": it.get("uuid"),
                                "reason": "merge 源文件不存在（可能已归档）"})
                continue
            if (it.get("uuid") or "") == owner["uuid"]:
                invalid.append({"uuid": it.get("uuid"), "key": key,
                                "reason": "不能 merge 到自身"})
                continue
            ar = archive_doc(
                p, vault=root,
                reason="dedupe_merge",
                superseded_by=owner["uuid"],
                merge_into_claim_key=into,
            )
            if ar.get("ok"):
                merged.append({
                    "uuid": it.get("uuid"),
                    "into": into,
                    "keep_uuid": owner["uuid"],
                    "archive": ar,
                })
            else:
                invalid.append({"uuid": it.get("uuid"), "key": key, "reason": ar})
            continue
        if len(key) > KEY_MAX:
            invalid.append({"uuid": it.get("uuid"), "key": key,
                            "reason": "超过 %d 字符" % KEY_MAX})
            continue
        if not KEY_RE.match(key):
            invalid.append({"uuid": it.get("uuid"), "key": key,
                            "reason": "字符集不合法（需小写 a-z0-9 . _ / -）"})
            continue
        p = Path(it["path"])
        if not p.exists():
            invalid.append({"uuid": it.get("uuid"), "key": key, "reason": "文件不存在"})
            continue
        if not force:
            cur, _ = parse_doc(p)
            if cur.get("claim_key"):
                skipped.append({"uuid": it.get("uuid"),
                                "reason": "已有 claim_key=%s（--force 覆盖）"
                                          % cur["claim_key"]})
                continue
        # 防止给第二条重复条补上同 key（应走 merge:）
        owner = resolve_claim_key_owner(root, key)
        if owner and owner["uuid"] != (it.get("uuid") or ""):
            invalid.append({
                "uuid": it.get("uuid"), "key": key,
                "reason": "claim_key 已被 %s 占用；请改成 merge:%s 后重跑 --apply"
                          % (owner["uuid"][:8], key),
            })
            continue
        res = inject_claim_key(p, key)
        if res == "ok":
            applied.append({"uuid": it.get("uuid"), "claim_key": key})
        else:
            invalid.append({"uuid": it.get("uuid"), "key": key, "reason": res})
    out = {
        "applied": len(applied),
        "skipped": len(skipped),
        "invalid": len(invalid),
        "merged": len(merged),
        "archived_junk": len(archived_junk),
        "details": {"applied": applied, "skipped": skipped,
                    "invalid": invalid, "merged": merged,
                    "archived_junk": archived_junk},
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if not invalid else 2


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="回填 claim_key（去重锚点）")
    ap.add_argument("--vault", help="Vault 根目录")
    ap.add_argument("--draft", default="", help="草案路径（默认 _kb/claim_key_draft.json）")
    ap.add_argument("--dry-run", action="store_true", help="只生成草案，不写条目")
    ap.add_argument("--apply", action="store_true", help="按草案写回 frontmatter")
    ap.add_argument("--force", action="store_true", help="覆盖已有 claim_key")
    ap.add_argument("--force-regen", action="store_true",
                    help="丢弃上一版草案的人工判定，重新机械生成（慎用）")
    ap.add_argument("--archive-junk", action="store_true",
                    help="--apply 时把草案里 skip=垃圾 的条目移入 _archive")
    args = ap.parse_args()

    root = vault_root(args.vault)
    if not root.exists():
        print(json.dumps({"error": "vault 不存在", "root": root.as_posix()},
                         ensure_ascii=False))
        return 1
    draft_path = Path(args.draft) if args.draft else (root / DRAFT_REL)

    if args.apply:
        return cmd_apply(root, draft_path, args.force,
                         archive_junk=args.archive_junk)
    return cmd_dry_run(root, draft_path, args.force_regen)


if __name__ == "__main__":
    sys.exit(main())
