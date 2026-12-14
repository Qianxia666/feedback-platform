"""二轮审计回归：子管理员越权与自助改资料时的密码校验。

覆盖：

* 子管理员不能封禁全站共享的 ``tourist`` 账号（等于关闭游客访问）；
* 子管理员不能重置普通用户密码（账号接管）；
* 修改用户名/邮箱必须验证当前密码。
"""

import os
import shutil
import tempfile
import unittest

# 避免在项目目录落 .secret_key 文件，与既有测试保持一致。
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import models
from app import create_app
from models import User

ADMIN_PASSWORD = "Round2AdminPass!123"
USER_PASSWORD = "secret123"
SUB_PASSWORD = "secret234"
NEW_PASSWORD = "hijacked456"


class PermissionGuardBase(unittest.TestCase):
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

    def login(self, username, password):
        return self.client.post(
            "/login", data={"username": username, "password": password}
        )

    def ensure_tourist(self):
        self.client.post("/tourist-login")
        self.client.post("/logout")
        return User.get_by_username("tourist")


class SubAdminGuardTestCase(PermissionGuardBase):
    def setUp(self):
        super().setUp()
        self.managed = User(username="managed", email="managed@example.com")
        self.managed.set_password(USER_PASSWORD)
        self.managed.save()
        sub = User(username="submod", email="submod@example.com")
        sub.set_password(SUB_PASSWORD)
        sub.save()
        sub.promote_to_sub_admin()
        self.sub = sub

    def test_sub_admin_cannot_ban_shared_tourist_account(self):
        tourist = self.ensure_tourist()
        self.login("submod", SUB_PASSWORD)

        response = self.client.post(
            f"/admin/user/{tourist.id}/ban",
            data={"reason": "closing guest access"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(User.get_by_username("tourist").is_banned)

    def test_sub_admin_edit_cannot_ban_shared_tourist_account(self):
        tourist = self.ensure_tourist()
        self.login("submod", SUB_PASSWORD)

        response = self.client.post(
            f"/admin/user/{tourist.id}/edit",
            data={
                "username": "tourist",
                "email": "tourist@example.com",
                "is_banned": "y",
                "banned_reason": "closing guest access",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(User.get_by_username("tourist").is_banned)

    def test_admin_can_still_ban_shared_tourist_account(self):
        tourist = self.ensure_tourist()
        self.login("admin", ADMIN_PASSWORD)

        self.client.post(
            f"/admin/user/{tourist.id}/ban",
            data={"reason": "closing guest access"},
        )

        self.assertTrue(User.get_by_username("tourist").is_banned)

    def test_sub_admin_cannot_unban_shared_tourist_account(self):
        # 封禁由管理员执行后，子管理员不能解除：解封同样等于自行开放游客访问。
        tourist = self.ensure_tourist()
        self.login("admin", ADMIN_PASSWORD)
        self.client.post(
            f"/admin/user/{tourist.id}/ban",
            data={"reason": "closing guest access"},
        )
        self.assertTrue(User.get_by_username("tourist").is_banned)

        self.client.post("/logout")
        self.login("submod", SUB_PASSWORD)
        response = self.client.post(f"/admin/user/{tourist.id}/unban")

        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.get_by_username("tourist").is_banned)

    def test_sub_admin_cannot_reset_regular_user_password(self):
        self.login("submod", SUB_PASSWORD)

        response = self.client.post(
            f"/admin/user/{self.managed.id}/edit",
            data={
                "username": "managed",
                "email": "managed@example.com",
                "password": NEW_PASSWORD,
                "password2": NEW_PASSWORD,
            },
        )

        self.assertEqual(response.status_code, 302)
        stored = User.get_by_id(self.managed.id)
        self.assertTrue(stored.check_password(USER_PASSWORD))
        self.assertFalse(stored.check_password(NEW_PASSWORD))

    def test_admin_can_reset_regular_user_password(self):
        self.login("admin", ADMIN_PASSWORD)

        response = self.client.post(
            f"/admin/user/{self.managed.id}/edit",
            data={
                "username": "managed",
                "email": "managed@example.com",
                "password": NEW_PASSWORD,
                "password2": NEW_PASSWORD,
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.get_by_id(self.managed.id).check_password(NEW_PASSWORD))

    def test_sub_admin_edit_form_hides_password_fields(self):
        self.login("submod", SUB_PASSWORD)
        page = self.client.get(f"/admin/user/{self.managed.id}/edit").get_data(
            as_text=True
        )
        self.assertNotIn('id="password"', page)
        self.assertNotIn('id="password2"', page)

        self.client.post("/logout")
        self.login("admin", ADMIN_PASSWORD)
        admin_page = self.client.get(f"/admin/user/{self.managed.id}/edit").get_data(
            as_text=True
        )
        self.assertIn('id="password"', admin_page)


class ProfilePasswordConfirmationTestCase(PermissionGuardBase):
    def setUp(self):
        super().setUp()
        self.client.post(
            "/register",
            data={
                "username": "person",
                "email": "person@example.com",
                "password": USER_PASSWORD,
                "password2": USER_PASSWORD,
            },
        )
        self.login("person", USER_PASSWORD)

    def edit(self, **data):
        payload = {"username": "person", "email": "person@example.com"}
        payload.update(data)
        return self.client.post("/edit-profile", data=payload)

    def test_username_change_requires_current_password(self):
        response = self.edit(username="person2")

        self.assertEqual(response.status_code, 302)
        self.assertIsNone(User.get_by_username("person2"))
        self.assertIsNotNone(User.get_by_username("person"))

    def test_email_change_requires_current_password(self):
        response = self.edit(email="person2@example.com")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            User.get_by_username("person").email,
            "person@example.com",
        )

    def test_wrong_current_password_blocks_identity_change(self):
        response = self.edit(username="person2", current_password="not-the-password")

        self.assertEqual(response.status_code, 302)
        self.assertIsNone(User.get_by_username("person2"))

    def test_identity_change_with_current_password_is_applied(self):
        response = self.edit(
            username="person2",
            email="person2@example.com",
            current_password=USER_PASSWORD,
        )

        self.assertEqual(response.status_code, 302)
        updated = User.get_by_username("person2")
        self.assertIsNotNone(updated)
        self.assertEqual(updated.email, "person2@example.com")

    def test_unchanged_profile_needs_no_password(self):
        response = self.edit()

        self.assertEqual(response.status_code, 302)
        self.assertIn("/user/person", response.headers["Location"])


if __name__ == "__main__":
    unittest.main()
