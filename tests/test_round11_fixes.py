"""第十一轮审计回归用例。

覆盖：
* 待审核/已拒绝的游客反馈不能置顶、不能采纳评论，详情页不应渲染必然失败的
  「置顶」「采纳」入口；
* 审核通过/拒绝在页面打开后帖子已被删除的竞态下，模型层抛 ``ValueError``，
  路由需要给出可读提示而不是 500。
"""

import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import models
from app import create_app
from models import Comment, Post, User

ADMIN_PASSWORD = "Round11AdminPass!123"


class Round11Base(unittest.TestCase):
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

    def login(self, username, password="secretpass123"):
        return self.client.post(
            "/login", data={"username": username, "password": password}
        )

    def make_tourist_post(self, approved=None):
        tourist = User.get_by_username("tourist")
        post = Post(
            title="游客反馈",
            content="这是一条足够长的游客反馈内容。",
            user_id=tourist.id,
            is_tourist_post=True,
            is_approved=approved,
        )
        post.save()
        return post

    def make_comment(self, post):
        comment = Comment(
            content="这是一条回应内容。",
            post_id=post.id,
            user_id=User.get_by_username("tourist").id,
        )
        comment.save()
        return comment


class DetailDeadEntryTestCase(Round11Base):
    def test_pending_tourist_post_hides_moderation_entries(self):
        self.login("admin", ADMIN_PASSWORD)
        post = self.make_tourist_post(approved=None)
        comment = self.make_comment(post)

        body = self.client.get(f"/post/{post.id}").get_data(as_text=True)

        self.assertNotIn(f"/post/{post.id}/pin", body, "待审核帖子不应渲染置顶入口")
        self.assertNotIn(
            f"/comment/{comment.id}/accept", body, "待审核帖子不应渲染采纳入口"
        )

    def test_approved_tourist_post_keeps_moderation_entries(self):
        self.login("admin", ADMIN_PASSWORD)
        post = self.make_tourist_post(approved=True)
        comment = self.make_comment(post)

        body = self.client.get(f"/post/{post.id}").get_data(as_text=True)

        self.assertIn(f"/post/{post.id}/pin", body)
        self.assertIn(f"/comment/{comment.id}/accept", body)


class ReviewRaceTestCase(Round11Base):
    def test_approve_with_stale_state_does_not_500(self):
        self.login("admin", ADMIN_PASSWORD)
        post = self.make_tourist_post(approved=None)

        with patch.object(
            Post, "approve", side_effect=ValueError("已删除的反馈不能审核通过")
        ):
            response = self.client.post(
                f"/post/{post.id}/approve", follow_redirects=True
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("该反馈状态已变化", response.get_data(as_text=True))

    def test_reject_with_stale_state_does_not_500(self):
        self.login("admin", ADMIN_PASSWORD)
        post = self.make_tourist_post(approved=None)

        with patch.object(
            Post, "reject", side_effect=ValueError("已删除的反馈不能拒绝")
        ):
            response = self.client.post(
                f"/post/{post.id}/reject", follow_redirects=True
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("该反馈状态已变化", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
