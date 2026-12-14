import re

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    IntegerField,
    PasswordField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import (
    DataRequired,
    Email,
    EqualTo,
    Length,
    NumberRange,
    Optional,
    ValidationError,
)
from wtforms.widgets import HiddenInput

from models import User

RESERVED_USERNAMES = {"admin", "tourist"}

# 长度约束的单一真源：后端校验、模板里的 hint/placeholder/maxlength、错误文案
# 全部取自这里，避免再出现「页面提示 6 位、后端规则 8 位」这类前后端各说一套的漂移。
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
USERNAME_MIN_LENGTH = 3
USERNAME_MAX_LENGTH = 20
POST_TITLE_MIN_LENGTH = 3
POST_TITLE_MAX_LENGTH = 100
POST_CONTENT_MIN_LENGTH = 10
POST_CONTENT_MAX_LENGTH = 1000
COMMENT_MIN_LENGTH = 2
COMMENT_MAX_LENGTH = 500

PASSWORD_LENGTH_MESSAGE = (
    f"密码长度需为 {PASSWORD_MIN_LENGTH}-{PASSWORD_MAX_LENGTH} 个字符"
)
POST_TITLE_LENGTH_MESSAGE = (
    f"标题长度需为 {POST_TITLE_MIN_LENGTH}-{POST_TITLE_MAX_LENGTH} 个字符"
)
POST_CONTENT_LENGTH_MESSAGE = (
    f"内容长度需为 {POST_CONTENT_MIN_LENGTH}-{POST_CONTENT_MAX_LENGTH} 个字符"
)
USERNAME_LENGTH_MESSAGE = (
    f"用户名长度需为 {USERNAME_MIN_LENGTH}-{USERNAME_MAX_LENGTH} 个字符"
)
COMMENT_LENGTH_MESSAGE = (
    f"评论长度需为 {COMMENT_MIN_LENGTH}-{COMMENT_MAX_LENGTH} 个字符"
)


def strip_value(value):
    return value.strip() if isinstance(value, str) else value


def normalize_email(value):
    """归一化邮箱；空值统一返回 None，落库即为 NULL。

    模板把邮箱标为「可选」，空串必须收敛成 NULL：否则唯一索引会把多个
    空串当成重复值，且 ``IS NULL`` 查询也匹配不到。
    """
    if not isinstance(value, str):
        return value
    return value.strip().lower() or None


def validate_available_username(value, original_username=None):
    normalized = (value or "").casefold()
    original_normalized = (original_username or "").casefold()
    if normalized in RESERVED_USERNAMES and normalized != original_normalized:
        raise ValidationError("该用户名为系统保留账号，不能使用")
    existing = User.get_by_username_ci(value)
    if existing is not None and (
        original_username is None or existing.username.casefold() != original_normalized
    ):
        raise ValidationError("该用户名已被使用")


def validate_username_characters(form, field):
    if not re.fullmatch(r"[\w.-]+", field.data or "", flags=re.UNICODE):
        raise ValidationError("用户名只能包含字母、数字、下划线、点或连字符")


class LoginForm(FlaskForm):
    username = StringField(
        "用户名",
        validators=[DataRequired(), Length(min=1, max=20)],
        filters=[strip_value],
    )
    password = PasswordField("密码", validators=[DataRequired(), Length(max=256)])
    remember_me = BooleanField("记住我")
    submit = SubmitField("登录")


class RegisterForm(FlaskForm):
    username = StringField(
        "用户名",
        validators=[
            DataRequired(),
            Length(
                min=USERNAME_MIN_LENGTH,
                max=USERNAME_MAX_LENGTH,
                message=USERNAME_LENGTH_MESSAGE,
            ),
            validate_username_characters,
        ],
        filters=[strip_value],
    )
    email = StringField(
        "电子邮箱",
        validators=[Optional(), Email(), Length(max=254)],
        filters=[normalize_email],
    )
    password = PasswordField(
        "密码",
        validators=[
            DataRequired(),
            Length(
                min=PASSWORD_MIN_LENGTH,
                max=PASSWORD_MAX_LENGTH,
                message=PASSWORD_LENGTH_MESSAGE,
            ),
        ],
    )
    password2 = PasswordField(
        "确认密码",
        validators=[
            DataRequired(),
            EqualTo("password", message="两次输入的密码不一致"),
        ],
    )
    submit = SubmitField("注册")

    def validate_username(self, username):
        validate_available_username(username.data)

    def validate_email(self, email):
        if not email.data:
            return
        user = User.get_by_email(email.data)
        if user is not None:
            raise ValidationError("该邮箱已被注册")


