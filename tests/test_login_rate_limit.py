import os
import shutil
import tempfile
import unittest

# Keep test imports deterministic and avoid creating a project-local secret file.
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import models
from app import create_app
from models import LoginAttempt, User

ADMIN_PASSWORD = "RateLimitAdminPass!123"
USER_PASSWORD = "secret123"
CLIENT = "127.0.0.1"
ATTEMPT_KEY = f"{CLIENT}:person"


class LoginRateLimitTestCase(unittest.TestCase):
    def setUp(self):
        self.original_admin_password = os.environ.get("ADMIN_PASSWORD")
        os.environ["ADMIN_PASSWORD"] = ADMIN_PASSWORD
        self.temp_dir = tempfile.mkdtemp()
        models.db_dir = self.temp_dir
        models.DB_PATH = os.path.join(self.temp_dir, "feedback.db")
        self.app = create_app()
        self.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        self.client = self.app.test_client()
        user = User(username="person", email="person@example.com")
        user.set_password(USER_PASSWORD)
        user.save()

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

    def test_failure_burst_blocks_even_correct_password(self):
        for _ in range(LoginAttempt.MAX_FAILURES):
            self.login("person", "wrong-password")
        self.assertEqual(
            LoginAttempt.failure_count(ATTEMPT_KEY), LoginAttempt.MAX_FAILURES
        )
        self.assertTrue(LoginAttempt.is_blocked(ATTEMPT_KEY))
        response = self.login("person", USER_PASSWORD)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/login"))
        with self.client.session_transaction() as session:
            self.assertNotIn("_user_id", session)

    def test_blocked_login_explains_the_limit(self):
        for _ in range(LoginAttempt.MAX_FAILURES):
            self.login("person", "wrong-password")
        response = self.login("person", USER_PASSWORD)
        follow = self.client.get(response.headers["Location"])
        self.assertIn("登录失败次数过多", follow.get_data(as_text=True))

    def test_successful_login_clears_failures(self):
        self.login("person", "wrong-password")
        self.login("person", "wrong-password")
        self.assertEqual(LoginAttempt.failure_count(ATTEMPT_KEY), 2)
        response = self.login("person", USER_PASSWORD)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(LoginAttempt.failure_count(ATTEMPT_KEY), 0)
        self.assertFalse(LoginAttempt.is_blocked(ATTEMPT_KEY))

    def test_expired_failures_are_ignored_and_pruned(self):
        for _ in range(3):
            self.login("person", "wrong-password")
        conn = models.get_db_connection()
        try:
            conn.execute("UPDATE login_attempt SET created_at = '2000-01-01 00:00:00'")
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(LoginAttempt.failure_count(CLIENT), 0)
        LoginAttempt.record_failure(CLIENT)
        self.assertEqual(LoginAttempt.failure_count(CLIENT), 1)
        self.assertFalse(LoginAttempt.is_blocked(CLIENT))

    def test_proxy_header_is_ignored_by_default(self):
        response = self.client.post(
            "/login",
            data={"username": "person", "password": "wrong-password"},
            headers={"X-Forwarded-For": "203.0.113.9"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(LoginAttempt.failure_count("203.0.113.9"), 0)
        self.assertEqual(LoginAttempt.failure_count(ATTEMPT_KEY), 1)

    def test_proxy_header_is_used_when_explicitly_trusted(self):
        self.app.config["TRUST_PROXY_HEADERS"] = True
        for _ in range(LoginAttempt.MAX_FAILURES):
            self.client.post(
                "/login",
                data={"username": "person", "password": "wrong-password"},
                headers={"X-Forwarded-For": "203.0.113.9, 10.0.0.1"},
            )
        # 只信任最右一跳（代理追加的真实地址）；最左值是客户端可伪造的。
        self.assertTrue(LoginAttempt.is_blocked("10.0.0.1:person"))
        self.assertFalse(LoginAttempt.is_blocked("203.0.113.9:person"))
        self.assertEqual(LoginAttempt.failure_count(ATTEMPT_KEY), 0)


if __name__ == "__main__":
    unittest.main()
