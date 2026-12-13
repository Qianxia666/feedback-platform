"""init_db() 里的 DDL 标识符白名单护栏。

SQLite 不能把表名/列名/索引名/触发器名当 `?` 参数绑定，这些名字只能直接拼进
DDL 语句。`models._checked_identifier()` 是唯一出口，本测试锁住它的行为，
并顺带确认 `init_db()` 在真实迁移路径上仍然工作（迁移表里的列真的建出来了）。
"""

import os
import shutil
import sqlite3
import tempfile
import unittest

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import models

ADMIN_PASSWORD = "AuditAdminPass!123"


class CheckedIdentifierTests(unittest.TestCase):
    def setUp(self):
        self.original_admin_password = os.environ.get("ADMIN_PASSWORD")
        os.environ["ADMIN_PASSWORD"] = ADMIN_PASSWORD
        self.original_db_dir = models.db_dir
        self.original_db_path = models.DB_PATH
        self.temp_dir = tempfile.mkdtemp()
        models.db_dir = self.temp_dir
        models.DB_PATH = os.path.join(self.temp_dir, "feedback.db")

    def tearDown(self):
        models.db_dir = self.original_db_dir
        models.DB_PATH = self.original_db_path
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        if self.original_admin_password is None:
            os.environ.pop("ADMIN_PASSWORD", None)
        else:
            os.environ["ADMIN_PASSWORD"] = self.original_admin_password

    def test_accepts_plain_identifiers(self):
        names = (
            "user",
            "activity_log",
            "idx_post_created_at",
            "trg_comment_insert_refs",
        )
        for name in names:
            with self.subTest(name=name):
                self.assertEqual(models._checked_identifier(name), name)

    def test_rejects_injection_shaped_names(self):
        payloads = (
            "user; DROP TABLE user",
            "user)",
            "user WHERE 1=1 --",
            "idx`x",
            '"user"',
            "user\n",
            " user",
            "",
            "user-1",
        )
        for payload in payloads:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                models._checked_identifier(payload)

    def test_rejects_non_strings(self):
        payloads = (None, 123, b"user", ["user"])
        for payload in payloads:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                models._checked_identifier(payload)

    def test_init_db_runs_migrations_through_guard(self):
        models.init_db()
        conn = sqlite3.connect(models.DB_PATH)
        try:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(post)")}
        finally:
            conn.close()
        # 迁移表里新增过的列，必须真的建出来了
        self.assertIn("is_pinned", columns)
        self.assertIn("is_approved", columns)


if __name__ == "__main__":
    unittest.main()
