import ipaddress
import os
import sqlite3
import tempfile
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import pytz
from flask import (
    Flask,
    abort,
    current_app,
    flash,
    g,
    has_request_context,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from flask_login import (
    LoginManager,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from flask_wtf.csrf import CSRFError, CSRFProtect
from markupsafe import Markup, escape

import models
from config import Config
from forms import (
    COMMENT_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    POST_CONTENT_MAX_LENGTH,
    POST_TITLE_MAX_LENGTH,
    AdminEditProfileForm,
    BanUserForm,
    CommentForm,
    EditProfileForm,
    LoginForm,
    PostForm,
    RegisterForm,
    normalize_email,
)
from models import (
    ActivityLog,
    Comment,
    LoginAttempt,
    Pagination,
    Post,
    Settings,
    User,
    fetch_all,
    fetch_one,
    get_db_connection,
    init_db,
)
from timeutils import parse_iso_utc


def _unlink_quietly(path):
    """尽力删除临时文件；失败返回 False，不抛异常。"""
    if not path:
        return False
    try:
        os.remove(path)
    except OSError:
        return False
    return True


def _stream_and_unlink(path, chunk_size=64 * 1024):
    """按块流式发送临时文件，迭代器结束或提前关闭时删除它。

    WSGI 服务器只会 close 响应迭代器，不会调用 ``response.close()``，
    因此临时文件清理必须挂在迭代器上（``call_on_close`` 在
    ``direct_passthrough`` 的 ``send_file`` 响应里不会触发）。
    """
    try:
        with open(path, "rb") as handle:
            while True:
                chunk = handle.read(chunk_size)
                if not chunk:
                    return
                yield chunk
    finally:
        _unlink_quietly(path)


def _plain_error_page(code, title, text):
    """生成不依赖 ``url_for`` 的自包含错误页，仅作最后一道兜底。

    正常路径下错误页由 ``_error_response`` 用 ``_error_page_url_for`` 渲染出
    完整版式；这份静态文案只在模板自身出错时接手，因此它不引入任何 URL
    构建依赖，任何 Host 下都能返回带可读 body 的响应。
    """
    safe_code = escape(str(code))
    safe_title = escape(title)
    safe_text = escape(text)
    return (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
        '<meta name="robots" content="noindex">\n'
        f"<title>{safe_code} · {safe_title}</title>\n"
        "</head>\n"
        '<body style="margin:0;padding:3rem 1.5rem;background:#f2f3f5;color:#1f2328;'
        "font-family:system-ui,-apple-system,'Segoe UI',sans-serif;line-height:1.7\">\n"
        f'<h1 style="margin:0 0 .5rem;font-size:1.6rem">{safe_code} · {safe_title}</h1>\n'
        f'<p style="margin:0 0 1.5rem;max-width:38rem">{safe_text}</p>\n'
        '<p style="margin:0"><a href="/" style="color:#0b62d6">回到反馈台账</a></p>\n'
        "</body>\n"
        "</html>\n"
    )


def _error_page_url_for(endpoint, **values):
    """错误页专用的 ``url_for``：没有 ``url_adapter`` 时改用独立 adapter 构建。

    不可信 Host 下 Flask 在构造请求上下文时就把 ``url_adapter`` 置为
    ``None``（``request.routing_exception`` 存着 ``SecurityError``），而
    ``Flask.url_for`` 的请求分支不检查 ``None``，于是模板里任何 ``url_for``
    都抛 ``AttributeError: 'NoneType' object has no attribute 'build'``——
    版式化错误页因此在最需要它的场景永远渲染不出来。

    这里仅在「原生 ``url_for`` 因缺少 url_adapter 失败」时，改用不绑定请求
    Host 的独立 adapter 构建**相对** URL：页面能带样式与可用链接，又不会把
    不可信 Host 拼进任何响应内容。可信 Host 下走原生分支，行为与 ``url_for``
    完全一致（同一张 ``url_map``、同一套规则排序）。
    """
    anchor = values.pop("_anchor", None)
    method = values.pop("_method", None)
    scheme = values.pop("_scheme", None)
    external = values.pop("_external", None)
    try:
        return url_for(
            endpoint,
            _anchor=anchor,
            _method=method,
            _scheme=scheme,
            _external=external,
            **values,
        )
    except (AttributeError, RuntimeError):
        app = current_app
        adapter = app.url_map.bind(
            "localhost",
            script_name=app.config["APPLICATION_ROOT"] or "/",
            url_scheme=scheme or app.config["PREFERRED_URL_SCHEME"] or "http",
        )
        built = adapter.build(
            endpoint,
            values,
            method=method,
            force_external=bool(external),
            url_scheme=scheme,
        )
        return f"{built}#{anchor}" if anchor else built


# 帖子列表视图的过滤条件集中定义：首页与后台审核列表共用同一份 SQL，
# 避免同一段过滤条件在多个分支里各抄一遍（改一处漏一处，且无处对照）。
_POST_VIEWS = {
    "pending": (
        "待审核反馈",
        (
            "SELECT COUNT(*) FROM post WHERE is_tourist_post = 1 "
            "AND is_approved IS NULL AND is_deleted = 0"
        ),
        (
            "SELECT * FROM post WHERE is_tourist_post = 1 "
            "AND is_approved IS NULL AND is_deleted = 0 "
            "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?"
        ),
    ),
    "rejected": (
        "已拒绝反馈",
        (
            "SELECT COUNT(*) FROM post WHERE is_tourist_post = 1 "
            "AND is_approved = 0 AND is_deleted = 0"
        ),
        (
            "SELECT * FROM post WHERE is_tourist_post = 1 "
            "AND is_approved = 0 AND is_deleted = 0 "
            "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?"
        ),
    ),
    "deleted": (
        "已删除反馈",
        ("SELECT COUNT(*) FROM post WHERE is_deleted = 1"),
        (
            "SELECT * FROM post WHERE is_deleted = 1 "
            "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?"
        ),
    ),
}


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    app.config.from_object(config_class)
    CSRFProtect(app)

    def clamp_page(requested_page, total, per_page):
        pages = max(1, (total + per_page - 1) // per_page)
        return min(max(1, requested_page), pages)

    def paginate_posts(count_query, list_query, requested_page):
        """按给定过滤条件返回当前页帖子集合。

        「总数 → 收敛页码 → 取当前页 → 预加载 → 组装分页对象」这套算术在首页
        与后台审核列表里重复了四遍；集中到这里后新增列表视图只提供两条 SQL。
        """
        per_page = app.config["POSTS_PER_PAGE"]
        total = fetch_one(count_query)[0]
        page = clamp_page(requested_page, total, per_page)
        offset = (page - 1) * per_page
        posts = [
            Post._from_row(row) for row in fetch_all(list_query, (per_page, offset))
        ]
        Post.preload(posts)
        return Pagination(page, per_page, total, posts)

    def _first_valid_ip(candidates):
        for candidate in candidates:
            text = str(candidate or "").strip()
            if not text:
                continue
            try:
                ipaddress.ip_address(text)
            except ValueError:
                continue
            return text
        return None

    def client_identifier():
        """限流标识：默认取对端地址；显式信任代理时取 X-Forwarded-For 最右一跳。

        正向代理（如 nginx 的 ``$proxy_add_x_forwarded_for``）会把真实地址追加到
        末尾，左侧内容是客户端可任意伪造的。取首个地址等于让攻击者每次换一个 IP，
        从而绕过登录失败锁定。
        """
        if app.config.get("TRUST_PROXY_HEADERS"):
            forwarded = request.headers.get("X-Forwarded-For", "")
            candidate = _first_valid_ip(reversed(forwarded.split(",")))
            if candidate:
                return candidate
        return request.remote_addr or "unknown"

    def record_activity(**kwargs):
        """Write an audit event without turning a completed action into a 500."""
        try:
            ActivityLog.create_log(**kwargs)
        except sqlite3.Error:
            app.logger.exception(
                "活动日志写入失败: action=%s target=%s:%s",
                kwargs.get("action"),
                kwargs.get("target_type"),
                kwargs.get("target_id"),
            )

    # 添加nl2br过滤器
    @app.template_filter("nl2br")
    def nl2br_filter(s):
        if not s:
            return ""
        return Markup("<br>\n").join(escape(s).splitlines())

    # 添加日期格式化过滤器
    @app.template_filter("format_datetime")
    def format_datetime(value, format="%Y-%m-%d %H:%M:%S"):
        if value is None:
            return ""

        try:
            settings = getattr(g, "settings", {}) if has_request_context() else {}
            timezone_setting = settings.get("timezone", "Asia/Shanghai")
            try:
                target_tz = pytz.timezone(timezone_setting)
            except pytz.UnknownTimeZoneError:
                target_tz = pytz.timezone("Asia/Shanghai")

            # 处理字符串时间：统一走 parse_iso_utc，解析失败回退原始字符串
            if isinstance(value, str):
                parsed = parse_iso_utc(value)
                if parsed is None:
                    return value
                value = parsed

            # 如果没有时区信息，假设是UTC
            if hasattr(value, "tzinfo") and value.tzinfo is None:
                value = value.replace(tzinfo=UTC)

            # 转换到目标时区
            if hasattr(value, "astimezone"):
                value = value.astimezone(target_tz)

            return value.strftime(format)

        except (AttributeError, ValueError, TypeError, ImportError, OverflowError):
            # 如果转换失败，使用原始格式
            try:
                if hasattr(value, "strftime"):
                    return value.strftime(format)
                return str(value)
            except (AttributeError, ValueError):
                return str(value)

    # 初始化数据库
    init_db()

    # 初始化登录管理器
    login_manager = LoginManager(app)
    login_manager.login_view = "login"
    login_manager.login_message = "请先登录以访问此页面"
    login_manager.session_protection = "strong"

    @login_manager.user_loader
    def load_user(session_id):
        try:
            raw = str(session_id)
            if ":" in raw:
                user_id, auth_version = raw.rsplit(":", 1)
                user = User.get_by_id(int(user_id))
                if user is None or user.auth_version != int(auth_version):
                    return None
                return user
            user = User.get_by_id(int(raw))
            if user is None or user.auth_version != 0:
                return None
            return user
        except (TypeError, ValueError):
            return None

    # 每次请求前更新用户最后活跃时间并加载设置
    @app.before_request
    def before_request():
        if request.endpoint in {"static", "healthz"}:
            return None
        # Set a safe fallback before touching SQLite so the 500 handler can
        # still render if settings storage is temporarily unavailable.
        g.settings = {}
        try:
            g.settings = Settings.get_dict()
        except sqlite3.Error:
            app.logger.exception("读取系统设置失败")
            raise
        if current_user.is_authenticated:
            # 如果用户被封禁，强制登出
            if current_user.is_banned and request.endpoint not in ["logout", "static"]:
                flash("您的账号已被封禁，无法继续使用。如有疑问，请联系管理员。")
                logout_user()
                return redirect(url_for("login"))
            if (
                current_user.username == "tourist"
                and g.settings.get("allow_tourist", "true") != "true"
                and request.endpoint != "logout"
            ):
                logout_user()
                flash("管理员已关闭游客访问，请使用注册账号")
                return redirect(url_for("login"))
            try:
                current_user.update_last_seen()
            except sqlite3.Error:
                # last_seen is telemetry, not a reason to fail the user's
                # otherwise valid request when SQLite is briefly busy.
                app.logger.warning("更新用户活跃时间失败", exc_info=True)
        # 检查用户登录状态；未知地址（endpoint 为 None）交给 404 处理，
        # 避免匿名用户把不存在的 URL 误判为“需要登录”。
        if (
            not current_user.is_authenticated
            and request.endpoint is not None
            and request.endpoint
            not in ["login", "register", "static", "logout", "tourist_login"]
            and not request.path.startswith("/static/")
        ):
            flash("请先登录再访问此页面")
            return redirect(url_for("login", next=request.full_path))
        return None

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'",
        )
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store, private"
        return response

    # 添加全局模板变量
    @app.context_processor
    def inject_settings():
        settings = getattr(g, "settings", None)
        if settings is None:
            try:
                settings = Settings.get_dict()
            except sqlite3.Error:
                app.logger.warning("模板设置读取失败，使用安全默认值", exc_info=True)
                settings = {}
        return {
            "platform_name": settings.get("platform_name", "反馈平台"),
            "allow_tourist": settings.get("allow_tourist", "true"),
            "allow_tourist_comment": settings.get("allow_tourist_comment", "true"),
            "max_comment_depth": app.config["MAX_COMMENT_DEPTH"],
            # 长度约束来自 forms.py 的单一真源，模板只负责渲染，不再各自硬编码，
            # 否则前端 maxlength/hint 与后端 Length 校验会悄悄分叉。
            "password_min_length": PASSWORD_MIN_LENGTH,
            "post_title_max_length": POST_TITLE_MAX_LENGTH,
            "post_content_max_length": POST_CONTENT_MAX_LENGTH,
            "comment_max_length": COMMENT_MAX_LENGTH,
        }

    @app.route("/healthz")
    def healthz():
        try:
            conn = get_db_connection()
            try:
                conn.execute("SELECT 1").fetchone()
            finally:
                conn.close()
        except (sqlite3.Error, OSError):
            app.logger.warning("健康检查数据库探测失败", exc_info=True)
            return {"status": "error"}, 503
        return {"status": "ok"}

    # 首页 - 显示所有反馈
    @app.route("/")
    @app.route("/index")
    def index():
        page = request.args.get("page", 1, type=int)
        is_moderator = current_user.is_authenticated and (
            current_user.is_admin or current_user.is_sub_admin
        )
        include_pending = is_moderator and (
            request.args.get("include_pending", "false").lower() == "true"
        )
        include_deleted = (
            is_moderator
            and not include_pending
            and request.args.get("include_deleted", "false").lower() == "true"
        )

        pending_count = 0
        if is_moderator:
            # 导航栏的待审核角标
            pending_count = fetch_one(_POST_VIEWS["pending"][1])[0]

        if include_pending:
            title, count_query, list_query = _POST_VIEWS["pending"]
            posts = paginate_posts(count_query, list_query, page)
        elif include_deleted:
            title, count_query, list_query = _POST_VIEWS["deleted"]
            posts = paginate_posts(count_query, list_query, page)
        else:
            title = "反馈广场"
            posts = Post.get_all(
                page=page,
                per_page=app.config["POSTS_PER_PAGE"],
                include_deleted=include_deleted,
            )

        # 侧栏「全部反馈」的角标是全站可见反馈数，不能复用当前视图的分页总数
        # （待审核/已删除视图下 posts.total 是该视图自己的计数）。
        all_count = fetch_one(
            "SELECT COUNT(*) FROM post WHERE is_deleted = 0 "
            "AND (is_tourist_post = 0 OR is_approved = 1)"
        )[0]

        return render_template(
            "index.html",
            title=title,
            posts=posts,
            all_count=all_count,
            include_deleted=include_deleted,
            include_pending=include_pending,
            pending_count=pending_count,
        )

    # 登录
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("index"))

        # 清除重复的登录提示消息
        messages = session.get("_flashes", [])
        unique_messages = []
        seen_messages = set()
        for category, message in messages:
            if message not in seen_messages:
                unique_messages.append((category, message))
                seen_messages.add(message)
        session["_flashes"] = unique_messages

        form = LoginForm()
        if form.validate_on_submit():
            client_id = client_identifier()
            # key 带用户名：避免同一 NAT 出口下别人的失败次数把无关账号一起锁死。
            attempt_key = f"{client_id}:{(form.username.data or '').strip().lower()}"
            # 同一 IP 再聚合一层：只按用户名计数时，换个用户名就能无限喷洒密码。
            ip_key = f"ip:{client_id}"
            if LoginAttempt.is_blocked(attempt_key) or LoginAttempt.is_blocked(
                ip_key, max_failures=LoginAttempt.MAX_IP_FAILURES
            ):
                app.logger.warning("登录尝试被限流: client=%s", client_id)
                flash("登录失败次数过多，请 15 分钟后再试。")
                return redirect(url_for("login", next=request.args.get("next")))
            user = User.get_by_username_ci(form.username.data)
            if user is None or not user.check_password(form.password.data):
                LoginAttempt.record_failure(attempt_key)
                LoginAttempt.record_failure(ip_key)
                flash("用户名或密码错误")
                return redirect(url_for("login", next=request.args.get("next")))
            if user.is_banned:
                flash("您的账号已被封禁，无法登录。如有疑问，请联系管理员。")
                return redirect(url_for("login", next=request.args.get("next")))
            # 只清用户名维度：IP 维度留给窗口自然过期，否则攻击者用一个已
            # 知晓的合法账号反复登录就能把喷洒计数清零。
            LoginAttempt.clear(attempt_key)
            login_user(user, remember=form.remember_me.data)
            next_page = request.args.get("next")
            parsed_next = urlsplit(next_page or "")
            if (
                not next_page
                or parsed_next.scheme
                or parsed_next.netloc
                or not parsed_next.path.startswith("/")
                or next_page.startswith("//")
                or "\\" in next_page
            ):
                next_page = url_for("index")
            flash(f"欢迎, {user.username}!")
            return redirect(next_page)
        return render_template("login.html", title="登录", form=form)

    # 游客登录
    @app.route("/tourist-login", methods=["POST"])
    def tourist_login():
        # 检查是否允许游客登录
        allow_tourist = g.settings.get("allow_tourist", "true")
        if allow_tourist != "true":
            flash("管理员已禁止游客登录，请使用注册账号")
            return redirect(url_for("login"))

        if current_user.is_authenticated:
            logout_user()  # 先注销当前用户

        # 获取游客账户
        tourist = User.get_by_username("tourist")
        if not tourist:
            # 如果游客账户不存在，创建游客账户
            tourist = User(username="tourist", email="tourist@example.com")
            tourist.set_password(os.urandom(32).hex())
            try:
                tourist.save()
            except sqlite3.IntegrityError:
                tourist = User.get_by_username("tourist")
        if tourist is None:
            app.logger.error("游客账号缺失且无法自动创建")
            flash("游客账户当前不可用，请使用注册账号")
            return redirect(url_for("login"))
        if tourist.is_banned:
            flash("游客账户当前不可用，请注册账号")
            return redirect(url_for("login"))

        login_user(tourist, remember=False)
        flash("您已以游客身份登录")
        return redirect(url_for("index"))

    # 注册
    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("index"))
        form = RegisterForm()
        if form.validate_on_submit():
            user = User(username=form.username.data, email=form.email.data)
            user.set_password(form.password.data)
            try:
                user.save()
            except sqlite3.IntegrityError:
                flash("用户名或邮箱已被使用")
                return redirect(url_for("register"))
            flash("注册成功，现在可以登录了!")
            return redirect(url_for("login"))
        return render_template("register.html", title="注册", form=form)

    # 注销
    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        logout_user()
        flash("已成功注销")
        return redirect(url_for("login"))

    # 用户个人主页
    @app.route("/user/<username>")
    @login_required
    def user_profile(username):
        # Usernames are case-insensitively unique, so profile URLs follow the
        # same rule as login instead of 404-ing on a different letter case.
        user = User.get_by_username_ci(username)
        if not user:
            abort(404)

        # 获取用户所有帖子，管理员可以看到已删除的帖子
        if current_user.is_authenticated and (
            current_user.is_admin or current_user.is_sub_admin
        ):
            user_posts = fetch_all(
                "SELECT * FROM post WHERE user_id = ? ORDER BY is_pinned DESC, created_at DESC",
                (user.id,),
            )
        else:
            user_posts = fetch_all(
                """SELECT * FROM post
                   WHERE user_id = ? AND is_deleted = 0
                     AND (is_tourist_post = 0 OR is_approved = 1)
                   ORDER BY is_pinned DESC, created_at DESC""",
                (user.id,),
            )

        result_posts = [Post._from_row(post) for post in user_posts]
        Post.preload(result_posts)
        # 获取用户所有评论，管理员可以看到已删除的评论
        if current_user.is_authenticated and (
            current_user.is_admin or current_user.is_sub_admin
        ):
            user_comments = fetch_all(
                "SELECT c.*, p.title as post_title FROM comment c JOIN post p ON c.post_id = p.id WHERE c.user_id = ? ORDER BY c.created_at DESC",
                (user.id,),
            )
        else:
            user_comments = fetch_all(
                """SELECT c.*, p.title as post_title FROM comment c
                   JOIN post p ON c.post_id = p.id
                   WHERE c.user_id = ? AND c.is_deleted = 0 AND p.is_deleted = 0
                     AND (p.is_tourist_post = 0 OR p.is_approved = 1)
                   ORDER BY c.created_at DESC""",
                (user.id,),
            )

        result_comments = []
        # 这里的 comment 是 sqlite3.Row：它没有 __contains__，`x in row` 比较的是
        # “值”而不是“列名”（会静默判错），所以必须显式取列名集合；列名在一次
        # 查询内固定，循环外只计算一次。
        comment_columns = set(user_comments[0].keys()) if user_comments else set()
        for comment in user_comments:
            comment_object = Comment(
                id=comment["id"],
                content=comment["content"],
                created_at=comment["created_at"],
                user_id=comment["user_id"],
                post_id=comment["post_id"],
                is_deleted=bool(comment["is_deleted"])
                if "is_deleted" in comment_columns
                else False,
                deleted_at=comment["deleted_at"]
                if "deleted_at" in comment_columns
                else None,
                deleted_by=comment["deleted_by"]
                if "deleted_by" in comment_columns
                else None,
            )
            comment_object._post = Post(
                id=comment["post_id"], title=comment["post_title"]
            )
            result_comments.append(comment_object)

        return render_template(
            "user_profile.html",
            user=user,
            user_posts=result_posts,
            user_comments=result_comments,
        )

    # 编辑个人信息
    @app.route("/edit-profile", methods=["GET", "POST"])
    @login_required
    def edit_profile():
        # 禁止游客修改个人信息
        if current_user.username == "tourist":
            flash("游客账户不能修改个人信息")
            return redirect(url_for("user_profile", username=current_user.username))

        form = EditProfileForm(current_user.username, current_user.email)
        if form.validate_on_submit():
            if (
                current_user.username == "admin"
                and form.username.data != current_user.username
            ):
                flash("系统管理员账号不能更改用户名")
                return redirect(url_for("edit_profile"))
            # 验证当前密码：改密码、改用户名或改邮箱都属于身份变更。
            identity_changed = (
                current_user.username != form.username.data
                or normalize_email(current_user.email) != form.email.data
            )
            requires_password = form.password.data or identity_changed
            if requires_password and not form.current_password.data:
                flash("修改用户名、邮箱或密码前请输入当前密码")
                return redirect(url_for("edit_profile"))
            if form.current_password.data and not current_user.check_password(
                form.current_password.data
            ):
                flash("当前密码不正确")
                return redirect(url_for("edit_profile"))

            # 记录修改内容
            changed_fields = []
            if current_user.username != form.username.data:
                changed_fields.append(
                    f"用户名从 {current_user.username} 修改为 {form.username.data}"
                )

            if current_user.email != form.email.data:
                changed_fields.append(
                    f"邮箱从 {current_user.email} 修改为 {form.email.data}"
                )

            if form.password.data:
                changed_fields.append("修改了密码")

            # 保存修改
            current_user.username = form.username.data
            current_user.email = form.email.data

            # 更新密码
            password_changed = bool(form.password.data)
            if password_changed:
                current_user.set_password(form.password.data)

            try:
                current_user.save()
            except sqlite3.IntegrityError:
                flash("用户名或邮箱已被使用")
                return redirect(url_for("edit_profile"))

            # 记录操作日志
            if changed_fields:
                description = "修改了个人信息: " + ", ".join(changed_fields)
                record_activity(
                    user_id=current_user.id,
                    action="user_edit_profile",
                    target_type="user",
                    target_id=current_user.id,
                    description=description,
                )

            if password_changed:
                logout_user()
                flash("密码已修改，其他已登录会话也已失效，请使用新密码重新登录")
                return redirect(url_for("login"))

            flash("个人信息已更新")
            return redirect(url_for("user_profile", username=current_user.username))
        if request.method == "GET":
            form.username.data = current_user.username
            form.email.data = current_user.email

        return render_template("edit_profile.html", title="编辑个人信息", form=form)

    # 管理员用户管理列表
    @app.route("/admin/users")
    @login_required
    def admin_users():
        if not current_user.is_admin and not current_user.is_sub_admin:
            flash("您没有权限访问此页面")
            return redirect(url_for("index"))

        page = max(1, request.args.get("page", 1, type=int))
        users = User.get_all(page=page, per_page=app.config.get("USERS_PER_PAGE", 10))

        return render_template("admin/users.html", title="用户管理", users=users)

    # 管理员编辑用户
    @app.route("/admin/user/<int:user_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_user(user_id):
        if not current_user.is_admin and not current_user.is_sub_admin:
            flash("您没有权限访问此页面")
            return redirect(url_for("index"))

        user = User.get_by_id(user_id)
        if not user:
            abort(404)

        # 子管理员只能管理普通用户，不能横向管理其他管理账号
        if current_user.is_sub_admin and (user.is_admin or user.is_sub_admin):
            flash("子管理员只能管理普通用户")
            return redirect(url_for("admin_users"))

        form = AdminEditProfileForm(user.username, user.email)
        if form.validate_on_submit():
            # 共享游客账号的封禁开关只有管理员能改：模板对子管理员不渲染该字段，
            # 缺失的复选框会被解析成 False，必须显式保留库里的值，否则子管理员
            # 只改邮箱就会被判成「解封游客」而整单被拒。
            if user.username == "tourist" and not current_user.is_admin:
                form.is_banned.data = user.is_banned
                form.banned_reason.data = user.banned_reason
            if (
                user.username in {"admin", "tourist"}
                and form.username.data != user.username
            ):
                flash("系统账号不能更改用户名")
                return redirect(url_for("edit_user", user_id=user.id))
            if user.username == "tourist" and (
                form.is_admin.data or form.is_sub_admin.data
            ):
                flash("游客账号不能被授予管理权限")
                return redirect(url_for("edit_user", user_id=user.id))
            # tourist 是全站共享账号，封禁/解封它等于开关游客访问，只有管理员能动。
            # 这里必须比较「状态是否变化」：只看目标值会漏掉「取消勾选 = 解封」，
            # 子管理员可通过本表单绕过 /unban 的守卫。
            if (
                user.username == "tourist"
                and user.is_banned != form.is_banned.data
                and not current_user.is_admin
            ):
                flash("共享的游客账号只能由管理员封禁或解封，否则等于开关游客访问")
                return redirect(url_for("edit_user", user_id=user.id))
            # 重置密码等于接管账号，只有管理员可以执行。
            if form.password.data and not current_user.is_admin:
                flash("只有管理员可以重置用户密码")
                return redirect(url_for("edit_user", user_id=user.id))
            if user.username == "admin" and (
                not form.is_admin.data or form.is_sub_admin.data or form.is_banned.data
            ):
                flash("系统管理员账号不能被降权、改为子管理员或封禁")
                return redirect(url_for("edit_user", user_id=user.id))
            if user.id == current_user.id and form.is_banned.data:
                flash("您不能封禁自己的账户")
                return redirect(url_for("edit_user", user_id=user.id))
            if (
                user.id == current_user.id
                and current_user.is_admin
                and not form.is_admin.data
            ):
                flash("您不能取消自己的管理员权限")
                return redirect(url_for("edit_user", user_id=user.id))

            # 记录修改内容
            changed_fields = []
            if user.username != form.username.data:
                changed_fields.append(
                    f"用户名从 {user.username} 修改为 {form.username.data}"
                )

            if user.email != form.email.data:
                changed_fields.append(f"邮箱从 {user.email} 修改为 {form.email.data}")

            # 只有管理员可以更改用户角色
            if current_user.is_admin:
                if user.is_admin != form.is_admin.data:
                    changed_fields.append(
                        f"管理员权限: {'授予' if form.is_admin.data else '取消'}"
                    )

                if user.is_sub_admin != form.is_sub_admin.data:
                    changed_fields.append(
                        f"子管理员权限: {'授予' if form.is_sub_admin.data else '取消'}"
                    )

            if user.is_banned != form.is_banned.data:
                changed_fields.append(
                    f"封禁状态: {'封禁' if form.is_banned.data else '解除封禁'}"
                )

            if form.password.data:
                changed_fields.append("修改了密码")

            # 保存修改
            user.username = form.username.data
            user.email = form.email.data

            # 只有管理员可以更改用户角色
            if current_user.is_admin:
                user.is_admin = form.is_admin.data
                user.is_sub_admin = form.is_sub_admin.data

            user.is_banned = form.is_banned.data
            user.banned_reason = (
                form.banned_reason.data if form.is_banned.data else None
            )

            # 更新密码
            password_changed = bool(form.password.data)
            if password_changed:
                user.set_password(form.password.data)

            try:
                user.save()
            except sqlite3.IntegrityError:
                flash("用户名或邮箱已被使用")
                return redirect(url_for("edit_user", user_id=user.id))

            # 记录操作日志
            if changed_fields:
                description = f"修改了用户 {user.username} 的信息: " + ", ".join(
                    changed_fields
                )
                record_activity(
                    user_id=current_user.id,
                    action="admin_edit_user",
                    target_type="user",
                    target_id=user.id,
                    description=description,
                )

            if password_changed and user.id == current_user.id:
                logout_user()
                flash("密码已修改，请使用新密码重新登录")
                return redirect(url_for("login"))

            flash(f"用户 {user.username} 信息已更新")
            return redirect(url_for("user_profile", username=user.username))
        if request.method == "GET":
            form.username.data = user.username
            form.email.data = user.email
            form.is_admin.data = user.is_admin
            form.is_sub_admin.data = user.is_sub_admin
            form.is_banned.data = user.is_banned
            form.banned_reason.data = user.banned_reason

        return render_template(
            "admin/edit_user.html", title="编辑用户", form=form, user=user
        )

    # 封禁用户
    @app.route("/admin/user/<int:user_id>/ban", methods=["GET", "POST"])
    @login_required
    def ban_user(user_id):
        if not current_user.is_admin and not current_user.is_sub_admin:
            flash("您没有权限访问此页面")
            return redirect(url_for("index"))

        user = User.get_by_id(user_id)
        if not user:
            abort(404)

        # 子管理员只能管理普通用户，不能封禁其他管理账号
        if current_user.is_sub_admin and (user.is_admin or user.is_sub_admin):
            flash("子管理员只能管理普通用户")
            return redirect(url_for("admin_users"))

        if user.username == "admin":
            flash("系统管理员账号不能被封禁")
            return redirect(url_for("admin_users"))
        # tourist 是全站共享账号，封禁它等于关闭游客访问，只有管理员能动。
        if user.username == "tourist" and not current_user.is_admin:
            flash("共享的游客账号只能由管理员封禁，否则等于关闭游客访问")
            return redirect(url_for("admin_users"))
        # 不能封禁自己
        if user.id == current_user.id:
            flash("您不能封禁自己的账户")
            return redirect(url_for("admin_users"))
        if user.is_banned:
            flash(f"用户 {user.username} 已经处于封禁状态")
            return redirect(url_for("user_profile", username=user.username))

        form = BanUserForm()
        if form.validate_on_submit():
            reason = form.reason.data
            user.ban(reason=reason)

            # 记录操作日志
            record_activity(
                user_id=current_user.id,
                action="user_ban",
                target_type="user",
                target_id=user.id,
                description=f"封禁了用户: {user.username}, 原因: {reason}",
            )

            flash(f"用户 {user.username} 已被封禁")
            return redirect(url_for("admin_users"))

        return render_template(
            "admin/ban_user.html", title="封禁用户", form=form, user=user
        )

    # 解除封禁用户
    @app.route("/admin/user/<int:user_id>/unban", methods=["POST"])
    @login_required
    def unban_user(user_id):
        if not current_user.is_admin and not current_user.is_sub_admin:
            flash("您没有权限访问此页面")
            return redirect(url_for("index"))

        user = User.get_by_id(user_id)
        if not user:
            abort(404)
        if current_user.is_sub_admin and (user.is_admin or user.is_sub_admin):
            abort(403)
        # tourist 是全站共享账号，解封等于重新开放游客访问，只有管理员能动。
        if user.username == "tourist" and not current_user.is_admin:
            flash("共享的游客账号只能由管理员解除封禁")
            return redirect(url_for("admin_users"))
        if not user.is_banned:
            flash(f"用户 {user.username} 当前未被封禁")
            return redirect(url_for("user_profile", username=user.username))

        user.unban()

        # 记录操作日志
        record_activity(
            user_id=current_user.id,
            action="user_unban",
            target_type="user",
            target_id=user.id,
            description=f"解除了用户: {user.username} 的封禁",
        )

        flash(f"用户 {user.username} 的封禁已解除")
        return redirect(url_for("user_profile", username=user.username))

    # 提升为子管理员
    @app.route("/admin/user/<int:user_id>/promote/<role>", methods=["POST"])
    @login_required
    def promote_user(user_id, role):
        if not current_user.is_admin:
            flash("只有管理员可以更改用户角色")
            return redirect(url_for("index"))

        user = User.get_by_id(user_id)
        if not user:
            abort(404)
        if user.username == "tourist":
            flash("游客账号不能被授予管理权限")
            return redirect(url_for("user_profile", username=user.username))

        if role not in {"admin", "sub_admin"}:
            abort(404)

        if role == "admin":
            if user.is_admin:
                flash(f"用户 {user.username} 已经是管理员")
                return redirect(url_for("user_profile", username=user.username))
            user.promote_to_admin()

            # 记录操作日志
            record_activity(
                user_id=current_user.id,
                action="user_promote_admin",
                target_type="user",
                target_id=user.id,
                description=f"将用户: {user.username} 提升为管理员",
            )

            flash(f"用户 {user.username} 已被提升为管理员")
        elif role == "sub_admin":
            if user.is_admin:
                flash("管理员不能直接设置为子管理员，请先取消管理员权限")
                return redirect(url_for("user_profile", username=user.username))
            if user.is_sub_admin:
                flash(f"用户 {user.username} 已经是子管理员")
                return redirect(url_for("user_profile", username=user.username))
            user.promote_to_sub_admin()

            # 记录操作日志
            record_activity(
                user_id=current_user.id,
                action="user_promote_sub_admin",
                target_type="user",
                target_id=user.id,
                description=f"将用户: {user.username} 提升为子管理员",
            )

            flash(f"用户 {user.username} 已被提升为子管理员")

        return redirect(url_for("user_profile", username=user.username))

    # 取消管理员/子管理员角色
    @app.route("/admin/user/<int:user_id>/demote", methods=["POST"])
    @login_required
    def demote_user(user_id):
        if not current_user.is_admin:
            flash("只有管理员可以更改用户角色")
            return redirect(url_for("index"))

        user = User.get_by_id(user_id)
        if not user:
            abort(404)
        if user.username == "admin":
            flash("系统管理员账号不能被降权")
            return redirect(url_for("user_profile", username=user.username))
        if user.id == current_user.id:
            flash("您不能取消自己的管理员权限")
            return redirect(url_for("user_profile", username=user.username))

        if user.is_admin:
            user.demote_from_admin()

            # 记录操作日志
            record_activity(
                user_id=current_user.id,
                action="user_demote_admin",
                target_type="user",
                target_id=user.id,
                description=f"取消了用户: {user.username} 的管理员权限",
            )

            flash(f"用户 {user.username} 已被取消管理员权限")
        elif user.is_sub_admin:
            user.demote_from_sub_admin()

            # 记录操作日志
            record_activity(
                user_id=current_user.id,
                action="user_demote_sub_admin",
                target_type="user",
                target_id=user.id,
                description=f"取消了用户: {user.username} 的子管理员权限",
            )

            flash(f"用户 {user.username} 已被取消子管理员权限")
        else:
            flash(f"用户 {user.username} 当前没有管理员权限")

        return redirect(url_for("user_profile", username=user.username))

    # 创建新反馈
    @app.route("/create", methods=["GET", "POST"])
    @login_required
    def create_post():
        # 检查游客是否可以发帖
        if current_user.username == "tourist":
            allow_tourist = g.settings.get("allow_tourist", "true")
            if allow_tourist != "true":
                flash("管理员已禁止游客发帖，请使用注册账号")
                return redirect(url_for("index"))

        form = PostForm()
        if form.validate_on_submit():
            # 判断是否为游客发布
            is_tourist = current_user.username == "tourist"

            post = Post(
                title=form.title.data,
                content=form.content.data,
                user_id=current_user.id,
                is_tourist_post=is_tourist,
                is_approved=None if is_tourist else True,  # 游客帖子默认未审核状态
            )
            post.save()

            # 记录操作日志
            record_activity(
                user_id=current_user.id,
                action="post_create",
                target_type="post",
                target_id=post.id,
                description=f"发布了新反馈: {post.title}",
            )

            if is_tourist:
                flash("反馈已提交，等待管理员审核")
            else:
                flash("反馈已发布")

            return redirect(url_for("index"))
        return render_template("create_post.html", title="发布反馈", form=form)

    # 查看反馈
    @app.route("/post/<int:id>", methods=["GET", "POST"])
    @login_required
    def post(id):
        post_data = Post.get_by_id(id)
        if not post_data:
            abort(404)

        is_moderator = current_user.is_admin or current_user.is_sub_admin
        if (
            post_data.is_deleted
            and not is_moderator
            and (post_data.is_tourist_post or current_user.id != post_data.user_id)
        ):
            abort(404)
        # 待审核/已拒绝的游客反馈仅审核人员可见。游客用的是共享账号，任何
        # 游客会话的 id 都等于 post_data.user_id，用「作者本人」放行等于对所有
        # 游客开放，因此这里不再比对作者。
        if (
            post_data.is_tourist_post
            and post_data.is_approved is not True
            and not is_moderator
        ):
            abort(404)

        # 获取所有根评论（非回复的评论）
        # 保留删除占位，避免父评论删除后整条回复链消失。
        root_comments = Comment.get_comments_by_post_id(
            id,
            include_deleted=True,
            max_depth=app.config["MAX_COMMENT_DEPTH"],
        )

        # 获取所有已采纳的评论
        accepted_comments = Comment.get_all_accepted_comments_by_post_id(id)
        has_accepted_comment = any(comment.is_accepted for comment in accepted_comments)

        form = CommentForm()
        if form.validate_on_submit():
            if not current_user.is_authenticated:
                flash("请先登录再发表评论")
                return redirect(url_for("login", next=request.url))

            # 检查游客是否可以评论
            if current_user.username == "tourist":
                allow_tourist = g.settings.get("allow_tourist", "true")
                allow_tourist_comment = g.settings.get("allow_tourist_comment", "true")

                if allow_tourist != "true":
                    flash("管理员已禁止游客评论，请使用注册账号")
                    return redirect(url_for("post", id=id))

                if allow_tourist_comment != "true":
                    flash("管理员已禁止游客评论，请使用注册账号")
                    return redirect(url_for("post", id=id))

            if post_data.is_deleted:
                flash("该帖子已被删除，无法评论")
                return redirect(url_for("post", id=id))

            content = form.content.data
            parent_id = form.parent_id.data if form.parent_id.data else None

            if not content:
                flash("评论内容不能为空", "error")
                return redirect(url_for("post", id=id))

            # 检查父评论是否存在
            parent_comment = None
            if parent_id:
                parent_comment = Comment.get_by_id(parent_id)
                if (
                    not parent_comment
                    or parent_comment.post_id != post_data.id
                    or parent_comment.is_deleted
                ):
                    flash("回复的评论不存在", "error")
                    return redirect(url_for("post", id=id))
                if Comment.get_depth(parent_id) >= app.config["MAX_COMMENT_DEPTH"]:
                    flash("回复层级已达上限", "error")
                    return redirect(url_for("post", id=id))

            # 创建评论
            comment = Comment(
                content=content,
                user_id=current_user.id,
                post_id=post_data.id,
                parent_id=parent_id,
            )
            try:
                comment.save()
            except (ValueError, sqlite3.IntegrityError):
                flash("评论发布条件已发生变化，请刷新页面后重试", "error")
                return redirect(url_for("post", id=id))

            # 记录活动日志：复用校验阶段取到的父评论对象，既省一次查询，
            # 也避免父评论/父评论作者在并发删除后二次查询拿到 None 再解引用。
            log_description = "发表了评论"
            if parent_comment is not None:
                parent_author = parent_comment.user
                author_name = (
                    parent_author.username if parent_author is not None else "未知用户"
                )
                log_description = f"回复了 {author_name} 的评论"

            record_activity(
                user_id=current_user.id,
                action="create_comment",
                target_type="comment",
                target_id=comment.id,
                description=f"{current_user.username} {log_description}",
            )

            flash("评论已发布", "success")
            return redirect(url_for("post", id=id))

        return render_template(
            "post.html",
            post=post_data,
            root_comments=root_comments,
            accepted_comments=accepted_comments,
            form=form,
            has_accepted_comment=has_accepted_comment,
        )

    # 删除反馈
    @app.route("/post/<int:post_id>/delete", methods=["POST"])
    @login_required
    def delete_post(post_id):
        post = Post.get_by_id(post_id)
        if not post:
            abort(404)

        # 禁止游客删除反馈，即使是自己发布的
        if (
            current_user.username == "tourist"
            and not current_user.is_admin
            and not current_user.is_sub_admin
        ):
            flash("游客账户不能删除反馈")
            return redirect(url_for("post", id=post_id))

        # 只有管理员或自己发布的内容可以删除
        if (
            not current_user.is_admin
            and not current_user.is_sub_admin
            and current_user.id != post.user_id
        ):
            abort(403)

        if post.is_deleted:
            flash("该反馈已经被删除")
            return redirect(url_for("post", id=post_id))
        post.soft_delete(current_user.id)

        # 记录操作日志
        record_activity(
            user_id=current_user.id,
            action="post_delete",
            target_type="post",
            target_id=post.id,
            description=f"删除了反馈: {post.title}",
        )

        flash("反馈已删除")
        return redirect(url_for("index"))

    # 置顶反馈
    @app.route("/post/<int:post_id>/pin", methods=["POST"])
    @login_required
    def pin_post(post_id):
        # 只有管理员可以置顶反馈
        if not current_user.is_admin and not current_user.is_sub_admin:
            abort(403)

        post = Post.get_by_id(post_id)
        if not post:
            abort(404)

        if post.is_deleted:
            flash("已删除的反馈不能置顶，请先恢复")
            return redirect(url_for("post", id=post_id))
        if post.is_tourist_post and post.is_approved is not True:
            flash("待审核或已拒绝的游客反馈不能置顶")
            return redirect(url_for("post", id=post_id))
        if post.is_pinned:
            flash("该反馈已经置顶")
            return redirect(url_for("post", id=post_id))

        try:
            post.pin()
        except sqlite3.IntegrityError:
            # 页面打开后帖子被删除/拒绝：触发器拒绝置顶，给出可读提示而不是 500
            flash("该反馈状态已变化，请刷新后重试")
            return redirect(url_for("post", id=post_id))

        # 记录操作日志
        record_activity(
            user_id=current_user.id,
            action="post_pin",
            target_type="post",
            target_id=post.id,
            description=f"置顶了反馈: {post.title}",
        )

        flash("反馈已置顶")
        return redirect(url_for("post", id=post_id))

    # 取消置顶反馈
    @app.route("/post/<int:post_id>/unpin", methods=["POST"])
    @login_required
    def unpin_post(post_id):
        # 只有管理员可以取消置顶反馈
        if not current_user.is_admin and not current_user.is_sub_admin:
            abort(403)

        post = Post.get_by_id(post_id)
        if not post:
            abort(404)
        if not post.is_pinned:
            flash("该反馈当前未置顶")
            return redirect(url_for("post", id=post_id))

        post.unpin()

        # 记录操作日志
        record_activity(
            user_id=current_user.id,
            action="post_unpin",
            target_type="post",
            target_id=post.id,
            description=f"取消置顶反馈: {post.title}",
        )

        flash("已取消置顶")
        return redirect(url_for("post", id=post_id))

    # 恢复已删除的反馈
    @app.route("/post/<int:post_id>/restore", methods=["POST"])
    @login_required
    def restore_post(post_id):
        if not current_user.is_admin and not current_user.is_sub_admin:
            flash("只有管理员可以恢复已删除的反馈")
            return redirect(url_for("index"))

        post = Post.get_by_id(post_id)
        if not post:
            abort(404)

        if not post.is_deleted:
            flash("该反馈未被删除")
            return redirect(url_for("post", id=post.id))

        post.restore()

        # 记录操作日志
        record_activity(
            user_id=current_user.id,
            action="post_restore",
            target_type="post",
            target_id=post.id,
            description=f"恢复了反馈: {post.title}",
        )

        flash("反馈已恢复")
        return redirect(url_for("post", id=post.id))

    # 删除评论（软删除）
    @app.route("/comment/<int:id>/delete", methods=["POST"])
    @login_required
    def delete_comment(id):
        comment = Comment.get_by_id(id)
        if not comment:
            abort(404)

        # 禁止游客删除评论，即使是自己发布的
        if (
            current_user.username == "tourist"
            and not current_user.is_admin
            and not current_user.is_sub_admin
        ):
            flash("游客账户不能删除评论")
            return redirect(url_for("post", id=comment.post_id))

        # 检查权限：只有发布者、管理员和子管理员可以删除
        if (
            comment.user_id != current_user.id
            and not current_user.is_admin
            and not current_user.is_sub_admin
        ):
            flash("您没有权限删除此评论")
            return redirect(url_for("post", id=comment.post_id))
        if comment.is_deleted:
            flash("该评论已经被删除")
            return redirect(url_for("post", id=comment.post_id))

        comment.soft_delete(current_user.id)

        # 记录操作日志
        record_activity(
            user_id=current_user.id,
            action="comment_delete",
            target_type="comment",
            target_id=comment.id,
            description=f"删除了评论: {comment.content[:30]}...",
        )

        flash("评论已删除")
        return redirect(url_for("post", id=comment.post_id))

    # 恢复已删除的评论
    @app.route("/comment/<int:id>/restore", methods=["POST"])
    @login_required
    def restore_comment(id):
        if not current_user.is_admin and not current_user.is_sub_admin:
            flash("只有管理员可以恢复已删除的评论")
            return redirect(url_for("index"))

        comment = Comment.get_by_id(id)
        if not comment:
            abort(404)

        if not comment.is_deleted:
            flash("该评论未被删除")
            return redirect(url_for("post", id=comment.post_id))

        comment.restore()

        # 记录操作日志
        record_activity(
            user_id=current_user.id,
            action="comment_restore",
            target_type="comment",
            target_id=comment.id,
            description=f"恢复了评论: {comment.content[:30]}...",
        )

        flash("评论已恢复")
        return redirect(url_for("post", id=comment.post_id))

    # 采纳评论
    @app.route("/comment/<int:id>/accept", methods=["POST"])
    @login_required
    def accept_comment(id):
        """采纳评论"""
        # 游客不能采纳评论
        if current_user.username == "tourist":
            flash("游客用户无法采纳评论", "error")
            return redirect(url_for("index"))

        # 获取评论
        comment = Comment.get_by_id(id)
        if not comment:
            flash("评论不存在", "error")
            return redirect(url_for("index"))

        # 如果评论已删除，不能采纳
        if comment.is_deleted:
            flash("已删除的评论不能被采纳", "error")
            return redirect(url_for("post", id=comment.post_id))

        # 获取评论所属帖子
        post = Post.get_by_id(comment.post_id)
        if not post:
            flash("帖子不存在", "error")
            return redirect(url_for("index"))

        if post.is_deleted:
            flash("已删除帖子的评论不能被采纳", "error")
            return redirect(url_for("post", id=post.id))
        if post.is_tourist_post and post.is_approved is not True:
            flash("游客反馈通过审核后才能采纳评论", "error")
            return redirect(url_for("post", id=post.id))
        if comment.is_accepted:
            flash("该评论已经被采纳")
            return redirect(url_for("post", id=post.id))

        can_moderate = current_user.is_admin or current_user.is_sub_admin
        if not can_moderate and current_user.id != post.user_id:
            abort(403)

        # 管理员可以采纳自己的评论，普通帖子作者不能采纳自己的评论
        if current_user.id != comment.user_id or can_moderate:
            # 采纳评论。模型层再次验证帖子状态，防止审核/删除并发竞态。
            try:
                comment.accept(current_user.id)
            except (ValueError, sqlite3.IntegrityError):
                flash("当前状态下无法采纳该评论，请刷新后重试", "error")
                return redirect(url_for("post", id=post.id))

            # 记录活动日志
            record_activity(
                user_id=current_user.id,
                action="accept_comment",
                target_type="comment",
                target_id=comment.id,
                description=f"{current_user.username} 采纳了 {comment.user.username} 的评论",
            )

            flash("已采纳评论", "success")
        else:
            flash("您不能采纳自己的评论", "error")

        return redirect(url_for("post", id=post.id))

    # 取消采纳评论
    @app.route("/comment/<int:id>/cancel-accept", methods=["POST"])
    @login_required
    def cancel_accept_comment(id):
        # 获取评论
        comment = Comment.get_by_id(id)
        if not comment:
            abort(404)

        # 检查评论是否已被采纳
        if not comment.is_accepted:
            flash("该评论未被采纳")
            return redirect(url_for("post", id=comment.post_id))

        # 获取帖子
        post = Post.get_by_id(comment.post_id)
        if not post:
            abort(404)

        # 游客不能取消采纳
        if current_user.username == "tourist":
            flash("游客账户不能取消采纳评论")
            return redirect(url_for("post", id=post.id))

        # 权限检查：
        # 1. 如果是管理员，可以取消采纳任何评论
        # 2. 如果是帖子作者，可以取消采纳任何评论
        if (
            current_user.is_admin
            or current_user.is_sub_admin
            or current_user.id == post.user_id
        ):
            # 有权取消采纳
            pass
        else:
            # 其他用户无权取消采纳
            flash("只有帖子作者或管理员可以取消采纳")
            return redirect(url_for("post", id=post.id))

        # 取消采纳
        comment.cancel_accept()

        # 记录操作日志
        record_activity(
            user_id=current_user.id,
            action="comment_cancel_accept",
            target_type="comment",
            target_id=comment.id,
            description=f"取消采纳评论: {comment.content[:30]}...",
        )

        flash("已取消采纳评论")
        return redirect(url_for("post", id=post.id))

    # 审核通过游客帖子
    @app.route("/post/<int:post_id>/approve", methods=["POST"])
    @login_required
    def approve_post(post_id):
        # 只有管理员可以审核帖子
        if not current_user.is_admin and not current_user.is_sub_admin:
            abort(403)

        post = Post.get_by_id(post_id)
        if not post:
            abort(404)

        if not post.is_tourist_post:
            flash("只有游客发布的帖子需要审核")
            return redirect(url_for("post", id=post_id))
        if post.is_deleted:
            flash("已删除的帖子不能通过审核，请先恢复")
            return redirect(url_for("admin_pending_posts", show_deleted=1))
        if post.is_approved is True:
            flash("该帖子已经审核通过")
            return redirect(url_for("post", id=post_id))

        try:
            post.approve()
        except (ValueError, sqlite3.IntegrityError):
            # 页面打开后帖子被删除/状态已变：给出可读提示而不是 500
            flash("该反馈状态已变化，请刷新后重试")
            return redirect(url_for("post", id=post_id))

        # 记录操作日志
        record_activity(
            user_id=current_user.id,
            action="post_approve",
            target_type="post",
            target_id=post.id,
            description=f"审核通过反馈: {post.title}",
        )

        flash("帖子已审核通过")
        return redirect(url_for("post", id=post_id))

    # 拒绝游客帖子
    @app.route("/post/<int:post_id>/reject", methods=["POST"])
    @login_required
    def reject_post(post_id):
        # 只有管理员可以拒绝帖子
        if not current_user.is_admin and not current_user.is_sub_admin:
            abort(403)

        post = Post.get_by_id(post_id)
        if not post:
            abort(404)

        if not post.is_tourist_post:
            flash("只有游客发布的帖子需要审核")
            return redirect(url_for("post", id=post_id))
        if post.is_deleted:
            flash("已删除的帖子不能执行审核操作")
            return redirect(url_for("admin_pending_posts", show_deleted=1))
        if post.is_approved is False:
            flash("该帖子已经被拒绝")
            return redirect(url_for("post", id=post_id))

        try:
            post.reject()
        except (ValueError, sqlite3.IntegrityError):
            # 页面打开后帖子被删除/状态已变：给出可读提示而不是 500
            flash("该反馈状态已变化，请刷新后重试")
            return redirect(url_for("post", id=post_id))

        # 记录操作日志
        record_activity(
            user_id=current_user.id,
            action="post_reject",
            target_type="post",
            target_id=post.id,
            description=f"拒绝了反馈: {post.title}",
        )

        flash("已拒绝该帖子")
        return redirect(url_for("post", id=post_id))

    # 管理员 - 待审核帖子列表
    @app.route("/admin/pending-posts")
    @login_required
    def admin_pending_posts():
        if not current_user.is_admin and not current_user.is_sub_admin:
            flash("您没有权限访问此页面")
            return redirect(url_for("index"))

        page = request.args.get("page", 1, type=int)
        show_deleted = request.args.get("show_deleted", 0, type=int)
        view = request.args.get("status", "deleted" if show_deleted else "pending")
        if view not in _POST_VIEWS:
            abort(400)

        title, count_query, list_query = _POST_VIEWS[view]
        posts = paginate_posts(count_query, list_query, page)
        return render_template(
            "admin/pending_posts.html",
            title=title,
            posts=posts,
            show_deleted=view == "deleted",
            view=view,
        )

    # 管理员控制台
    @app.route("/admin/dashboard")
    @login_required
    def admin_dashboard():
        if not current_user.is_admin and not current_user.is_sub_admin:
            flash("您没有访问管理员面板的权限")
            return redirect(url_for("index"))

        # 按平台时区统计当天新增数据。
        timezone_name = g.settings.get("timezone", "Asia/Shanghai")
        try:
            target_timezone = pytz.timezone(timezone_name)
        except pytz.UnknownTimeZoneError:
            target_timezone = pytz.timezone("Asia/Shanghai")
        local_date = datetime.now(UTC).astimezone(target_timezone).date()
        next_date = local_date + timedelta(days=1)
        start_utc = (
            target_timezone.localize(
                datetime.combine(local_date, datetime.min.time()), is_dst=False
            )
            .astimezone(UTC)
            .strftime("%Y-%m-%d %H:%M:%S")
        )
        end_utc = (
            target_timezone.localize(
                datetime.combine(next_date, datetime.min.time()), is_dst=False
            )
            .astimezone(UTC)
            .strftime("%Y-%m-%d %H:%M:%S")
        )

        # 仪表盘统计在一个连接中完成，并确保异常分支也会释放连接。
        conn = get_db_connection()
        try:
            user_stats = conn.execute(
                """SELECT
                       COUNT(*) AS user_count,
                       SUM(CASE WHEN is_admin = 1 THEN 1 ELSE 0 END) AS admin_count,
                       SUM(CASE WHEN is_sub_admin = 1 THEN 1 ELSE 0 END) AS sub_admin_count,
                       SUM(CASE WHEN is_admin = 0 AND is_sub_admin = 0 THEN 1 ELSE 0 END) AS regular_user_count,
                       SUM(CASE WHEN created_at >= ? AND created_at < ? THEN 1 ELSE 0 END) AS today_new_users
                   FROM user""",
                (start_utc, end_utc),
            ).fetchone()
            post_stats = conn.execute(
                """SELECT
                       COUNT(*) AS post_count,
                       SUM(CASE WHEN is_tourist_post = 1 AND is_approved IS NULL AND is_deleted = 0 THEN 1 ELSE 0 END) AS pending_count,
                       SUM(CASE WHEN is_deleted = 1 THEN 1 ELSE 0 END) AS deleted_count,
                       SUM(CASE WHEN is_pinned = 1 THEN 1 ELSE 0 END) AS pinned_count,
                       SUM(CASE WHEN created_at >= ? AND created_at < ? THEN 1 ELSE 0 END) AS today_new_posts
                   FROM post""",
                (start_utc, end_utc),
            ).fetchone()
        finally:
            conn.close()

        user_count = user_stats["user_count"] or 0
        admin_count = user_stats["admin_count"] or 0
        sub_admin_count = user_stats["sub_admin_count"] or 0
        regular_user_count = user_stats["regular_user_count"] or 0
        today_new_users = user_stats["today_new_users"] or 0
        post_count = post_stats["post_count"] or 0
        pending_count = post_stats["pending_count"] or 0
        deleted_count = post_stats["deleted_count"] or 0
        pinned_count = post_stats["pinned_count"] or 0
        today_new_posts = post_stats["today_new_posts"] or 0
        pending_percent = (
            round((pending_count / post_count) * 100) if post_count > 0 else 0
        )

        # 获取活动日志
        recent_activities = ActivityLog.get_recent_logs(10)

        platform_name = g.settings.get("platform_name", "反馈平台")
        allow_tourist = g.settings.get("allow_tourist", "true")
        allow_tourist_comment = g.settings.get("allow_tourist_comment", "true")

        return render_template(
            "admin/dashboard.html",
            title="管理员面板",
            user_count=user_count,
            admin_count=admin_count,
            sub_admin_count=sub_admin_count,
            regular_user_count=regular_user_count,
            today_new_users=today_new_users,
            post_count=post_count,
            pending_count=pending_count,
            deleted_count=deleted_count,
            pinned_count=pinned_count,
            today_new_posts=today_new_posts,
            pending_percent=pending_percent,
            recent_activities=recent_activities,
            platform_name=platform_name,
            allow_tourist=allow_tourist,
            allow_tourist_comment=allow_tourist_comment,
        )

    # 系统设置
    @app.route("/admin/settings", methods=["GET", "POST"])
    @login_required
    def admin_settings():
        if not current_user.is_admin:
            flash("只有管理员可以修改系统设置")
            return redirect(url_for("admin_dashboard"))

        if request.method == "POST":
            platform_name = request.form.get("platform_name", "").strip()
            if not platform_name or len(platform_name) > 80:
                flash("平台名称长度必须在 1 到 80 个字符之间")
                return redirect(url_for("admin_settings"))
            allow_tourist = "true" if request.form.get("allow_tourist") else "false"
            allow_tourist_comment = (
                "true" if request.form.get("allow_tourist_comment") else "false"
            )
            timezone_setting = request.form.get("timezone", "Asia/Shanghai")
            if timezone_setting not in pytz.all_timezones_set:
                flash("无效的时区设置")
                return redirect(url_for("admin_settings"))

            Settings.set_many(
                {
                    "platform_name": (
                        platform_name,
                        "平台名称，显示在页面顶部和标题中",
                    ),
                    "allow_tourist": (allow_tourist, "是否允许游客登录和发帖"),
                    "allow_tourist_comment": (
                        allow_tourist_comment,
                        "是否允许游客评论帖子",
                    ),
                    "timezone": (timezone_setting, "系统时区设置"),
                }
            )

            # 记录活动
            record_activity(
                user_id=current_user.id,
                action="update",
                target_type="settings",
                target_id=0,
                description=f"管理员 {current_user.username} 更新了系统设置",
            )

            flash("系统设置已更新")
            return redirect(url_for("admin_dashboard"))

        platform_name = g.settings.get("platform_name", "反馈平台")
        allow_tourist = g.settings.get("allow_tourist", "true")
        allow_tourist_comment = g.settings.get("allow_tourist_comment", "true")
        timezone_setting = g.settings.get("timezone", "Asia/Shanghai")
        return render_template(
            "admin/settings.html",
            title="系统设置",
            platform_name=platform_name,
            allow_tourist=allow_tourist,
            allow_tourist_comment=allow_tourist_comment,
            timezone_setting=timezone_setting,
        )

    # 数据库导出
    @app.route("/admin/export-database", methods=["POST"])
    @login_required
    def export_database():
        if not current_user.is_admin:
            flash("只有管理员可以导出数据库")
            return redirect(url_for("admin_dashboard"))

        backup_path = None
        response = None
        try:
            # 检查数据库文件是否存在
            if not os.path.exists(models.DB_PATH):
                flash("数据库文件不存在")
                return redirect(url_for("admin_settings"))

            # 生成带时间戳的文件名
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"feedback_backup_{timestamp}.db"

            # with 管理句柄，避免 fd 泄漏；delete=False 让文件在响应期间存活。
            # 临时文件放在 DB_DIR：容器里 /tmp 是 64MiB tmpfs，数据库快照很容易
            # 把它写满，而 DB_DIR 是持久卷且有足够空间。
            with tempfile.NamedTemporaryFile(
                suffix=".db", delete=False, dir=models.db_dir
            ) as backup:
                backup_path = backup.name

            source = sqlite3.connect(models.DB_PATH)
            destination = sqlite3.connect(backup_path)
            try:
                source.backup(destination)
            finally:
                destination.close()
                source.close()

            record_activity(
                user_id=current_user.id,
                action="database_export",
                target_type="system",
                target_id=0,
                description=f"管理员 {current_user.username} 导出了数据库",
            )

            response = send_file(
                backup_path, as_attachment=True, download_name=filename
            )

            if response.direct_passthrough:
                # 清理挂到响应迭代器上，迭代结束/客户端中断/服务器关闭都会删除。
                opened_wrapper = response.response
                response.response = _stream_and_unlink(backup_path)
                # send_file 已经打开了文件句柄，这里显式关闭被替换掉的包装器，避免 fd 泄漏。
                close_wrapper = getattr(opened_wrapper, "close", None)
                if close_wrapper is not None:
                    close_wrapper()
            else:
                # 无响应体（如 304）时不会有迭代器，直接删除。
                _unlink_quietly(backup_path)

            return response

        except (OSError, sqlite3.Error):
            app.logger.exception("导出数据库失败")
            flash("导出数据库时发生错误，请稍后重试")
            return redirect(url_for("admin_settings"))
        finally:
            # 兜底：任何未走到 send_file 成功的异常路径（含非 OSError）都清理。
            if backup_path is not None and response is None:
                _unlink_quietly(backup_path)

    # 错误处理
    def _error_response(code, title, text):
        """渲染版式化错误页，失败时降级为不依赖 ``url_for`` 的静态页。

        模板里的 ``url_for`` 换成 ``_error_page_url_for``，因此不可信 Host 下
        也能渲染出带样式的完整版式；真出现其它意外时再兜底到静态页，错误页
        自己绝不向外抛异常（否则 400 会被升级成 500 / 空响应体）。
        """
        try:
            return (
                render_template(
                    f"{code}.html",
                    url_for=_error_page_url_for,
                    err_title=title,
                    err_text=text,
                ),
                code,
            )
        except Exception as exc:  # noqa: BLE001 - 错误页绝不允许再向外抛异常
            app.logger.warning(
                "渲染 %s 错误页失败（%s），降级为静态错误页", code, type(exc).__name__
            )
            return _plain_error_page(code, title, text), code

    @app.errorhandler(CSRFError)
    def csrf_error(_error):
        # CSRF 校验失败与「格式不对」是两回事：前者通常只是页面停留过久或
        # 会话被刷新，直接套用通用 400 文案会让用户完全不知道该做什么。
        return _error_response(
            400,
            "页面已过期",
            "页面停留时间过长或登录状态已更新，安全校验已失效。请返回上一页刷新后重新提交。",
        )

    @app.errorhandler(400)
    def bad_request_error(error):
        return _error_response(
            400,
            "请求有误",
            "这个请求缺少必要的信息，或者格式不对。返回上一页重试一次。",
        )

    @app.errorhandler(403)
    def forbidden_error(error):
        return _error_response(403, "无权访问", "你没有访问这个页面的权限。")

    @app.errorhandler(404)
    def not_found_error(error):
        return _error_response(
            404, "页面不存在", "这个地址下没有内容，可能是链接过期了。"
        )

    @app.errorhandler(413)
    def request_too_large_error(error):
        return _error_response(
            413, "内容过大", "提交的内容超出了大小限制，请精简后重试。"
        )

    @app.errorhandler(500)
    def internal_error(error):
        return _error_response(
            500, "服务器开小差了", "服务端处理这个请求时出错了，请稍后重试。"
        )

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(
        host=os.environ.get("FLASK_HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )
