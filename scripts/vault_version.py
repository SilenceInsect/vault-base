#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vault_version.py — 金库版本 / 适配协议版本管理与差异检测。

真相源：``assets/vault_version.yml``
各 skill 适配账本：``<skill_id>/adapted.json``（infra: ``_infra/vault-base/``）
写入字段：``adapt_protocol_version`` / ``vault_version``

用法：
  python scripts/vault_version.py show
  python scripts/vault_version.py check [--json] [--print-notice]
  python scripts/vault_version.py check --skill-id req-code-consistency
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vault_paths import skill_root  # noqa: E402

TZ = timezone(timedelta(hours=8))
VERSION_REL = Path("assets") / "vault_version.yml"
INFRA_SKILL_IDS = frozenset({"vault-base"})


def now_iso() -> str:
    return datetime.now(TZ).replace(microsecond=0).isoformat()


def vb_root() -> Path:
    return skill_root()


def version_file(root: Path | None = None) -> Path:
    return (root or vb_root()) / VERSION_REL


def skill_data_dir(skill_id: str, root: Path | None = None) -> Path:
    root = root or vb_root()
    if skill_id in INFRA_SKILL_IDS:
        return root / "_infra" / skill_id
    return root / skill_id


def load_version(root: Path | None = None) -> dict[str, Any]:
    p = version_file(root)
    if not p.is_file():
        return {
            "schema_version": 1,
            "vault_version": "0.0.0",
            "adapt_protocol_version": 0,
            "min_adapt_protocol_version": 0,
            "strong_upgrade": False,
            "strong_upgrade_reason": "",
            "required_actions": [],
            "missing_file": True,
            "path": str(p),
        }
    raw = p.read_text(encoding="utf-8")
    data: dict[str, Any] = {"path": str(p).replace("\\", "/")}
    # 轻量 YAML（无强制依赖 pyyaml）：只解析顶层标量与 required_actions 列表
    in_actions = False
    for line in raw.splitlines():
        if line.strip().startswith("#") or not line.strip():
            continue
        if line.startswith("required_actions:"):
            in_actions = True
            data["required_actions"] = []
            continue
        if in_actions:
            if line.startswith("  - "):
                data.setdefault("required_actions", []).append(
                    line[4:].strip().strip('"').strip("'")
                )
                continue
            if line and not line.startswith(" "):
                in_actions = False
            else:
                continue
        if ":" not in line or line.startswith(" "):
            continue
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        if v in (">", "|", ">|", "|-"):
            continue
        if v.startswith('"') or v.startswith("'"):
            v = v.strip('"').strip("'")
        if k in ("adapt_protocol_version", "min_adapt_protocol_version", "schema_version"):
            try:
                data[k] = int(v)
            except ValueError:
                data[k] = 0
        elif k == "strong_upgrade":
            data[k] = v.lower() in ("true", "yes", "1")
        elif k in ("vault_version", "strong_upgrade_reason", "released_at"):
            # folded reason 可能跨行；简单场景取首行非空
            if v:
                data[k] = v
    # 续行拼 strong_upgrade_reason
    if "strong_upgrade_reason" not in data or data.get("strong_upgrade_reason") in (">-", ">"):
        parts = []
        grab = False
        for line in raw.splitlines():
            if line.startswith("strong_upgrade_reason:"):
                grab = True
                rest = line.split(":", 1)[1].strip()
                if rest and rest not in (">-", ">", "|", "|-"):
                    parts.append(rest.strip('"').strip("'"))
                continue
            if grab:
                if line.startswith("  ") and not line.strip().startswith("#"):
                    parts.append(line.strip())
                elif line.strip() and not line.startswith(" "):
                    break
        data["strong_upgrade_reason"] = " ".join(parts).strip()
    data.setdefault("vault_version", "0.0.0")
    data.setdefault("adapt_protocol_version", 0)
    data.setdefault("min_adapt_protocol_version", data["adapt_protocol_version"])
    data.setdefault("strong_upgrade", False)
    data.setdefault("required_actions", [])
    return data


def iter_adapted_records(root: Path | None = None) -> list[dict[str, Any]]:
    root = root or vb_root()
    out: list[dict[str, Any]] = []
    # 业务：顶层 */adapted.json（排除包目录）
    skip_top = {
        "scripts", "assets", "references", "teams", "docs", "knowledge",
        "briefs", "hooks", "tests", "mcp", "_infra", "_backup", "_migrate_bak",
        "_publish", ".git", ".pytest_cache",
    }
    for p in sorted(root.glob("*/adapted.json")):
        if p.parent.name in skip_top:
            continue
        out.append(_read_record(p))
    infra = root / "_infra"
    if infra.is_dir():
        for p in sorted(infra.glob("*/adapted.json")):
            out.append(_read_record(p))
    return [r for r in out if r]


