"""P1 安全回归：鉴权装饰器覆盖 + admin 路由垂直越权。

对应 ``findings/P1_security.md``「全量复审（2026-12-11）」的 C5 / C7：

* 每个路由都必须显式挂 ``@login_required``，不依赖 ``before_request`` 的隐式兜底；
* 普通登录用户访问任何 ``/admin/*`` 必须被拒，不能出现 200。
"""

import os
import re
import shutil
import tempfile
import unittest

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import models
from app import create_app

ADMIN_PASSWORD = "AuditAdminPass!123"
USER_PASSWORD = "secret123"

# 预期对匿名公开的 endpoint（布尔判断见 README/SECURITY.md 的部署说明）
PUBLIC_ENDPOINTS = {"healthz", "login", "register", "tourist_login", "static"}


def concrete_path(rule):
    """把 ``/post/<int:id>`` 之类规则填成可请求的真实路径。"""
    values = {"username": "admin", "role": "sub_admin"}

    def repl(match):
        name = match.group(1)
        if name in values:
            return values[name]
        return "1"

    return re.sub(r"<(?:[a-z]+:)?([a-zA-Z_]+)>", repl, rule.rule)


class AuthRouteCoverageTestCase(unittest.TestCase):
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

    def iter_routes(self):
        for rule in self.app.url_map.iter_rules():
            if rule.endpoint in PUBLIC_ENDPOINTS:
                continue
            yield rule

    def test_anonymous_hits_login_for_every_private_route(self):
        """C5：所有非公开路由对匿名用户的响应必须是 302 → /login。"""
        checked = 0
        for rule in self.iter_routes():
            path = concrete_path(rule)
            if "GET" in rule.methods:
                response = self.client.get(path)
            else:
                response = self.client.post(path)
            self.assertEqual(
                response.status_code,
                302,
                msg=f"{rule.endpoint} {rule.methods} {path} 未拦截匿名访问",
            )
            self.assertIn("/login", response.headers.get("Location", ""))
            checked += 1
        # 路由表若被误清空，这条断言会失败，避免"零用例也通过"。
        self.assertGreaterEqual(checked, 25)

    def test_user_profile_decorator_is_explicit(self):
        """C5：/user/<username> 曾只靠 before_request 兜底，现必须显式装饰。

        ``login_required`` 用 functools.wraps 包装，故视图函数带 ``__wrapped__``。
        """
        view = self.app.view_functions["user_profile"]
        self.assertTrue(
            hasattr(view, "__wrapped__"),
            msg="/user/<username> 缺少显式 @login_required",
        )
        anonymous = self.client.get("/user/admin")
        self.assertEqual(anonymous.status_code, 302)
        self.assertIn("/login", anonymous.headers["Location"])

    def test_regular_user_cannot_reach_admin_routes(self):
        """C7：普通登录用户访问 /admin/* 必须是 302/403，绝不能 200。"""
        self.client.post(
            "/register",
            data={
                "username": "plainuser",
                "email": "plainuser@example.com",
                "password": USER_PASSWORD,
                "password2": USER_PASSWORD,
            },
        )
        self.client.post(
            "/login", data={"username": "plainuser", "password": USER_PASSWORD}
        )

        checked = 0
        for rule in self.app.url_map.iter_rules():
            if not rule.rule.startswith("/admin/"):
                continue
            path = concrete_path(rule)
            if "GET" in rule.methods:
                response = self.client.get(path)
            else:
                response = self.client.post(path)
            self.assertIn(
                response.status_code,
                (302, 403),
                msg=f"普通用户访问 {rule.endpoint} {path} 得到 {response.status_code}",
            )
            checked += 1
        self.assertGreaterEqual(checked, 10)


if __name__ == "__main__":
    unittest.main()
