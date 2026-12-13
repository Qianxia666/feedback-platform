"""注册页「表单可提交」回归测试。

背景（P0）：`forms.py` 的 RegisterForm 带 `password2`（EqualTo('password')），
但 `templates/register.html` 没有渲染该字段，真实浏览器提交时只会带
username/email/password，`validate_on_submit()` 恒为 False，注册链路整体不可用。

已有的注册测试都在请求里手写 `password2`，绕过了模板，所以抓不到这类缺陷。
本文件的做法是：先从渲染出的 HTML 里抽取真实存在的 input name，
再「只用这些字段」提交，等价于真实浏览器的行为。
"""

import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

# 与 test_app.py 保持一致：避免在仓库内生成 .secret_key
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import models
from app import create_app

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"

ADMIN_PASSWORD = "AuditAdminPass!123"
USER_PASSWORD = "secret123"
USERNAME = "regformuser"
EMAIL = "regformuser@example.com"

INPUT_TAG_RE = re.compile(r"<input\b[^>]*>", re.IGNORECASE)
NAME_ATTR_RE = re.compile(r'\bname="([^"]+)"', re.IGNORECASE)
TYPE_ATTR_RE = re.compile(r'\btype="([^"]+)"', re.IGNORECASE)


class RegisterFormSubmittableTestCase(unittest.TestCase):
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

    def _rendered_register_html(self):
        response = self.client.get("/register")
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def _submittable_field_names(self, html):
        """抽取浏览器会随表单提交的 input name（跳过 type=submit）。"""
        names = []
        for tag in INPUT_TAG_RE.findall(html):
            name_match = NAME_ATTR_RE.search(tag)
            if not name_match:
                continue
            type_match = TYPE_ATTR_RE.search(tag)
            if type_match and type_match.group(1).lower() in ("submit", "button"):
                continue
            names.append(name_match.group(1))
        return names

    def test_register_page_renders_password2_field(self):
        """register.html 必须渲染 password2（label + input），模板内出现次数 ≥ 3。"""
        html = self._rendered_register_html()
        self.assertIn("password2", self._submittable_field_names(html))
        # label/for 与 input/id 两处运行期锚点（错误 span 只在报错时渲染，见下一个用例）
        self.assertIn('for="password2"', html)
        self.assertIn('id="password2"', html)
        self.assertGreaterEqual(html.count("password2"), 3)

        template_source = (TEMPLATES_DIR / "register.html").read_text(encoding="utf-8")
        self.assertGreaterEqual(
            template_source.count("password2"),
            3,
            msg="register.html 中 password2 出现次数不足（label/input/error 三处）",
        )
        self.assertIn('id="password2-error"', template_source)

    def test_register_succeeds_with_only_rendered_fields(self):
        """只用页面真实渲染的字段提交（模拟浏览器），必须注册成功并 302 到 /login。"""
        html = self._rendered_register_html()
        field_names = self._submittable_field_names(html)
        values = {
            "username": USERNAME,
            "email": EMAIL,
            "password": USER_PASSWORD,
            "password2": USER_PASSWORD,
        }
        missing = [
            name
            for name in ("username", "email", "password", "password2")
            if name not in field_names
        ]
        self.assertEqual(missing, [], msg=f"注册页缺少字段输入框: {missing}")

        data = {name: values[name] for name in field_names if name in values}
        response = self.client.post("/register", data=data)

        self.assertEqual(
            response.status_code,
            302,
            msg=f"注册未提交成功，响应体片段: {response.get_data(as_text=True)[:400]}",
        )
        self.assertIn("/login", response.headers["Location"])
        self.assertIsNotNone(models.User.get_by_username_ci(USERNAME))

    def test_register_rejects_mismatched_password2_with_visible_error(self):
        """password2 不匹配时应 200 回显表单，并渲染可访问的不匹配错误提示。"""
        response = self.client.post(
            "/register",
            data={
                "username": USERNAME,
                "email": EMAIL,
                "password": USER_PASSWORD,
                "password2": USER_PASSWORD + "x",
            },
        )

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("两次输入的密码不一致", html)
        self.assertIn('id="password2-error"', html)
        self.assertIn('aria-describedby="password2-error"', html)
        self.assertIn('aria-invalid="true"', html)
        self.assertIsNone(models.User.get_by_username_ci(USERNAME))


if __name__ == "__main__":
    unittest.main()
