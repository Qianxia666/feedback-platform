"""第八轮审计回归用例。

覆盖：
* 管理台用户列表没有复刻后端守卫：管理员能看到对 tourist 的「设为子管理员」，
  子管理员能看到对 tourist 的「封禁/解除封禁」，点击必然失败；
* 设置页「导出数据库」按钮嵌在设置表单内，会把未保存的改动一起 POST 给导出路由；
* 登录页/设置页文案承诺了实现里不存在的通知与匿名浏览能力。
"""

import os
import shutil
import tempfile
import unittest

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import models
from app import create_app
from models import User

ADMIN_PASSWORD = "Round8AdminPass!123"


class Round8Base(unittest.TestCase):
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
        user = User(username=username, email=f"{username}@example.com", **flags)
        user.set_password(password)
        user.save()
        return user

    def login(self, username, password="secretpass123"):
        return self.client.post(
            "/login", data={"username": username, "password": password}
        )


class AdminUserListActionsTestCase(Round8Base):
    def test_admin_list_hides_promote_for_shared_tourist_account(self):
        self.login("admin", ADMIN_PASSWORD)
        tourist = User.get_by_username("tourist")
        self.assertIsNotNone(tourist)
        body = self.client.get("/admin/users").get_data(as_text=True)

        self.assertNotIn(f"/admin/user/{tourist.id}/promote", body)

    def test_sub_admin_list_hides_ban_actions_for_shared_tourist_account(self):
        self.make_user("helper", is_sub_admin=True)
        normal = self.make_user("normaluser")
        self.login("helper")
        tourist = User.get_by_username("tourist")
        self.assertIsNotNone(tourist)
        body = self.client.get("/admin/users").get_data(as_text=True)

        self.assertNotIn(f"/admin/user/{tourist.id}/ban", body)
        self.assertNotIn(f"/admin/user/{tourist.id}/unban", body)
        # 普通用户的管理入口不受影响。
        self.assertIn(f"/admin/user/{normal.id}/ban", body)


class SettingsExportFormTestCase(Round8Base):
    def test_export_button_posts_its_own_form(self):
        self.login("admin", ADMIN_PASSWORD)
        body = self.client.get("/admin/settings").get_data(as_text=True)

        self.assertIn('id="export-db-form"', body)
        # 用 form 属性关联独立表单，不能再把设置字段一起 post 给导出路由。
        self.assertNotIn("formaction=", body)


class CopyMatchesBehaviourTestCase(Round8Base):
    def test_login_page_does_not_promise_notifications(self):
        body = self.client.get("/login").get_data(as_text=True)

        self.assertNotIn("收到通知", body)

    def test_settings_page_does_not_promise_anonymous_browsing(self):
        self.login("admin", ADMIN_PASSWORD)
        body = self.client.get("/admin/settings").get_data(as_text=True)

        self.assertNotIn("只能浏览", body)


if __name__ == "__main__":
    unittest.main()
