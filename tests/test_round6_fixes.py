"""第六轮审计回归用例。

覆盖：
* 游客作者在已审核通过的游客帖上仍能看到「采纳 / 取消采纳」，点击必被后端拒绝；
* 个人主页缺少「已阻止」分支，被拒绝的游客帖显示成「待受理」；
* 403 错误页文案硬编码，``_error_response`` 传入的 title/text 成为死值；
* 列表分页排序缺少唯一 tiebreaker，同一秒内写入的记录可能重复或漏页；
* 评论框没有 maxlength，与后端 500 字上限脱钩。
"""

import os
import shutil
import tempfile
import unittest

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import models
from app import create_app
from models import Comment, Post, User

ADMIN_PASSWORD = "Round6AdminPass!123"


class Round6Base(unittest.TestCase):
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

    def make_user(self, username, password="secretpass123"):
        user = User(username=username, email=f"{username}@example.com")
        user.set_password(password)
        user.save()
        return user

    def login(self, username, password="secretpass123"):
        return self.client.post(
            "/login", data={"username": username, "password": password}
        )


class TouristAuthorAcceptControlsTestCase(Round6Base):
    def test_tourist_author_cannot_see_accept_controls(self):
        self.client.post("/tourist-login")
        tourist = User.get_by_username("tourist")
        self.assertIsNotNone(tourist)

        post = Post(
            title="游客反馈标题",
            content="游客发布的反馈正文，长度足够渲染详情页。",
            user_id=tourist.id,
            is_tourist_post=True,
            is_approved=True,
        )
        post.save()
        helper = self.make_user("helper")
        comment = Comment(content="工作人员的回应", user_id=helper.id, post_id=post.id)
        comment.save()

        body = self.client.get(f"/post/{post.id}").get_data(as_text=True)

        # 后端会以 username == "tourist" 拒绝采纳，前端就不该渲染入口。
        self.assertNotIn(f"/comment/{comment.id}/accept", body)
        self.assertNotIn("取消采纳", body)


class UserProfileRejectedPostTestCase(Round6Base):
    def test_rejected_tourist_post_is_not_labelled_pending(self):
        author = self.make_user("reporter")
        Post(
            title="被拒绝的游客反馈",
            content="这条游客反馈已被管理员拒绝，状态标签不应显示成排队中。",
            user_id=author.id,
            is_tourist_post=True,
            is_approved=False,
        ).save()

        self.login("admin", ADMIN_PASSWORD)
        body = self.client.get(f"/user/{author.username}").get_data(as_text=True)

        self.assertIn("已阻止", body)
        self.assertNotIn("待受理", body)


class ForbiddenErrorPageTestCase(Round6Base):
    def test_403_page_uses_handler_text(self):
        owner = self.make_user("owner")
        post = Post(
            title="别人的反馈",
            content="这条反馈属于 owner，intruder 无权删除。",
            user_id=owner.id,
        )
        post.save()

        self.make_user("intruder")
        self.login("intruder")

        response = self.client.post(f"/post/{post.id}/delete")
        self.assertEqual(response.status_code, 403)
        body = response.get_data(as_text=True)
        # 该 403 是「不是作者」，不是「只对管理员开放」，文案必须来自处理器。
        self.assertIn("无权访问", body)
        self.assertIn("你没有访问这个页面的权限", body)


class StablePaginationOrderTestCase(Round6Base):
    def test_equal_timestamps_fall_back_to_id_desc(self):
        author = self.make_user("sorter")
        for index in range(3):
            Post(
                title=f"同秒反馈 {index}",
                content="同一秒内写入的反馈正文，用于验证排序稳定性。",
                user_id=author.id,
            ).save()

        conn = models.get_db_connection()
        try:
            conn.execute("UPDATE post SET created_at = ?", ("2026-01-01 00:00:00",))
            conn.commit()
        finally:
            conn.close()

        result = Post.get_all(page=1, per_page=10, include_deleted=True)
        ids = [post.id for post in result.items]

        self.assertEqual(len(ids), 3)
        self.assertEqual(
            ids, sorted(ids, reverse=True), "同秒记录必须按 id 逆序稳定排序"
        )


class CommentLengthContractTestCase(Round6Base):
    def test_comment_box_carries_server_maxlength(self):
        author = self.make_user("poster")
        post = Post(
            title="评论长度契约",
            content="验证评论框的 maxlength 与后端 COMMENT_MAX_LENGTH 一致。",
            user_id=author.id,
        )
        post.save()

        self.login("poster")
        body = self.client.get(f"/post/{post.id}").get_data(as_text=True)

        self.assertIn('maxlength="500"', body)


if __name__ == "__main__":
    unittest.main()