class PostForm(FlaskForm):
    title = StringField(
        "标题",
        validators=[
            DataRequired(),
            Length(
                min=POST_TITLE_MIN_LENGTH,
                max=POST_TITLE_MAX_LENGTH,
                message=POST_TITLE_LENGTH_MESSAGE,
            ),
        ],
        filters=[strip_value],
    )
    content = TextAreaField(
        "内容",
        validators=[
            DataRequired(),
            Length(
                min=POST_CONTENT_MIN_LENGTH,
                max=POST_CONTENT_MAX_LENGTH,
                message=POST_CONTENT_LENGTH_MESSAGE,
            ),
        ],
        filters=[strip_value],
    )
    submit = SubmitField("发布")


class CommentForm(FlaskForm):
    content = TextAreaField(
        "评论",
        validators=[
            DataRequired(),
            Length(
                min=COMMENT_MIN_LENGTH,
                max=COMMENT_MAX_LENGTH,
                message=COMMENT_LENGTH_MESSAGE,
            ),
        ],
        filters=[strip_value],
    )
    parent_id = IntegerField(
        "回复评论ID", validators=[Optional(), NumberRange(min=1)], widget=HiddenInput()
    )
    submit = SubmitField("发表评论")


class EditProfileForm(FlaskForm):
    username = StringField(
        "用户名",
        validators=[
            DataRequired(),
            Length(
                min=USERNAME_MIN_LENGTH,
                max=USERNAME_MAX_LENGTH,
                message=USERNAME_LENGTH_MESSAGE,
            ),
            validate_username_characters,
        ],
        filters=[strip_value],
    )
    email = StringField(
        "电子邮箱",
        validators=[Optional(), Email(), Length(max=254)],
        filters=[normalize_email],
    )
    current_password = PasswordField(
        "当前密码", validators=[Optional(), Length(max=256)]
    )
    password = PasswordField(
        "新密码",
        validators=[
            Optional(),
            Length(
                min=PASSWORD_MIN_LENGTH,
                max=PASSWORD_MAX_LENGTH,
                message=PASSWORD_LENGTH_MESSAGE,
            ),
        ],
    )
    password2 = PasswordField(
        "确认密码", validators=[EqualTo("password", message="两次输入的密码不一致")]
    )
    submit = SubmitField("保存修改")

    def __init__(self, original_username, original_email, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.original_username = original_username
        self.original_email = normalize_email(original_email)

    def validate_username(self, username):
        validate_available_username(username.data, self.original_username)

    def validate_email(self, email):
        if email.data and email.data != self.original_email:
            user = User.get_by_email(email.data)
            if user is not None:
                raise ValidationError("该邮箱已被注册")


class AdminEditProfileForm(FlaskForm):
    username = StringField(
        "用户名",
        validators=[
            DataRequired(),
            Length(
                min=USERNAME_MIN_LENGTH,
                max=USERNAME_MAX_LENGTH,
                message=USERNAME_LENGTH_MESSAGE,
            ),
            validate_username_characters,
        ],
        filters=[strip_value],
    )
    email = StringField(
        "电子邮箱",
        validators=[Optional(), Email(), Length(max=254)],
        filters=[normalize_email],
    )
    password = PasswordField(
        "新密码 (留空则保持不变)",
        validators=[
            Optional(),
            Length(
                min=PASSWORD_MIN_LENGTH,
                max=PASSWORD_MAX_LENGTH,
                message=PASSWORD_LENGTH_MESSAGE,
            ),
        ],
    )
    password2 = PasswordField(
        "确认新密码", validators=[EqualTo("password", message="两次输入的密码不一致")]
    )
    is_admin = BooleanField("管理员权限")
    is_sub_admin = BooleanField("子管理员权限")
    is_banned = BooleanField("封禁用户")
    banned_reason = TextAreaField(
        "封禁原因", validators=[Optional(), Length(max=200)], filters=[strip_value]
    )
    submit = SubmitField("保存修改")

    def __init__(self, original_username, original_email, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.original_username = original_username
        self.original_email = normalize_email(original_email)

    def validate_username(self, username):
        validate_available_username(username.data, self.original_username)

    def validate_email(self, email):
        if email.data and email.data != self.original_email:
            user = User.get_by_email(email.data)
            if user is not None:
                raise ValidationError("该邮箱已被注册")

    def validate_is_admin(self, is_admin):
        if is_admin.data and self.is_sub_admin.data:
            raise ValidationError("用户不能同时是管理员和子管理员")

    def validate_is_banned(self, is_banned):
        if is_banned.data and not strip_value(self.banned_reason.data or ""):
            raise ValidationError("封禁用户时必须填写封禁原因")


class BanUserForm(FlaskForm):
    reason = TextAreaField(
        "封禁原因",
        validators=[DataRequired(), Length(min=5, max=200)],
        filters=[strip_value],
    )
    submit = SubmitField("确认封禁")