def _read_record(p: Path) -> dict[str, Any]:
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(rec, dict):
        return {}
    rec["_record_path"] = str(p).replace("\\", "/")
    rec.setdefault("skill_id", p.parent.name)
    return rec


def check_version(
    root: Path | None = None,
    *,
    skill_id: str = "",
) -> dict[str, Any]:
    root = root or vb_root()
    ver = load_version(root)
    min_p = int(ver.get("min_adapt_protocol_version") or 0)
    cur_p = int(ver.get("adapt_protocol_version") or 0)
    strong = bool(ver.get("strong_upgrade"))
    records = iter_adapted_records(root)
    if skill_id:
        records = [r for r in records if r.get("skill_id") == skill_id]

    stale: list[dict] = []
    ok_list: list[dict] = []
    missing_protocol: list[dict] = []
    for r in records:
        sid = r.get("skill_id") or ""
        got = r.get("adapt_protocol_version")
        entry = {
            "skill_id": sid,
            "adapt_protocol_version": got,
            "vault_version": r.get("vault_version") or "",
            "adapted_at": r.get("adapted_at") or "",
            "record_path": r.get("_record_path") or "",
        }
        if got is None:
            missing_protocol.append(entry)
            stale.append({**entry, "reason": "missing_adapt_protocol_version"})
        elif int(got) < min_p:
            stale.append({**entry, "reason": "protocol_below_min",
                          "min": min_p})
        else:
            ok_list.append(entry)

    # vault-base 自身：强升级时若无 _infra/vault-base/adapted.json 也算 stale
    if not skill_id or skill_id == "vault-base":
        infra_rec = skill_data_dir("vault-base", root) / "adapted.json"
        if not infra_rec.is_file():
            stale.append({
                "skill_id": "vault-base",
                "adapt_protocol_version": None,
                "reason": "infra_not_adapted",
                "record_path": str(infra_rec).replace("\\", "/"),
            })

    needs = bool(stale)
    level = "OK"
    if needs and strong:
        level = "STRONG"
    elif needs:
        level = "WARN"

    actions = list(ver.get("required_actions") or [])
    if needs and not actions:
        actions = [
            'python "%s/scripts/skill_vault_adapt.py" adapt --all --force --include-infra'
            % str(root).replace("\\", "/")
        ]

    notice = ""
    if needs:
        n = len(stale)
        ids = ",".join((s.get("skill_id") or "?") for s in stale[:8])
        if n > 8:
            ids += ",…"
        notice = (
            "【金库提示】版本差异·需重新适配 | vault=%s | protocol=%s | min=%s | "
            "level=%s | stale=%d | skills=%s | fix=adapt --all --force --include-infra"
            % (
                ver.get("vault_version"),
                cur_p,
                min_p,
                level,
                n,
                ids,
            )
        )
    else:
        notice = (
            "【金库提示】版本一致 | vault=%s | protocol=%s | adapted=%d"
            % (ver.get("vault_version"), cur_p, len(ok_list))
        )

    return {
        "ok": not needs,
        "level": level,
        "needs_readapt": needs,
        "strong_upgrade": strong,
        "vault_version": ver.get("vault_version"),
        "adapt_protocol_version": cur_p,
        "min_adapt_protocol_version": min_p,
        "strong_upgrade_reason": ver.get("strong_upgrade_reason") or "",
        "stale": stale,
        "ok_skills": ok_list,
        "missing_protocol_count": len(missing_protocol),
        "required_actions": actions,
        "chat_notice": notice,
        "checked_at": now_iso(),
        "version_file": ver.get("path"),
    }


def stamp_for_adapt(root: Path | None = None) -> dict[str, Any]:
    """返回应写入 adapted.json 的版本戳。"""
    ver = load_version(root)
    return {
        "adapt_protocol_version": int(ver.get("adapt_protocol_version") or 0),
        "vault_version": ver.get("vault_version") or "",
        "version_stamped_at": now_iso(),
    }


def format_chat_notice_from_check(report: dict | None = None, **kw) -> str:
    report = report or check_version(**kw)
    return report.get("chat_notice") or ""


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="金库版本 / 适配协议检测")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("show", help="显示 assets/vault_version.yml")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("check", help="比对已适配 skill 协议版本")
    p.add_argument("--skill-id", default="")
    p.add_argument("--json", action="store_true")
    p.add_argument("--print-notice", action="store_true",
                   help="向 stdout 打印【金库提示】行")

    args = ap.parse_args()
    root = vb_root()
    if args.cmd == "show":
        ver = load_version(root)
        print(json.dumps(ver, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "check":
        report = check_version(root, skill_id=args.skill_id or "")
        if args.print_notice:
            print(report.get("chat_notice") or "", flush=True)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report.get("ok") else 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
