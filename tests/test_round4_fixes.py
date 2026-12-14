"""第四轮审计回归用例。

覆盖：
* 子管理员通过「编辑用户」表单取消勾选封禁，等价于解封共享 tourist 账号；
* 待审核视图的侧栏「全部反馈」角标误用当前视图的分页总数。
"""

import os
import re
import shutil
import tempfile
import unittest

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import models
from app import create_app
from models import Post, User

ADMIN_PASSWORD = "Round4AdminPass!123"
SUB_PASSWORD = "secret234"


class Round4Base(unittest.TestCase):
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


class TouristUnbanBypassTestCase(Round4Base):
    def setUp(self):
        super().setUp()
        sub = User(username="submod", email="submod@example.com")
        sub.set_password(SUB_PASSWORD)
        sub.save()
        sub.promote_to_sub_admin()

    def test_sub_admin_edit_form_cannot_unban_tourist(self):
        tourist = self.ensure_tourist()
        self.login("admin", ADMIN_PASSWORD)
        self.client.post(
            f"/admin/user/{tourist.id}/ban", data={"reason": "closing guest access"}
        )
        self.assertTrue(User.get_by_username("tourist").is_banned)

        self.client.post("/logout")
        self.login("submod", SUB_PASSWORD)
        # 编辑表单不勾选封禁 = 解除封禁，必须与 /unban 一样被拦住。
        response = self.client.post(
            f"/admin/user/{tourist.id}/edit",
            data={"username": "tourist", "email": "tourist@example.com"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            User.get_by_username("tourist").is_banned,
            "子管理员通过编辑表单解封了共享游客账号",
        )


class RailCountTestCase(Round4Base):
    def test_pending_view_rail_shows_all_feedback_total(self):
        owner = User(username="railowner", email="railowner@example.com")
        owner.set_password("secret123")
        owner.save()
        Post(
            title="Approved post",
            content="Long enough approved post body",
            user_id=owner.id,
            is_approved=True,
        ).save()
        for index in range(3):
            Post(
                title=f"Pending post {index}",
                content="Long enough pending post body",
                user_id=owner.id,
                is_tourist_post=True,
                is_approved=None,
            ).save()

        self.login("admin", ADMIN_PASSWORD)
        page = self.client.get("/index?include_pending=true").get_data(as_text=True)

        rail = re.search(r"全部反馈<span class=\"n\">(\d+)</span>", page)
        self.assertIsNotNone(rail, "侧栏「全部反馈」缺少角标")
        self.assertEqual(rail.group(1), "1", "全部反馈角标误用了待审核视图的计数")


if __name__ == "__main__":
    unittest.main()
