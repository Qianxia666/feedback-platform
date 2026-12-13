"""P1 第 2 轮：长度约束「单一真源」契约回归（feedback-platform）。

覆盖的缺陷（P1）：
    修复前 forms.py 各表单直接写死 ``Length(min=8, max=128)`` 且不带 ``message``，
    错误提示走 WTForms 英文默认文案（"Field must be between 8 and 128 characters
    long."），而模板里又各自硬编码「至少 6 位」之类的提示 —— 同一个长度约束在
    4 个地方各说一套。修复后 forms.py 顶部是唯一真源，字段与模板都从常量取值。

本文件锁三件事：
    1. 常量表存在且数值就是文档承诺的值（防止有人改数值不动文案）；
    2. 边界行为与常量一致（7/8/129、2/3/101、9/10/1001），且错误文案是中文、
       不含 WTForms 英文默认短语（防止有人回退成无 message 的 Length()）；
    3. 模板里只用变量、不再出现硬编码数字（防止再次漂移）。

运行：
    cd P1 && .venv/bin/python -m unittest discover -s tests -v
"""

import os
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("SECRET_KEY", "test-form-length-contract-round2")

from flask import Flask
from werkzeug.datastructures import MultiDict

import forms

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = ROOT / "templates"
APP_PY = ROOT / "app.py"

# 文档与错误文案承诺的契约值。故意写成字面量而不是读 forms 的常量：
# 若有人改了 forms.py 的数值，这里必须红灯，否则「单一真源」会静默变成「单一出错源」。
EXPECTED_CONSTANTS = {
    "PASSWORD_MIN_LENGTH": 8,
    "PASSWORD_MAX_LENGTH": 128,
    "POST_TITLE_MIN_LENGTH": 3,
    "POST_TITLE_MAX_LENGTH": 100,
    "POST_CONTENT_MIN_LENGTH": 10,
    "POST_CONTENT_MAX_LENGTH": 1000,
}

EXPECTED_MESSAGES = {
    "PASSWORD_LENGTH_MESSAGE": "密码长度需为 8-128 个字符",
    "POST_TITLE_LENGTH_MESSAGE": "标题长度需为 3-100 个字符",
    "POST_CONTENT_LENGTH_MESSAGE": "内容长度需为 10-1000 个字符",
}

# WTForms 默认英文文案的特征片段。中文文案里不应出现任何一个。
ENGLISH_LEAK_TOKENS = (
    "must be",
    "characters",
    "characters long",
    "Field must",
    "Length",
)

VALID_USERNAME = "lencheck_user"
VALID_EMAIL = "lencheck@example.com"


def _make_app():
    """最小 Flask app：只满足 FlaskForm 对 SECRET_KEY / CSRF 配置的需要。"""
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY="test-form-length-contract-round2",
        WTF_CSRF_ENABLED=False,
        TESTING=True,
    )
    return app


class FormCase(unittest.TestCase):
    """公共装置：请求上下文 + 抹掉唯一性查询（本用例只关心长度）。"""

    def setUp(self):
        self.app = _make_app()
        self.request_context = self.app.test_request_context("/")
        self.request_context.push()
        self.addCleanup(self.request_context.pop)
        # RegisterForm/EditProfileForm/AdminEditProfileForm 会查库判断用户名/邮箱重复，
        # 这里全部短路为「不存在」，让长度校验成为唯一变量。
        for target, name in (
            (forms.User, "get_by_username_ci"),
            (forms.User, "get_by_email"),
        ):
            patcher = mock.patch.object(target, name, return_value=None)
            patcher.start()
            self.addCleanup(patcher.stop)

    # ---- 表单构造 ----
    # 一律用真实 formdata 构造，不用 ``data=``：EditProfileForm / AdminEditProfileForm
    # 的 password 带 ``Optional()``，而 WTForms 的 ``Optional`` 靠 ``field.raw_data``
    # 判空 —— 走 ``data=`` 时 raw_data 为空，Optional 会直接掐断后续校验器，长度校验
    # 根本不执行，于是「7 位密码也能过」的假绿会出现在测试里（实测过）。
    # formdata 是浏览器的真实提交路径，也是唯一能覆盖 Optional + Length 组合的方式。
    @staticmethod
    def formdata(**fields):
        return MultiDict(
            {name: value for name, value in fields.items() if value is not None}
        )

    def register_form(self, password, password2=None):
        return forms.RegisterForm(
            formdata=self.formdata(
                username=VALID_USERNAME,
                email=VALID_EMAIL,
                password=password,
                password2=password if password2 is None else password2,
            )
        )

    def post_form(self, title="正常标题", content="正常内容" * 3):
        return forms.PostForm(formdata=self.formdata(title=title, content=content))

    def edit_profile_form(self, password, password2=None):
        return forms.EditProfileForm(
            formdata=self.formdata(
                username=VALID_USERNAME,
                email=VALID_EMAIL,
                password=password,
                password2=password if password2 is None else password2,
            ),
            original_username=VALID_USERNAME,
            original_email=VALID_EMAIL,
        )

    def admin_edit_profile_form(self, password, password2=None):
        return forms.AdminEditProfileForm(
            formdata=self.formdata(
                username=VALID_USERNAME,
                email=VALID_EMAIL,
                password=password,
                password2=password if password2 is None else password2,
            ),
            original_username=VALID_USERNAME,
            original_email=VALID_EMAIL,
        )

    # ---- 断言 ----
    def errors_of(self, form, field_name):
        return " ".join(form[field_name].errors)

    def assert_rejected(self, form, field_name):
        self.assertFalse(form.validate(), f"{field_name} 越界时必须校验失败")
        message = self.errors_of(form, field_name)
        self.assertTrue(message, f"{field_name} 校验失败但没有任何错误文案")
        return message

    def assert_accepted(self, form, field_name):
        self.assertTrue(
            form.validate(),
            f"{field_name} 边界合法值必须通过，实际错误: {form.errors}",
        )

    def assert_chinese_message(self, message, form_name, field_name):
        """错误文案必须是中文，且不含 WTForms 英文默认短语。"""
        for token in ENGLISH_LEAK_TOKENS:
            self.assertNotIn(
                token,
                message,
                f"{form_name}.{field_name} 的文案泄漏英文框架默认短语 {token!r}: {message!r}",
            )
        self.assertRegex(
            message,
            r"[\u4e00-\u9fff]",
            f"{form_name}.{field_name} 的文案不是中文: {message!r}",
        )


