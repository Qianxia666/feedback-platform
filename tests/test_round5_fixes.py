"""第五轮审计回归用例。

覆盖：
* CSRF 校验失败被通用 400 文案吞掉，用户看不到「页面已过期」这一真实原因；
* 登录失败分支丢弃 ``next``，一次输错就丢失深链接回跳目标；
* 管理员关闭游客回应后，游客仍能看到可点击但无响应的「回复」按钮。
"""

import os
import shutil
import tempfile
import unittest

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import models
from app import create_app
from models import Comment, Post, Settings, User

ADMIN_PASSWORD = "Round5AdminPass!123"


class Round5Base(unittest.TestCase):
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

    def make_post_with_comment(self):
        author = User(username="reporter", email="reporter@example.com")
        author.set_password("secret123")
        author.save()
        post = Post(
            title="页面过期测试",
            content="这是一个长度足够的反馈正文，用于详情页渲染。",
            user_id=author.id,
        )
        post.save()
        Comment(content="第一条回应", user_id=author.id, post_id=post.id).save()
        return post


class CsrfErrorPageTestCase(Round5Base):
    def test_csrf_failure_explains_session_expiry(self):
        self.app.config["WTF_CSRF_ENABLED"] = True
        try:
            response = self.client.post(
                "/login", data={"username": "nobody", "password": "whatever"}
            )
        finally:
            self.app.config["WTF_CSRF_ENABLED"] = False

        self.assertEqual(response.status_code, 400)
        body = response.get_data(as_text=True)
        self.assertIn("页面已过期", body)
        self.assertIn("重新提交", body)


class LoginNextPreservationTestCase(Round5Base):
    def test_failed_login_keeps_next_target(self):
        response = self.client.post(
            "/login?next=/post/12",
            data={"username": "missing-user", "password": "wrong-password"},
        )

        self.assertEqual(response.status_code, 302)
        location = response.headers["Location"]
        self.assertIn("/login", location)
        self.assertIn("next=", location)
        self.assertIn("/post/12", location)


class TouristReplyButtonTestCase(Round5Base):
    def test_reply_button_hidden_when_tourist_comment_disabled(self):
        post = self.make_post_with_comment()
        Settings.set("allow_tourist_comment", "false")

        self.client.post("/tourist-login")
        response = self.client.get(f"/post/{post.id}")

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        # 表单已隐藏，回复按钮也必须一起隐藏，否则点击后静默无响应。
        self.assertNotIn('class="reply-act reply-button"', body)
        self.assertIn("管理员已关闭游客回应", body)


if __name__ == "__main__":
    unittest.main()
