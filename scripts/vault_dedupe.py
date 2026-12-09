# -*- coding: utf-8 -*-
"""vault_dedupe.py — 去重策略入口（报告 + 委托 backfill 执行）。

策略（与 quality-gate.md 一致）：
1. 预防：vault_dump 对 claim_key 撞车硬拦；content_hash 相同幂等返回
2. 发现：同 claim_key / 同 skill+标题 / 同 content_hash / merge: 待办
3. 收敛：重复条归档到 _archive（status=superseded），不物理删除
4. 召回：跳过 _archive 与 status=superseded

用法：
    python scripts/vault_dedupe.py --report
    python scripts/vault_dedupe.py --apply          # 执行草案 merge: + 回填 key
    python scripts/vault_dedupe.py --apply --archive-junk
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vault_paths import vault_root                                      # noqa: E402
import vault_backfill_claim_key as backfill                             # noqa: E402


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Vault 去重：报告 / 执行 merge 归档")
    ap.add_argument("--vault")
    ap.add_argument("--draft", default="")
    ap.add_argument("--report", action="store_true", help="生成草案并打印重复组")
    ap.add_argument("--apply", action="store_true", help="按草案回填 key + 执行 merge 归档")
    ap.add_argument("--archive-junk", action="store_true",
                    help="同时归档冒烟/演示垃圾条目")
    ap.add_argument("--force-regen", action="store_true")
    args = ap.parse_args()

    root = vault_root(args.vault)
    if not root.exists():
        print(json.dumps({"error": "vault 不存在", "root": root.as_posix()},
                         ensure_ascii=False))
        return 1
    draft_path = Path(args.draft) if args.draft else (root / backfill.DRAFT_REL)

    if args.apply:
        # 先刷新报告，保留人工 merge: 判定
        backfill.cmd_dry_run(root, draft_path, force_regen=args.force_regen)
        return backfill.cmd_apply(root, draft_path, force=False,
                                  archive_junk=args.archive_junk)

    # 默认 --report
    rc = backfill.cmd_dry_run(root, draft_path, force_regen=args.force_regen)
    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    merges = [i for i in draft.get("items", [])
              if str(i.get("claim_key") or "").startswith("merge:")]
    print(json.dumps({
        "strategy": [
            "claim_key = 语义去重锚点；无 key 无法收敛同义表述",
            "vault_dump: claim_key 撞车硬拦；content_hash 相同幂等返回",
            "存量：标题/hash/key 多信号发现；merge:<key> → _archive supersede",
            "垃圾：smoke/demo 不写 key，--archive-junk 移入 _archive",
        ],
        "pending_merge": [
            {"uuid": m.get("uuid"), "into": str(m.get("claim_key"))[6:],
             "title": m.get("title")}
            for m in merges
        ],
        "duplicate_groups": draft.get("duplicates") or [],
    }, ensure_ascii=False, indent=2))
    return rc


if __name__ == "__main__":
    sys.exit(main())
