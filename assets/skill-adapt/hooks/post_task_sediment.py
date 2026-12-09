#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""任务中/结案钩子：按分类沉淀结构化知识（本地 YAML + vault_dump + 可选入队）。

沉淀落点：vault 侧 `<vault-base>/<skill_id>/sediment/`（per-skill 单目录），
不写入业务 skill 目录——卸载适配只摘 SKILL.md 路由节，知识资产保留。

用法：
  python <vault-base>/assets/skill-adapt/hooks/post_task_sediment.py \\
    --skill-dir <dir> --skill-id <id> \\
    --kind reusable_decision --title "..." --question "..." --answer "..." \\
    [--scenario X] [--share-scope private|shared] [--confidence 0.8] \\
    [--min-chain "a>b"] [--full-chain "a>b>c"] [--tools "t1,t2"] \\
    [--html-path path] [--enqueue]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(TZ).replace(microsecond=0).isoformat()


def main() -> int:
    ap = argparse.ArgumentParser(description="过程/结案知识沉淀")
    ap.add_argument("--skill-dir", required=True)
    ap.add_argument("--skill-id", required=True)
    ap.add_argument("--vault-base", default="")
    ap.add_argument("--kind", required=True, help="见 knowledge-taxonomy.yml kinds.id")
    ap.add_argument("--title", required=True)
    ap.add_argument("--question", default="")
    ap.add_argument("--answer", required=True)
    ap.add_argument("--scenario", default="")
    ap.add_argument("--share-scope", choices=["private", "shared"], default="private")
    ap.add_argument(
        "--knowledge-class", default="",
        help="前置分类：local_sensitive|general|skill_usage_tip|biz_decision|biz_hard_case",
    )
    ap.add_argument(
        "--knowledge-scope", default="",
        help="分级范围：local|skill:<id>|project:<名>|biz:<类>|industry",
    )
    ap.add_argument("--confidence", type=float, default=0.0)
    ap.add_argument("--min-chain", default="")
    ap.add_argument("--full-chain", default="")
    ap.add_argument("--tools", default="", help="逗号分隔")
    ap.add_argument("--html-path", default="")
    ap.add_argument("--review-status", default="pending_human",
                    choices=["pending_human", "human_reviewed", "private_only"])
    ap.add_argument("--enqueue", action="store_true", help="shared 时 scan --enqueue")
    ap.add_argument("--author", default="")
    args = ap.parse_args()

    skill_dir = Path(args.skill_dir).expanduser().resolve()
    vault_base = Path(args.vault_base).expanduser() if args.vault_base else (
        Path.home() / "common-skills-repo" / "vault-base"
    )
    vault_base = vault_base.resolve()
    # 沉淀统一落 vault 侧 per-skill 单目录（<vault-base>/<skill_id>/sediment/）；
    # 业务 skill 目录零污染
    out_dir = vault_base / args.skill_id / "sediment"
    out_dir.mkdir(parents=True, exist_ok=True)

    doc_uuid = str(uuid.uuid4())
    tools = [t.strip() for t in (args.tools or "").split(",") if t.strip()]
    shared = args.share_scope == "shared"
    # 未显式传分级时：private→local；shared→skill:<当前技能>（可进共享且带技能标签）
    knowledge_scope = (args.knowledge_scope or "").strip() or (
        "local" if not shared else ("skill:%s" % args.skill_id)
    )
    # kind → 分类粗映射（可被 --knowledge-class 覆盖）
    _kind_class = {
        "reusable_decision": "biz_decision",
        "scenario_decision": "biz_decision",
        "business_flow": "biz_decision",
        "exec_logic": "skill_usage_tip",
        "search_index_strategy": "skill_usage_tip",
        "tool_call_logic": "skill_usage_tip",
        "goal_attainment": "general",
        "quality_uplift": "general",
        "result_html": "general",
    }
    knowledge_class = (args.knowledge_class or "").strip() or _kind_class.get(
        args.kind, "general"
    )
    payload = {
        "schema_version": 1,
        "uuid": doc_uuid,
        "skill_id": args.skill_id,
        "kind": args.kind,
        "knowledge_class": knowledge_class,
        "knowledge_scope": knowledge_scope,
        "doc_type": "decision" if "decision" in args.kind else "reference",
        "title": args.title,
        "scenario": args.scenario,
        "share_scope": args.share_scope,
        "is_candidate_shared": shared,
        "review_status": args.review_status,
        "confidence": args.confidence,
        "min_exec_chain": [x.strip() for x in args.min_chain.split(">") if x.strip()],
        "full_exec_chain": [x.strip() for x in args.full_chain.split(">") if x.strip()],
        "tools_used": tools,
        "html_report_path": args.html_path,
        "question": args.question,
        "answer": args.answer,
        "created_at": now_iso(),
    }
    yml = out_dir / ("%s.yml" % doc_uuid)
    # JSON 旁路 + 简 yml
    yml.with_suffix(".json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    yml.write_text(
        "\n".join([
            "schema_version: 1",
            'uuid: "%s"' % doc_uuid,
            'skill_id: "%s"' % args.skill_id,
            'kind: "%s"' % args.kind,
            'knowledge_class: "%s"' % knowledge_class,
            'knowledge_scope: "%s"' % knowledge_scope,
            'title: "%s"' % args.title.replace('"', "'"),
            'scenario: "%s"' % args.scenario,
            'share_scope: "%s"' % args.share_scope,
            "is_candidate_shared: %s" % ("true" if shared else "false"),
            'review_status: "%s"' % args.review_status,
            "confidence: %s" % args.confidence,
            "question: |",
            "  " + (args.question or "").replace("\n", "\n  "),
            "answer: |",
            "  " + (args.answer or "").replace("\n", "\n  "),
            'html_report_path: "%s"' % args.html_path,
            "created_at: \"%s\"" % payload["created_at"],
        ]) + "\n",
        encoding="utf-8",
    )

    dump_rc = None
    dump_out = ""
    scripts = vault_base / "scripts"
    dump_py = scripts / "vault_dump.py"
    if dump_py.is_file():
        author = args.author or "skill-hook"
        cmd = [
            sys.executable, str(dump_py),
            "--skill-id", args.skill_id,
            "--doc-type", "decision" if shared or "decision" in args.kind else "reference",
            "--author", author,
            "--title", args.title,
            "--question", args.question or args.title,
            "--answer", args.answer,
            "--vault", str(vault_base / "references" / "vault"),
        ]
        if shared:
            cmd.append("--candidate-shared")
        cp = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        dump_rc = cp.returncode
        dump_out = (cp.stdout or "") + (cp.stderr or "")

    enqueue_rc = None
    if args.enqueue and shared and (scripts / "vault_scan.py").is_file():
        cp2 = subprocess.run(
            [sys.executable, str(scripts / "vault_scan.py"),
             "--user", args.author or "web", "--skill-id", args.skill_id, "--enqueue"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            cwd=str(scripts),
        )
        enqueue_rc = cp2.returncode

    chat_notice = ""
    event_id = ""
    try:
        scripts_path = str(scripts)
        if scripts_path not in sys.path:
            sys.path.insert(0, scripts_path)
        from vault_event_log import log_trigger  # type: ignore
        from vault_paths import vault_root as _vr  # type: ignore
        ev = log_trigger(
            action="post_task_sediment",
            skill_id=args.skill_id,
            doc_uuid=doc_uuid,
            actor=args.author or "skill-hook",
            title=args.title,
            shared=shared,
            knowledge_class=knowledge_class,
            knowledge_scope=knowledge_scope,
            detail={
                "kind": args.kind,
                "knowledge_class": knowledge_class,
                "knowledge_scope": knowledge_scope,
                "yaml": str(yml),
                "vault_dump_rc": dump_rc,
                "enqueue_rc": enqueue_rc,
            },
            root=_vr(),
            print_notice=True,
        )
        chat_notice = ev.get("chat_notice") or ""
        event_id = ev.get("event_id") or ""
    except Exception as e:
        chat_notice = (
            "【金库提示】技能触发·过程沉淀 | skill=%s | "
            "class=%s | scope=%s | log_error=%s"
        ) % (args.skill_id, knowledge_class, knowledge_scope, type(e).__name__)
        print(chat_notice, flush=True)

    print(json.dumps({
        "ok": True,
        "uuid": doc_uuid,
        "yaml": str(yml),
        "json": str(yml.with_suffix(".json")),
        "vault_dump_rc": dump_rc,
        "enqueue_rc": enqueue_rc,
        "dump_log": dump_out[-1500:],
        "chat_notice": chat_notice,
        "event_id": event_id,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
