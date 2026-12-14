"""第七轮审计回归用例。

覆盖：
* 个人主页的管理按钮没有复刻后端横向权限与系统账号规则，子管理员能看到
  必然失败的「编辑用户 / 封禁」入口，管理员能看到对游客的「设为子管理员」；
* 发帖页固定文案「提交后会立即出现在台账里」与游客帖先审核后展示的状态机矛盾。
"""

import os
import shutil
import tempfile
import unittest

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import models
from app import create_app
from models import User

ADMIN_PASSWORD = "Round7AdminPass!123"


class Round7Base(unittest.TestCase):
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


class UserProfileActionVisibilityTestCase(Round7Base):
    def setUp(self):
        super().setUp()
        self.helper = self.make_user("helper", is_sub_admin=True)
        self.other_helper = self.make_user("otherhelper", is_sub_admin=True)
        self.normal = self.make_user("normaluser")

    def test_sub_admin_sees_no_actions_on_another_staff_account(self):
        self.login("helper")
        body = self.client.get(f"/user/{self.other_helper.username}").get_data(
            as_text=True
        )

        self.assertNotIn("编辑用户", body)
        self.assertNotIn(f"/admin/user/{self.other_helper.id}/ban", body)
        self.assertNotIn(f"/admin/user/{self.other_helper.id}/unban", body)

    def test_sub_admin_still_manages_regular_users(self):
        self.login("helper")
        body = self.client.get(f"/user/{self.normal.username}").get_data(as_text=True)

        self.assertIn("编辑用户", body)
        self.assertIn(f"/admin/user/{self.normal.id}/ban", body)

    def test_admin_cannot_promote_the_shared_tourist_account(self):
        self.login("admin", ADMIN_PASSWORD)
        tourist = User.get_by_username("tourist")
        self.assertIsNotNone(tourist)
        body = self.client.get(f"/user/{tourist.username}").get_data(as_text=True)

        self.assertNotIn(f"/admin/user/{tourist.id}/promote", body)

    def test_admin_sees_no_actions_on_the_admin_account(self):
        self.login("admin", ADMIN_PASSWORD)
        admin = User.get_by_username("admin")
        body = self.client.get(f"/user/{admin.username}").get_data(as_text=True)

        # 自己的主页不渲染管理按钮（不能封禁/编辑自己）。
        self.assertNotIn(f"/admin/user/{admin.id}/ban", body)
        self.assertNotIn(f"/admin/user/{admin.id}/edit", body)


class CreatePostNoteTestCase(Round7Base):
    def test_tourist_is_told_the_post_needs_review(self):
        self.client.post("/tourist-login")
        body = self.client.get("/create").get_data(as_text=True)

        self.assertIn("需管理员审核", body)
        self.assertNotIn("提交后会立即出现在台账里", body)

    def test_registered_user_is_told_the_post_appears_immediately(self):
        self.make_user("writer")
        self.login("writer")
        body = self.client.get("/create").get_data(as_text=True)

        self.assertIn("提交后会立即出现在台账里", body)
