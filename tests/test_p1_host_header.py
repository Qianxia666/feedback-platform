"""P1 健壮性回归：不可信 Host 下错误页不得把 400 升级成 500。

根因：配置了 TRUSTED_HOSTS 后，不可信 Host 会让 Flask 在构造请求上下文时
把 ``url_adapter`` 置为 ``None``（``SecurityError`` 存进
``request.routing_exception``）。错误页模板里的 ``url_for(...)`` 随后抛
``AttributeError: 'NoneType' object has no attribute 'build'``，异常逃出
WSGI 栈 → 线上 500 / 空响应体。

修复后要求：任何 Host 下 400 处理器都能返回 400 且 body 非空、不泄漏内部异常。
"""

import os
import shutil
import tempfile
import unittest

# 避免在项目目录落 .secret_key 文件，与既有测试保持一致。
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

from flask import render_template

import models
from app import _error_page_url_for, create_app
from config import Config

ADMIN_PASSWORD = "HostHeaderPass!2026"
EVIL_HOST = "evil.example.com"
TRUSTED_HOST = "localhost"
TRUSTED_HOSTS_VALUE = ["localhost", "127.0.0.1"]


class UntrustedHostErrorPageTestCase(unittest.TestCase):
    def setUp(self):
        self.original_admin_password = os.environ.get("ADMIN_PASSWORD")
        os.environ["ADMIN_PASSWORD"] = ADMIN_PASSWORD

        # Config.TRUSTED_HOSTS 在类定义时定型，直接改类属性比 reload 更可控。
        self.original_trusted_hosts = Config.TRUSTED_HOSTS
        Config.TRUSTED_HOSTS = list(TRUSTED_HOSTS_VALUE)

        self.temp_dir = tempfile.mkdtemp()
        models.db_dir = self.temp_dir
        models.DB_PATH = os.path.join(self.temp_dir, "feedback.db")

        self.app = create_app()
        self.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        self.client = self.app.test_client()

    def tearDown(self):
        Config.TRUSTED_HOSTS = self.original_trusted_hosts
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        if self.original_admin_password is None:
            os.environ.pop("ADMIN_PASSWORD", None)
        else:
            os.environ["ADMIN_PASSWORD"] = self.original_admin_password

    def _get(self, path, host):
        return self.client.get(path, headers={"Host": host})

    def assert_readable_error_page(self, response, expected_code):
        self.assertEqual(response.status_code, expected_code)
        self.assertEqual(response.mimetype, "text/html")
        body = response.get_data(as_text=True)
        self.assertTrue(body.strip(), "错误页 body 不得为空")
        self.assertIn(str(expected_code), body)
        # 不允许把内部异常细节回显给客户端。
        for leaked in ("AttributeError", "NoneType", "Traceback", "url_adapter"):
            self.assertNotIn(leaked, body)

    def test_untrusted_host_root_returns_400_with_body(self):
        response = self._get("/", EVIL_HOST)
        self.assert_readable_error_page(response, 400)
        self.assertIn("请求有误", response.get_data(as_text=True))

    def test_untrusted_host_unknown_path_returns_400_not_crash(self):
        # Host 校验先于路由匹配，未知路径同样必须是 400 而不是 500/空响应体。
        response = self._get("/this-path-does-not-exist", EVIL_HOST)
        self.assert_readable_error_page(response, 400)

    def test_untrusted_host_admin_bad_view_returns_400_not_crash(self):
        response = self._get("/admin/pending-posts?status=bad", EVIL_HOST)
        self.assert_readable_error_page(response, 400)

    def test_error_page_link_does_not_need_url_for(self):
        # 静态兜底页的返回链接必须是硬编码 '/'，不依赖 url_for 构建。
        body = self._get("/", EVIL_HOST).get_data(as_text=True)
        self.assertIn('href="/"', body)

    def test_trusted_host_still_gets_styled_404_template(self):
        # 正常 Host 下仍走版式化模板，确认修复没有偷掉原有错误页。
        response = self._get("/this-path-does-not-exist", TRUSTED_HOST)
        self.assertEqual(response.status_code, 404)
        body = response.get_data(as_text=True)
        self.assertIn("ERROR 404", body)
        self.assertIn("/static/css/issue.css", body)

    def test_untrusted_host_renders_styled_error_page_without_warning(self):
        # 不可信 Host 也必须渲染出带样式的错误页，而不是静默降级到静态页；
        # 每次请求都打一条「降级为静态错误页」WARNING 同样是缺陷信号。
        with self.assertNoLogs("app", level="WARNING"):
            response = self._get("/", EVIL_HOST)
        body = response.get_data(as_text=True)
        self.assertIn('class="err-code"', body)
        self.assertIn("/static/css/issue.css", body)

    def test_every_error_template_renders_without_url_adapter(self):
        # 不可信 Host 下所有请求先被拦成 400，403/404/413/500 只能直渲染验证
        # 模板本身不再依赖 url_adapter。
        with self.app.test_request_context("/", headers={"Host": EVIL_HOST}):
            for code in (400, 403, 404, 413, 500):
                with self.subTest(code=code):
                    body = render_template(f"{code}.html", url_for=_error_page_url_for)
                    self.assertIn('class="err-code"', body)
                    self.assertIn(f"ERROR {code}", body)
                    self.assertIn("/static/css/issue.css", body)


if __name__ == "__main__":
    unittest.main()
