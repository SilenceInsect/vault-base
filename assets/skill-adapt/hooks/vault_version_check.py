#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""版本差钩子：调用金库前检测 adapt_protocol 是否落后于强升级版本。

用法：
  python <vault-base>/assets/skill-adapt/hooks/vault_version_check.py \\
      [--skill-id <id>] [--print-notice]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description="金库版本差检测钩子")
    ap.add_argument("--vault-base", default="")
    ap.add_argument("--skill-id", default="")
    ap.add_argument("--print-notice", action="store_true", default=True)
    args = ap.parse_args()

    vb = Path(args.vault_base).expanduser() if args.vault_base else (
        Path.home() / "common-skills-repo" / "vault-base"
    )
    scripts = vb.resolve() / "scripts"
    sys.path.insert(0, str(scripts))
    from vault_version import check_version  # type: ignore

    report = check_version(vb.resolve(), skill_id=args.skill_id or "")
    if args.print_notice and report.get("chat_notice"):
        print(report["chat_notice"], flush=True)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