class ContractConstantsTest(FormCase):
    """常量表存在、数值正确、文案由常量拼出。"""

    def test_constants_exist(self):
        missing = [name for name in EXPECTED_CONSTANTS if not hasattr(forms, name)]
        self.assertEqual(
            missing, [], f"forms.py 缺少长度契约常量（单一真源被拆掉了）: {missing}"
        )

    def test_constant_values_match_documented_contract(self):
        actual = {name: getattr(forms, name) for name in EXPECTED_CONSTANTS}
        self.assertEqual(actual, EXPECTED_CONSTANTS)

    def test_message_constants_are_built_from_length_constants(self):
        missing = [name for name in EXPECTED_MESSAGES if not hasattr(forms, name)]
        self.assertEqual(missing, [], f"forms.py 缺少中文文案常量: {missing}")
        actual = {name: getattr(forms, name) for name in EXPECTED_MESSAGES}
        self.assertEqual(actual, EXPECTED_MESSAGES)


class RegisterPasswordLengthTest(FormCase):
    def test_password_7_chars_rejected(self):
        message = self.assert_rejected(self.register_form("a" * 7), "password")
        self.assert_chinese_message(message, "RegisterForm", "password")

    def test_password_8_chars_accepted(self):
        form = self.register_form("a" * 8)
        self.assert_accepted(form, "password")

    def test_password_129_chars_rejected(self):
        message = self.assert_rejected(self.register_form("a" * 129), "password")
        self.assert_chinese_message(message, "RegisterForm", "password")

    def test_password_message_equals_single_source_constant(self):
        message = self.assert_rejected(self.register_form("a" * 7), "password")
        self.assertEqual(message, forms.PASSWORD_LENGTH_MESSAGE)


class PostLengthTest(FormCase):
    def test_title_2_chars_rejected(self):
        message = self.assert_rejected(self.post_form(title="ab"), "title")
        self.assert_chinese_message(message, "PostForm", "title")

    def test_title_3_chars_accepted(self):
        form = self.post_form(title="abc")
        self.assert_accepted(form, "title")

    def test_title_101_chars_rejected(self):
        message = self.assert_rejected(self.post_form(title="b" * 101), "title")
        self.assert_chinese_message(message, "PostForm", "title")

    def test_content_9_chars_rejected(self):
        form = self.post_form(content="c" * 9)
        message = self.assert_rejected(form, "content")
        self.assert_chinese_message(message, "PostForm", "content")

    def test_content_10_chars_accepted(self):
        form = self.post_form(content="c" * 10)
        self.assert_accepted(form, "content")

    def test_content_1001_chars_rejected(self):
        form = self.post_form(content="c" * 1001)
        message = self.assert_rejected(form, "content")
        self.assert_chinese_message(message, "PostForm", "content")

    def test_title_and_content_messages_equal_single_source_constants(self):
        title_form = self.post_form(title="ab")
        title_form.validate()
        self.assertEqual(
            self.errors_of(title_form, "title"), forms.POST_TITLE_LENGTH_MESSAGE
        )
        content_form = self.post_form(content="c" * 9)
        content_form.validate()
        self.assertEqual(
            self.errors_of(content_form, "content"), forms.POST_CONTENT_LENGTH_MESSAGE
        )


