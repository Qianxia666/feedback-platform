"""第十轮审计回归用例。

覆盖：
* 评论区 Ctrl/⌘+Enter 必须走 requestSubmit()，否则绕过 paper.js 的防重复提交锁；
* 设置页要回显下拉框之外的合法时区，避免保存其它设置时被静默重置；
* 「封禁原因」在编辑用户页应渲染成多行文本域；
* 导出快照落在数据目录，*.db 必须被忽略，避免整库被误提交。
"""

import os
import shutil
import tempfile
import unittest

from wtforms.widgets import TextArea

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import models
from app import create_app
from forms import AdminEditProfileForm

ADMIN_PASSWORD = "Round10AdminPass!123"
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Round10Base(unittest.TestCase):
    def setUp(self):
        self.original_admin_password = os.environ.get("ADMIN_PASSWORD")
        os.environ["ADMIN_PASSWORD"] = ADMIN_PASSWORD
        self.temp_dir = tempfile.mkdtemp()
        models.db_dir = self.temp_dir
        models.DB_PATH = os.path.join(self.temp_dir, "feedback.db")
        self.app = create_app()
        self.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        if self.original_admin_password is None:
            os.environ.pop("ADMIN_PASSWORD", None)
        else:
            os.environ["ADMIN_PASSWORD"] = self.original_admin_password

    def make_user(self, username, password="secretpass123", **flags):
        user = models.User(username=username, email=f"{username}@example.com", **flags)
        user.set_password(password)
        user.save()
        return user

    def login(self, username, password="secretpass123"):
        return self.client.post(
            "/login", data={"username": username, "password": password}
        )


class CommentSubmitGuardTestCase(unittest.TestCase):
    def test_ctrl_enter_uses_request_submit(self):
        with open(
            os.path.join(BASE_DIR, "templates", "post.html"), encoding="utf-8"
        ) as handle:
            html = handle.read()
        self.assertIn("commentForm.requestSubmit()", html)
        self.assertNotIn(
            "commentForm.submit()", html, "原生 submit() 不会触发防重复提交锁"
        )


class SettingsTimezoneTestCase(Round10Base):
    def test_custom_timezone_is_echoed_in_select(self):
        self.make_user("tzadmin", is_admin=True)
        models.Settings.set("timezone", "Europe/Paris")

        self.login("tzadmin")
        response = self.client.get("/admin/settings")

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('value="Europe/Paris" selected', html)

    def test_known_timezone_has_single_selected_option(self):
        self.make_user("tzadmin2", is_admin=True)
        models.Settings.set("timezone", "Asia/Tokyo")

        self.login("tzadmin2")
        html = self.client.get("/admin/settings").get_data(as_text=True)

        self.assertIn('value="Asia/Tokyo" selected', html)
        self.assertNotIn("当前设置", html)


class BannedReasonWidgetTestCase(Round10Base):
    def test_banned_reason_renders_textarea(self):
        with self.app.app_context():
            form = AdminEditProfileForm(
                original_username="bob", original_email="bob@example.com"
            )
            self.assertIsInstance(form.banned_reason.widget, TextArea)


class IgnoreRulesTestCase(unittest.TestCase):
    def test_db_snapshots_are_ignored(self):
        with open(os.path.join(BASE_DIR, ".gitignore"), encoding="utf-8") as handle:
            rules = {line.strip() for line in handle}
        self.assertIn("*.db", rules)


if __name__ == "__main__":
    unittest.main()
