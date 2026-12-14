"""R2-23 可访问性回归：表单错误必须用 aria-invalid + aria-describedby 关联到输入框。

问题：登录 / 注册页的错误提示只是视觉上的 ``<span class="error">``，
既没有 id，输入框也没有 ``aria-invalid`` / ``aria-describedby``。
屏幕阅读器用户提交失败后无法知道"哪个框错了、错在哪"。

本用例锁死三件事：

1. 提交非法值后，出错字段的 input 带 ``aria-invalid="true"``，
   且 ``aria-describedby`` 指向同字段错误提示的稳定 id
   （``username-error`` / ``email-error`` / ``password-error``）；
2. 错误提示 span 真实渲染出上述 id；
3. 属性按错误条件渲染，正常 GET 页面绝不常开（防止"全页 aria-invalid=true"）。

注意：属性必须用 ``**{'aria-invalid': ...}`` 传，不能写 ``aria_invalid=``，
否则 WTForms 会原样输出无效的 ``aria_invalid`` 属性（模板侧另有 grep 守护）。
"""

import os
import re
import shutil
import tempfile
import unittest

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import models
from app import create_app


class FormErrorAriaTestCase(unittest.TestCase):
    """错误提示与输入框的 ARIA 关联回归。"""

    def setUp(self):
        self.original_admin_password = os.environ.get("ADMIN_PASSWORD")
        os.environ["ADMIN_PASSWORD"] = "A11yTestAdminPass!123"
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

    def input_tag(self, html, field_id):
        """取出 ``id="<field_id>"`` 的 input 标签，用于只在该标签内断言 aria。"""
        match = re.search(rf'<input[^>]*\bid="{re.escape(field_id)}"[^>]*>', html)
        if match is None:
            self.fail(f"未找到 id={field_id!r} 的 input 标签")
        return match.group(0)

    def assert_field_linked(self, html, field_id, page):
        """断言某字段的 input 与错误提示形成 ARIA 关联。"""
        tag = self.input_tag(html, field_id)
        self.assertIn(
            'aria-invalid="true"',
            tag,
            msg=f'{page} 的 {field_id} 未标记 aria-invalid="true"\n{tag}',
        )
        self.assertIn(
            f'aria-describedby="{field_id}-error"',
            tag,
            msg=f"{page} 的 {field_id} 未通过 aria-describedby 关联错误提示\n{tag}",
        )
        self.assertIn(
            f'id="{field_id}-error"',
            html,
            msg=f'{page} 的 {field_id} 错误提示缺少 id="{field_id}-error"',
        )

    def test_form_errors_are_linked_and_not_always_on(self):
        # 1) 空登录表单：用户名 + 密码都必须带 ARIA 关联
        login = self.client.post("/login", data={})
        self.assertEqual(login.status_code, 200)
        login_html = login.get_data(as_text=True)
        for field_id in ("username", "password"):
            self.assert_field_linked(login_html, field_id, "/login")

        # 2) 注册表单：用户名 + 邮箱 + 密码都必须带 ARIA 关联。
        # 邮箱是可选项，空值不产生错误；这里提交一个格式非法的邮箱来触发出错分支。
        register = self.client.post("/register", data={"email": "not-an-email"})
        self.assertEqual(register.status_code, 200)
        register_html = register.get_data(as_text=True)
        for field_id in ("username", "email", "password"):
            self.assert_field_linked(register_html, field_id, "/register")

        # 3) 只有出错的字段才加属性：用户名合法 / 密码为空
        partial = self.client.post("/login", data={"username": "alice"})
        self.assertEqual(partial.status_code, 200)
        partial_html = partial.get_data(as_text=True)
        username_tag = self.input_tag(partial_html, "username")
        self.assertNotIn(
            "aria-invalid",
            username_tag,
            msg=f"username 无错误却被标记 aria-invalid\n{username_tag}",
        )
        self.assertNotIn(
            "aria-describedby",
            username_tag,
            msg=f"username 无错误却被标记 aria-describedby\n{username_tag}",
        )
        self.assert_field_linked(partial_html, "password", "/login(仅密码错误)")

        # 4) 正常 GET 页面严禁常开
        for path in ("/login", "/register"):
            page = self.client.get(path)
            self.assertEqual(page.status_code, 200)
            html = page.get_data(as_text=True)
            self.assertNotIn(
                "aria-invalid", html, msg=f"{path} 无错误却常开 aria-invalid"
            )
            self.assertNotIn(
                "aria-describedby", html, msg=f"{path} 无错误却常开 aria-describedby"
            )


if __name__ == "__main__":
    unittest.main()