class EditProfilePasswordLengthTest(FormCase):
    """EditProfileForm 的 password 是 Optional 的，口径必须与注册页一致。"""

    def test_blank_password_accepted(self):
        self.assert_accepted(self.edit_profile_form(""), "password")

    def test_password_boundaries_follow_same_contract(self):
        for length, should_pass in ((7, False), (8, True), (129, False)):
            with self.subTest(length=length):
                form = self.edit_profile_form("a" * length)
                if should_pass:
                    self.assertTrue(
                        form.validate(), f"EditProfileForm 密码 {length} 字符应通过"
                    )
                else:
                    message = self.assert_rejected(form, "password")
                    self.assert_chinese_message(message, "EditProfileForm", "password")
                    self.assertEqual(message, forms.PASSWORD_LENGTH_MESSAGE)


class AdminEditProfilePasswordLengthTest(FormCase):
    def test_blank_password_accepted(self):
        self.assert_accepted(self.admin_edit_profile_form(""), "password")

    def test_password_boundaries_follow_same_contract(self):
        for length, should_pass in ((7, False), (8, True), (129, False)):
            with self.subTest(length=length):
                form = self.admin_edit_profile_form("a" * length)
                if should_pass:
                    self.assertTrue(
                        form.validate(),
                        f"AdminEditProfileForm 密码 {length} 字符应通过",
                    )
                else:
                    message = self.assert_rejected(form, "password")
                    self.assert_chinese_message(
                        message, "AdminEditProfileForm", "password"
                    )
                    self.assertEqual(message, forms.PASSWORD_LENGTH_MESSAGE)

    def test_same_message_as_register_form(self):
        admin_message = self.assert_rejected(
            self.admin_edit_profile_form("a" * 7), "password"
        )
        self.assertEqual(admin_message, forms.PASSWORD_LENGTH_MESSAGE)


class TemplateLengthWiringTest(unittest.TestCase):
    """模板只能吃注入变量，不得再出现硬编码数字（漂移的温床）。"""

    def read(self, name):
        return (TEMPLATE_DIR / name).read_text(encoding="utf-8")

    def test_register_template_uses_injected_lengths(self):
        source = self.read("register.html")
        self.assertRegex(source, r"minlength=password_min_length")
        self.assertRegex(
            source, r'placeholder="至少 "\s*~\s*password_min_length\s*~\s*" 位"'
        )
        self.assertNotRegex(source, r'minlength="?\d+')
        self.assertNotRegex(source, r'placeholder="至少 \d+ 位"')

    def test_edit_profile_template_uses_injected_lengths(self):
        source = self.read("edit_profile.html")
        self.assertRegex(source, r"minlength=password_min_length")
        self.assertRegex(source, r"至少 \{\{ password_min_length \}\} 位")
        self.assertNotRegex(source, r'minlength="?\d+')
        self.assertNotIn("至少 6 位", source, "旧的硬编码提示（6 位）已回潮")

    def test_create_post_template_uses_injected_lengths(self):
        source = self.read("create_post.html")
        self.assertRegex(source, r"maxlength=post_title_max_length")
        self.assertNotRegex(source, r'maxlength="?\d+')
        # 长文本可由服务端兜底（POST_CONTENT_MAX_LENGTH），但一旦前端加了 maxlength
        # 就必须走变量，不能写死 1000。
        self.assertNotRegex(source, r'maxlength="?1000')

    def test_app_injects_length_contract_into_templates(self):
        source = APP_PY.read_text(encoding="utf-8")
        for key in (
            "password_min_length",
            "post_title_max_length",
            "post_content_max_length",
        ):
            with self.subTest(key=key):
                self.assertIn(f'"{key}":', source, f"app.py 未向模板注入 {key}")
        # app.py 的 import 是多行括号形式，只截 import 块做断言（不要 assertRegex 整个
        # 74KB 源码，失败信息会把整份文件倒进日志）。
        start = source.find("from forms import")
        self.assertNotEqual(start, -1, "app.py 缺少 `from forms import`")
        import_block = source[start : start + 400]
        for name in (
            "PASSWORD_MIN_LENGTH",
            "POST_TITLE_MAX_LENGTH",
            "POST_CONTENT_MAX_LENGTH",
        ):
            with self.subTest(name=name):
                self.assertIn(
                    name,
                    import_block,
                    f"app.py 的 from forms import 块未引入 {name}，模板注入会退回硬编码",
                )


if __name__ == "__main__":
    unittest.main()
