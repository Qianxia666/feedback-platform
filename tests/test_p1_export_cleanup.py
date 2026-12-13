"""P1-2 回归：数据库导出临时文件必须 with 管理，异常与响应关闭两条路径都清理。"""

import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import app as app_module
import models
from app import create_app

ADMIN_PASSWORD = "ExportCleanupPass!123"


class DatabaseExportCleanupTestCase(unittest.TestCase):
    def setUp(self):
        self.original_admin_password = os.environ.get("ADMIN_PASSWORD")
        os.environ["ADMIN_PASSWORD"] = ADMIN_PASSWORD
        self.temp_dir = tempfile.mkdtemp()
        models.db_dir = self.temp_dir
        models.DB_PATH = os.path.join(self.temp_dir, "feedback.db")
        self.app = create_app()
        self.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        self.client = self.app.test_client()
        self.created = []
        self._real_named_temporary_file = tempfile.NamedTemporaryFile

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        if self.original_admin_password is None:
            os.environ.pop("ADMIN_PASSWORD", None)
        else:
            os.environ["ADMIN_PASSWORD"] = self.original_admin_password

    def _tracking_named_temporary_file(self, *args, **kwargs):
        handle = self._real_named_temporary_file(*args, **kwargs)
        self.created.append(handle.name)
        return handle

    def _login_admin(self):
        response = self.client.post(
            "/login",
            data={
                "username": "admin",
                "password": ADMIN_PASSWORD,
            },
        )
        self.assertEqual(response.status_code, 302)

    def test_unexpected_error_does_not_leak_temp_file(self):
        """send_file 抛非 OSError 异常时，旧实现无 finally 兜底，会残留 /tmp 文件。"""
        self._login_admin()

        with (
            patch(
                "app.tempfile.NamedTemporaryFile",
                side_effect=self._tracking_named_temporary_file,
            ),
            patch.object(app_module, "send_file", side_effect=ValueError("boom")),
            self.assertRaises(ValueError),
        ):
            self.client.post("/admin/export-database")

        self.assertTrue(self.created, "导出流程未创建临时文件")
        for path in self.created:
            self.assertFalse(os.path.exists(path), f"异常路径残留临时文件: {path}")

    def test_temp_file_is_removed_after_response_closed(self):
        """正常路径：响应关闭后临时快照仍需删除。"""
        self._login_admin()

        with patch(
            "app.tempfile.NamedTemporaryFile",
            side_effect=self._tracking_named_temporary_file,
        ):
            response = self.client.post("/admin/export-database")
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.data.startswith(b"SQLite format 3"))
            self.assertEqual(len(self.created), 1)
            response.close()

        self.assertFalse(os.path.exists(self.created[0]), "响应关闭后仍残留临时文件")


if __name__ == "__main__":
    unittest.main()
