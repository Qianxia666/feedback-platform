"""第九轮审计回归用例。

覆盖：
* 导出数据库是下载型响应：「提交中」锁一旦打在隐藏表单上就没有复原路径，
  第二次点击会被静默吞掉；
* 用户资料整行写回会用页面打开时的快照覆盖并发修改的密码与 auth_version；
* 反馈的审核/置顶/删除都是独立单列状态，整行写回会让并发操作互相覆盖；
* 子管理员在游客账号编辑页看到必然失败的封禁开关。
"""

import os
import shutil
import tempfile
import unittest

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import models
from app import create_app
from models import Post, User

ADMIN_PASSWORD = "Round9AdminPass!123"


class Round9Base(unittest.TestCase):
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


class StaleSnapshotTestCase(Round9Base):
    def test_profile_save_does_not_rollback_concurrent_password_change(self):
        user = self.make_user("alice")
        stale = User.get_by_id(user.id)

        # 用户在另一个标签页改密码（auth_version +1、哈希换新）
        fresh = User.get_by_id(user.id)
        fresh.set_password("BrandNewPass!123")
        fresh.save()
        self.assertEqual(fresh.auth_version, 1)

        # 管理员拿着打开页面那一刻的快照只改邮箱
        stale.email = "alice-new@example.com"
        stale.save()

        reloaded = User.get_by_id(user.id)
        self.assertEqual(reloaded.email, "alice-new@example.com")
        self.assertEqual(reloaded.auth_version, 1, "auth_version 被旧快照回滚")
        self.assertTrue(
            reloaded.check_password("BrandNewPass!123"), "新密码被旧快照覆盖"
        )
        self.assertFalse(reloaded.check_password("secretpass123"), "旧密码不应重新可用")

    def test_restore_with_stale_snapshot_does_not_revert_rejection(self):
        tourist = User.get_by_username("tourist")
        post = Post(
            title="游客反馈",
            content="内容",
            user_id=tourist.id,
            is_tourist_post=True,
            is_approved=True,
        )
        post.save()

        stale = Post.get_by_id(post.id)  # 审核通过时的快照
        Post.get_by_id(post.id).reject()  # 另一位管理员拒绝

        stale.restore()  # 用旧快照恢复（本行只应改动删除标记）

        reloaded = Post.get_by_id(post.id)
        self.assertFalse(reloaded.is_approved, "恢复操作把已拒绝的帖子改回了通过")


class DeadEntryTestCase(Round9Base):
    def test_export_form_skips_submit_guard(self):
        self.login("admin", ADMIN_PASSWORD)
        body = self.client.get("/admin/settings").get_data(as_text=True)
        self.assertIn("data-skip-submit-guard", body)

    def test_sub_admin_edit_tourist_page_hides_ban_toggle(self):
        self.make_user("helper", is_sub_admin=True)
        self.login("helper")
        tourist = User.get_by_username("tourist")

        body = self.client.get(f"/admin/user/{tourist.id}/edit").get_data(as_text=True)
        self.assertNotIn('id="is_banned"', body, "子管理员不应看到必然失败的封禁开关")

        response = self.client.post(
            f"/admin/user/{tourist.id}/edit",
            data={"username": "tourist", "email": "tourist-new@example.com"},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)

        reloaded = User.get_by_username("tourist")
        self.assertEqual(reloaded.email, "tourist-new@example.com")
        self.assertFalse(reloaded.is_banned, "未渲染的复选框不应被当成解封/封禁操作")


if __name__ == "__main__":
    unittest.main()
