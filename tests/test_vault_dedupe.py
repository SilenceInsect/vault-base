# -*- coding: utf-8 -*-
"""去重写入闸与归档动作的最小回归。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from vault_archive import archive_doc  # noqa: E402
from vault_dump import dump_md  # noqa: E402


class DedupeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "answers").mkdir()
        (self.root / "decisions").mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _dump(self, **kw):
        base = dict(
            skill_id="vault-base",
            doc_type="decision",
            author="tester",
            title="去重回归用的足够长标题语句",
            question="如何验证去重硬拦截？",
            answer=("答案必须足够长：去重应以 claim_key 与 content_hash 为锚，"
                    "撞车时拒写，正文相同时幂等返回，避免再次污染召回。"),
            basis="tests/test_vault_dedupe.py",
            source_ref="tests/test_vault_dedupe.py",
            claim_key="vault-base/dedupe-regression-anchor",
            strict=False,
            root=self.root,
        )
        base.update(kw)
        return dump_md(**base)

    def test_claim_key_collision_blocks_even_nonstrict(self):
        first = self._dump()
        self.assertTrue(first.get("ok") is not False)
        self.assertTrue(Path(first["path"]).exists())
        second = self._dump(title="另一标题但同一 claim_key 也应被拦住才对")
        self.assertEqual(second.get("error"), "dedupe_blocked")
        self.assertFalse(second.get("ok"))

    def test_content_hash_idempotent(self):
        first = self._dump(claim_key="vault-base/dedupe-hash-a")
        again = self._dump(claim_key="vault-base/dedupe-hash-b")  # 同正文不同 key
        self.assertTrue(again.get("deduped"))
        self.assertEqual(again.get("uuid"), first.get("uuid"))
        # 只应有一份文件
        files = list((self.root / "decisions").glob("*.md"))
        self.assertEqual(len(files), 1)

    def test_archive_merge(self):
        first = self._dump()
        path = Path(first["path"])
        ar = archive_doc(
            path, vault=self.root, reason="dedupe_merge",
            superseded_by="keep-uuid", merge_into_claim_key="vault-base/dedupe-regression-anchor",
        )
        self.assertTrue(ar["ok"])
        self.assertFalse(path.exists())
        dest = self.root / "_archive" / "decisions" / path.name
        self.assertTrue(dest.exists())
        text = dest.read_text(encoding="utf-8")
        self.assertIn('status: "superseded"', text)
        self.assertIn("superseded_by", text)


if __name__ == "__main__":
    unittest.main()
