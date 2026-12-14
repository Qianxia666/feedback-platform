# 反馈平台

> 基于 Flask + SQLite 的反馈台账与工单系统：注册用户直接发帖，游客内容先审核，管理员与子管理员在同一条时间线上审核、回复、采纳与归档。

[![License: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![Docker Compose](https://img.shields.io/badge/docker-compose%20v2-2496ED?logo=docker&logoColor=white)
[![CI](https://github.com/Qianxia666/feedback-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/Qianxia666/feedback-platform/actions/workflows/ci.yml)

<p align="right"><a href="#简体中文">简体中文</a> | <a href="#english">English</a></p>

<a id="简体中文"></a>
## 简体中文

### 项目简介

反馈平台把“收集反馈”做成一条可追踪的台账：每条反馈都有编号、状态、回应和采纳结果。注册用户提交后立即进入台账；游客通过共享的 `tourist` 账号提交，内容先进入审核队列，通过后才对其他登录用户可见。应用由 Flask 提供服务，数据存放在单个 SQLite 文件中，默认通过 Docker Compose 以单容器运行，不需要额外的数据库服务。

### 核心特性

- **游客提交与审核队列** — 游客发布的反馈 `is_approved` 为 `NULL`，通过前仅管理员/子管理员在审核队列中可见（提交者本人不回看）；通过后进入台账，拒绝后保留在“已拒绝”视图。
- **四级角色模型** — 管理员、子管理员、普通用户、共享游客账号；角色约束同时由模型层与 SQLite 触发器保障。
- **多级评论与唯一采纳** — 评论支持嵌套回复，深度上限由 `MAX_COMMENT_DEPTH = 5` 控制；每个反馈最多一条有效采纳评论，采纳后状态显示为“已解决”。
- **软删除与恢复** — 反馈和评论均为软删除，管理员/子管理员可在“已删除”视图查看并恢复，评论删除会留下占位以保留回复链。
- **管理台** — 仪表盘统计用户、反馈、今日新增、待审核、已删除与置顶数量，并显示最近 10 条活动日志；支持用户编辑、封禁、角色调整、游客审核与平台设置。
- **数据库导出** — 管理员通过 SQLite backup API 导出带时间戳的完整 `.db` 文件，临时文件在响应结束后删除。
- **默认安全基线** — 全局 CSRF、安全响应头、Host 校验、登录失败限流、会话版本失效、请求体与表单大小上限。
- **单文件存储** — SQLite 开启 WAL、外键约束与 30 秒 busy timeout，备份和迁移只需处理一个文件。
- **CI 门禁** — GitHub Actions 执行 `ruff check`、`ruff format --check`、`unittest` 与 `pip-audit`。

### 角色与流程

#### 角色权限

| 能力 | 游客 `tourist` | 普通用户 | 子管理员 | 管理员 |
|:---|:---|:---|:---|:---|
| 登录后浏览台账与详情 | 是 | 是 | 是 | 是 |
| 提交反馈 | 是，需审核 | 是，立即公开 | 是 | 是 |
| 评论与回复 | 受 `allow_tourist_comment` 控制 | 是 | 是 | 是 |
| 编辑自己的资料 | 否 | 是 | 是 | 是 |
| 编辑普通用户资料 | 否 | 否 | 是 | 是 |
| 删除自己的反馈或评论 | 否 | 是 | 是 | 是 |
| 删除他人的反馈或评论 | 否 | 否 | 是 | 是 |
| 采纳或取消采纳评论 | 否 | 仅自己发布的反馈，且不能采纳自己的评论 | 任意反馈 | 任意反馈 |
| 置顶、恢复、审核游客反馈 | 否 | 否 | 是 | 是 |
| 封禁普通用户 | 否 | 否 | 是 | 是 |
| 修改用户角色 | 否 | 否 | 否 | 是 |
| 系统设置、导出数据库 | 否 | 否 | 否 | 是 |

补充约束：

- 所有非公开页面都要求登录；匿名请求会 302 跳转到 `/login`。公开端点只有 `/healthz`、`/login`、`/register`、`/tourist-login` 与 `/static/*`。
- `admin` 与 `tourist` 是系统账号：`admin` 不能被改名、降权或封禁；`tourist` 不能被改名，也不能获得管理权限。
- 子管理员只能编辑、封禁普通用户，不能管理管理员或其他子管理员；不能修改角色、系统设置或导出数据库。
- 游客不能修改资料、删除反馈或评论、采纳或取消采纳评论；游客发帖只检查 `allow_tourist`，游客评论同时检查 `allow_tourist` 与 `allow_tourist_comment`。
- 管理员不能取消自己的管理员权限，也不能封禁自己。

#### 状态流转

```mermaid
flowchart TD
    L["登录页"] -->|"游客登录"| T["tourist 共享账号"]
    L -->|"注册 / 登录"| U["普通用户"]

    T --> TP["提交反馈<br/>is_approved = NULL"]
    U --> UP["提交反馈<br/>is_approved = true"]

    TP --> R{"管理员 / 子管理员审核"}
    R -->|"通过 approve"| PUB["对其他登录用户可见"]
    R -->|"拒绝 reject"| REJ["已拒绝<br/>作者与管理员/子管理员可见"]

    UP --> PUB
    PUB --> C["评论 / 回复<br/>最多 5 层"]
    REJ --> C
    C --> A["反馈作者或管理员采纳一条评论"]
    A --> S["状态：已解决"]
    PUB -->|"软删除"| DEL["已删除<br/>管理员/子管理员可恢复"]
    S -->|"软删除"| DEL
```

### 快速开始

#### Docker Compose（推荐）

前置条件：已安装 Docker Engine 与 Compose v2，`docker compose version` 能输出版本号。

```bash
git clone https://github.com/Qianxia666/feedback-platform.git
cd feedback-platform

cat > .env <<'EOF'
ADMIN_PASSWORD='ReplaceWithAStrongPass123!'
EOF

docker compose up -d --build
docker compose ps
curl -fsS http://127.0.0.1:5000/healthz
```

`ADMIN_PASSWORD` 至少 12 个字符，只在数据库首次初始化时用于创建 `admin` 账号。健康检查返回 `{"status":"ok"}` 后，访问 <http://localhost:5000>，使用 `admin` 和该密码登录。

查看启动日志：

```bash
docker compose logs --tail=80
```

首次构建需要下载 `python:3.12-slim` 镜像并安装依赖，耗时取决于网络。

#### 本地运行

要求 Python 3.11+。Docker 镜像使用 Python 3.12。

```bash
git clone https://github.com/Qianxia666/feedback-platform.git
cd feedback-platform

python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt

export ADMIN_PASSWORD='ReplaceWithAStrongPass123!'
python app.py
```

Windows PowerShell：

```powershell
git clone https://github.com/Qianxia666/feedback-platform.git
cd feedback-platform

python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

$env:ADMIN_PASSWORD = "ReplaceWithAStrongPass123!"
python app.py
```

默认监听 `127.0.0.1:5000`。需要局域网访问时：

```bash
FLASK_HOST=0.0.0.0 python app.py
```

本地运行不会读取 `.env`，数据库与自动生成的密钥默认位于项目根目录的 `feedback.db` 和 `.secret_key`。删除这些文件会清空数据，下次启动必须重新提供 `ADMIN_PASSWORD`。

#### 初始化管理员账号

- 首次启动时 `init_db()` 创建用户名 `admin`、邮箱 `admin@example.com` 的管理员，密码取自 `ADMIN_PASSWORD`；少于 12 个字符会直接抛错并拒绝启动。
- 同时创建共享账号 `tourist`，密码为随机值；若该账号缺失，游客登录时也会自动补建。
- 数据库中已有 `admin` 后，再修改 `ADMIN_PASSWORD` 不会改变密码。请登录后在“编辑资料”中修改；修改密码需要当前密码，成功后当前会话会退出。
- 没有内置的找回密码入口。若没有其他管理员，只能直接修改数据库或删除数据后重新初始化。

### 配置项

| 变量 | 默认值 | 说明 |
|:---|:---|:---|
| `ADMIN_PASSWORD` | 无，首次必填 | 首次建库时创建 `admin` 的密码，至少 12 个字符 |
| `SECRET_KEY` | 自动生成 | 显式设置时至少 32 个字符；未设置时从 `SECRET_KEY_FILE` 读取或生成 |
| `SECRET_KEY_FILE` | `$DB_DIR/.secret_key` | 自动生成密钥的保存路径，必须是普通文件，权限 `0600`；容器启动脚本固定使用 `/app/data/.secret_key` |
| `DB_DIR` | 项目根目录；容器内 `/app/data` | SQLite 数据库与会话密钥所在目录 |
| `COOKIE_SECURE` | `false` | 为 `true` 时会话与记住我 Cookie 只通过 HTTPS 发送 |
| `TRUSTED_HOSTS` | 空（compose 未设置时为 `localhost,127.0.0.1`） | 逗号分隔的 Host 白名单；为空时不校验 Host。非空时必须包含健康检查使用的 `127.0.0.1`；compose 用 `${TRUSTED_HOSTS-localhost,127.0.0.1}` 传值，显式设为空即关闭 Host 校验 |
| `TRUST_PROXY_HEADERS` | `false` | 为 `true` 时登录限流取 `X-Forwarded-For` 最右一跳 |
| `MAX_CONTENT_LENGTH` | `1048576` | 请求体上限，单位字节（1 MiB） |
| `MAX_FORM_MEMORY_SIZE` | `262144` | 表单解析内存上限，单位字节（256 KiB） |
| `MAX_FORM_PARTS` | `64` | 单个表单允许的最大分片数 |
| `FLASK_HOST` | `127.0.0.1`；容器内 `0.0.0.0` | 仅 `python app.py` 使用；容器内由 gunicorn 监听 |
| `PORT` | `5000` | 仅 `python app.py` 使用；容器内 gunicorn 固定监听 5000 |
| `FLASK_DEBUG` | `0` | 容器内设为 `1` 时改用 `python app.py` 启动，仅供本地调试 |
| `WORKERS` | `2` | gunicorn 工作进程数，允许 1–32 |
| `THREADS` | `2` | 每个进程的线程数，允许 1–64 |
| `LOG_LEVEL` | `info` | gunicorn 日志级别，可选 `debug`、`info`、`warning`、`error`、`critical` |

`docker-compose.yml` 向容器透传 `SECRET_KEY`、`ADMIN_PASSWORD`、`COOKIE_SECURE`、`MAX_CONTENT_LENGTH`、`MAX_FORM_MEMORY_SIZE`、`MAX_FORM_PARTS`、`TRUSTED_HOSTS`、`TRUST_PROXY_HEADERS`、`FLASK_APP`、`FLASK_DEBUG`、`FLASK_HOST`、`DB_DIR`；其中 `TRUSTED_HOSTS` 未设置时默认为 `localhost,127.0.0.1`，保证容器健康检查不会被 Host 校验拒绝；显式写 `TRUSTED_HOSTS=`（空值）时按单横线展开规则保留空串，Host 校验随之关闭，反向代理已自行校验 Host 的场景才会用到。要覆盖 `WORKERS`、`THREADS`、`LOG_LEVEL`，需要在 compose 现有的 `environment` 列表中追加对应条目：

```yaml
      - WORKERS=4
      - THREADS=4
      - LOG_LEVEL=warning
```

只写进 `.env` 而不加进 `environment` 的值不会进入容器。修改后执行 `docker compose up -d` 重建容器。`SECRET_KEY_FILE` 与 `PORT` 只对本地 `python app.py` 有意义：容器内密钥固定写在 `/app/data/.secret_key`，gunicorn 固定监听 5000。

### 使用指南

#### 账号与登录

- 注册需要用户名和密码，邮箱可选。用户名为 3–20 个字符，只能包含字母、数字、下划线、点或连字符；密码为 8–128 个字符；邮箱留空时存为 `NULL`，填写时必须是合法地址且大小写不敏感唯一。
- `admin` 与 `tourist` 是保留用户名，不能注册；用户名登录不区分大小写。
- 勾选“记住我”会签发有效期 14 天的 remember Cookie；修改密码或管理员重置密码会递增账号的 `auth_version`，旧会话与 remember token 随即失效。
- 被管理员封禁的账号无法登录；已登录的封禁用户会在下一次请求时被强制退出。
- 登录页的“以游客身份浏览”按钮仅在 `allow_tourist` 为 `true` 时显示。游客使用共享的 `tourist` 账号，不能修改资料。

#### 反馈与评论

- 点击顶部的“提一条”或首页浮动按钮发布反馈。标题 3–100 个字符，内容 10–1000 个字符。
- 注册用户发布后立即公开；游客发布后进入待审核队列，通过前只有审核人员（管理员与子管理员）能看到。
- 反馈详情页的评论框支持回复：点击某条评论的“回复”会带上 `parent_id`。评论 2–500 个字符，最多 5 层嵌套；支持 `Ctrl` / `Cmd` + `Enter` 提交。
- 反馈作者或管理员/子管理员可以采纳一条评论，也可以取消采纳；同一反馈同时最多一条有效采纳评论。普通用户不能采纳自己的评论。
- 删除为软删除。作者可以删除自己的反馈与评论；管理员和子管理员可以删除任意内容并恢复。游客不能执行删除。

#### 管理台

- “管理台”入口只对管理员和子管理员显示。页面分为“概览”“用户”“审核”“设置”，其中“设置”仅管理员可见。
- 概览：用户数、反馈数、今日新增、待审核数量与占比、已删除/置顶数量，以及最近 10 条活动日志。
- 用户：分页列出账号，可进入个人主页、编辑资料、封禁/解封；只有管理员可以授予或取消角色、重置用户密码，以及封禁全站共享的 `tourist` 账号（封禁它等于关闭游客访问）。没有管理员新建账号的入口，账号通过注册页创建。
- 审核：按“待审核”“已拒绝”“已删除”查看游客反馈，执行通过、拒绝或恢复。
- 设置：修改平台名称（1–80 个字符）、是否允许游客登录、是否允许游客评论、系统时区；页面提供“导出数据库”按钮。服务端接受任意合法的 `pytz` 时区，页面下拉框列出 6 个常用时区。默认值为平台名称“反馈平台”、两个游客开关均为 `true`、时区 `Asia/Shanghai`；修改后写入 `settings` 表并立即生效。
- 时间显示与“今日”统计按设置中的时区计算，默认 `Asia/Shanghai`。

#### 状态与时间

反馈状态由字段推导，不单独存储：

| 显示状态 | 条件 |
|:---|:---|
| 待受理 | 未删除，非待审核/已拒绝，且没有有效采纳评论 |
| 已解决 | 存在有效采纳评论 |
| 待审核 | 游客反馈，`is_approved IS NULL`，未删除 |
| 已阻止 | 游客反馈，`is_approved = 0`，未删除 |
| 已删除 | `is_deleted = 1` |
| 置顶 | `is_pinned = 1`，可与上述状态同时出现 |

列表按“置顶优先、创建时间倒序”排序，每页 10 条；用户管理每页 10 个账号。

### API 与路由

项目是服务端渲染应用，没有独立的 JSON API；除 `/healthz` 与 `/static/*` 外均返回 HTML 或重定向。所有 POST 请求都经过 CSRF 校验。

| 方法 | 路径 | 权限 | 说明 |
|:---|:---|:---|:---|
| GET | `/healthz` | 公开 | 执行 `SELECT 1` 检查数据库；正常返回 `{"status":"ok"}`，异常返回 503 |
| GET | `/`、`/index` | 登录 | 反馈台账；管理员/子管理员可加 `include_pending=true` 或 `include_deleted=true` |
| GET, POST | `/login` | 公开 | 登录；`next` 仅允许站内路径 |
| POST | `/tourist-login` | 公开 | 以 `tourist` 账号登录，要求 `allow_tourist = true` |
| GET, POST | `/register` | 公开 | 注册普通用户 |
| POST | `/logout` | 登录 | 注销 |
| GET | `/user/<username>` | 登录 | 用户主页；用户名大小写不敏感 |
| GET, POST | `/edit-profile` | 登录 | 编辑自己的资料与密码；游客禁止 |
| GET | `/admin/users` | 管理员、子管理员 | 用户列表，分页 |
| GET, POST | `/admin/user/<int:user_id>/edit` | 管理员、子管理员 | 编辑用户；子管理员只能操作普通用户 |
| GET, POST | `/admin/user/<int:user_id>/ban` | 管理员、子管理员 | 填写原因并封禁；不能封禁自己或管理员，子管理员也不能封禁其他管理账号 |
| POST | `/admin/user/<int:user_id>/unban` | 管理员、子管理员 | 解除封禁 |
| POST | `/admin/user/<int:user_id>/promote/<role>` | 管理员 | `role` 为 `admin` 或 `sub_admin` |
| POST | `/admin/user/<int:user_id>/demote` | 管理员 | 取消管理员或子管理员角色 |
| GET, POST | `/create` | 登录 | 发布反馈；游客需要 `allow_tourist = true` |
| GET, POST | `/post/<int:id>` | 登录 | 反馈详情；POST 提交评论。待审核/已拒绝的游客反馈仅管理员/子管理员可见；已删除内容仅作者与管理员/子管理员可见 |
| POST | `/post/<int:post_id>/delete` | 登录 | 作者或管理员/子管理员；游客禁止 |
| POST | `/post/<int:post_id>/pin` | 管理员、子管理员 | 置顶；已删除或未通过审核的游客反馈不能置顶 |
| POST | `/post/<int:post_id>/unpin` | 管理员、子管理员 | 取消置顶 |
| POST | `/post/<int:post_id>/restore` | 管理员、子管理员 | 恢复已删除的反馈 |
| POST | `/comment/<int:id>/delete` | 登录 | 评论作者或管理员/子管理员；游客禁止 |
| POST | `/comment/<int:id>/restore` | 管理员、子管理员 | 恢复已删除的评论 |
| POST | `/comment/<int:id>/accept` | 登录 | 反馈作者或管理员/子管理员；游客禁止；不能采纳自己的评论（管理员/子管理员除外） |
| POST | `/comment/<int:id>/cancel-accept` | 登录 | 反馈作者或管理员/子管理员；游客禁止 |
| POST | `/post/<int:post_id>/approve` | 管理员、子管理员 | 通过游客反馈审核 |
| POST | `/post/<int:post_id>/reject` | 管理员、子管理员 | 拒绝游客反馈，同时取消置顶 |
| GET | `/admin/pending-posts` | 管理员、子管理员 | `status=pending`、`rejected` 或 `deleted`，默认 `pending` |
| GET | `/admin/dashboard` | 管理员、子管理员 | 管理台概览 |
| GET, POST | `/admin/settings` | 管理员 | 系统设置与数据库导出入口 |
| POST | `/admin/export-database` | 管理员 | 下载 `feedback_backup_YYYYmmdd_HHMMSS.db` |

错误页覆盖 400、403、404、413、500；Host 不被信任时也会返回带内容的 400 页面。

### 安全设计

- **CSRF** — `CSRFProtect(app)` 全局启用，所有修改型表单都带 `csrf_token`；`WTF_CSRF_TIME_LIMIT = 3600` 秒。
- **登录限流** — 两个维度同时生效：按“客户端地址 + 用户名”记录失败，15 分钟内失败 5 次后拒绝登录，成功登录会清除该键；再按客户端地址单独聚合，15 分钟内失败 30 次同样拒绝，避免换用户名无限喷洒密码，该维度只在窗口过期后重置。默认取 `request.remote_addr`，只有 `TRUST_PROXY_HEADERS=true` 时才读取 `X-Forwarded-For`，并取最右一跳、校验 IP 格式。
- **会话** — 会话 Cookie 名为 `feedback_session`，`HttpOnly`、`SameSite=Lax`，`COOKIE_SECURE=true` 时加 `Secure`；remember Cookie 有效期 14 天。会话 ID 包含 `auth_version`，修改密码后旧会话和 remember token 失效。
- **开放重定向防护** — 登录后的 `next` 必须是以 `/` 开头的站内路径，拒绝带 scheme、netloc、`//` 或反斜杠的值。
- **XSS** — Jinja2 自动转义；`nl2br` 过滤器先 `escape` 再把换行替换为 `<br>`，不会把用户内容当作 HTML 渲染。
- **Host 校验** — 设置 `TRUSTED_HOSTS` 后，非白名单 Host 返回 400；错误页有独立 URL 构建兜底，避免不可信 Host 下模板抛异常。
- **安全响应头** — `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: strict-origin-when-cross-origin`、`Permissions-Policy: camera=(), microphone=(), geolocation=()`、`Cross-Origin-Opener-Policy: same-origin`、`X-Permitted-Cross-Domain-Policies: none`；动态页面额外设置 `Cache-Control: no-store, private`。CSP 为 `base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'`。
- **请求上限** — 默认 1 MiB 请求体、256 KiB 表单内存、64 个表单分片；超限返回 413。
- **数据库不变量** — SQLite 触发器阻止“同时是管理员和子管理员”、游客获得管理权限、系统账号改名、跨帖父子评论、非法置顶与非法采纳；部分唯一索引保证每个反馈最多一条有效采纳评论。
- **最小权限运行** — 容器以非 root 用户 `flask` 运行，根文件系统只读，`cap_drop: ALL`，`no-new-privileges`，`pids_limit: 100`，`/tmp` 为 64 MiB tmpfs，CPU/内存限制为 0.5 核 / 512 MiB。
- **文件权限** — 数据目录以 `0700` 创建，数据库文件在 POSIX 上尝试设为 `0600`，自动生成的 `.secret_key` 为 `0600`。
- **无文件上传入口** — 应用没有上传接口；当前 CSP 未限制 `script-src`，模板中仍有少量内联脚本，若需要严格 CSP 需先改造这些脚本。

### 项目结构

<details>
<summary>展开目录树</summary>

```text
.
├── app.py                     # 应用工厂、路由、请求钩子、安全响应头、错误页
├── config.py                  # 配置项、环境变量解析、会话密钥加载/生成
├── models.py                  # SQLite 建表与幂等迁移、数据模型、触发器与索引
├── forms.py                   # WTForms 表单与长度校验的单一真源
├── timeutils.py               # ISO 时间解析，非法输入返回 None
├── templates/
│   ├── base.html              # 布局、导航、页脚
│   ├── index.html             # 反馈台账
│   ├── post.html              # 反馈详情与评论树
│   ├── create_post.html
│   ├── login.html
│   ├── register.html
│   ├── user_profile.html
│   ├── edit_profile.html
│   ├── admin/
│   │   ├── dashboard.html
│   │   ├── users.html
│   │   ├── edit_user.html
│   │   ├── ban_user.html
│   │   ├── pending_posts.html
│   │   └── settings.html
│   └── 400.html · 403.html · 404.html · 413.html · 500.html
├── static/
│   ├── css/issue.css
│   └── js/
│       ├── paper.js           # 表单防重复提交、页面交互
│       └── passport.js        # 密码显隐
├── tests/
│   ├── test_app.py            # 主流程、权限、数据库不变量、安全响应头
│   ├── test_login_rate_limit.py
│   ├── test_p1_*.py           # 鉴权覆盖、Host、导出清理、表单长度等回归
│   ├── test_identifier_guard.py
│   └── js/                    # 无浏览器 DOM 桩的 Node 测试
├── .github/
│   ├── workflows/ci.yml       # ruff、unittest、pip-audit
│   ├── ISSUE_TEMPLATE/
│   └── PULL_REQUEST_TEMPLATE.md
├── Dockerfile                 # python:3.12-slim，非 root，HEALTHCHECK
├── docker-compose.yml         # 5000 端口、feedback-data 数据卷、只读根文件系统
├── docker-entrypoint.sh       # 校验参数、生成密钥、初始化数据库、启动 gunicorn
├── requirements.txt           # 运行时依赖，固定版本与哈希
├── requirements-dev.txt       # ruff
├── ruff.toml
├── .env.example
├── SECURITY.md
├── CONTRIBUTING.md
├── CHANGELOG.md
├── CODE_OF_CONDUCT.md
├── AUDIT_REPORT.md
└── LICENSE                    # GPL-3.0
```

</details>

技术栈：Python 3.12（Docker 镜像）、Flask 3.1.3、Flask-Login、Flask-WTF/WTForms、SQLite（WAL）、Jinja2、pytz、Gunicorn。前端为服务端模板加本地 CSS/JavaScript，没有构建步骤，也不依赖 CDN。

### 常见问题

**启动时报 `ADMIN_PASSWORD is missing a value` 或“至少需要 12 个字符”**

首次建库必须提供 `ADMIN_PASSWORD`，且长度不少于 12。Docker 部署请写入 `.env`；即使数据库已经存在，`docker-compose.yml` 的 `:?` 语法仍要求该变量非空，只是此时不会再改密码。`SECRET_KEY` 若显式设置但少于 32 个字符，也会拒绝启动。

**修改了 `.env` 里的 `ADMIN_PASSWORD`，但管理员密码没变**

该变量只在数据库中没有 `admin` 时生效。已有管理员后，请登录“编辑资料”修改密码；忘记密码且没有其他管理员时，只能改数据库或删除数据重新初始化。

**设置了 `TRUSTED_HOSTS` 后容器显示 `unhealthy`**

容器健康检查访问 `http://127.0.0.1:5000/healthz`。`TRUSTED_HOSTS` 必须保留 `127.0.0.1`，例如 `example.com,www.example.com,127.0.0.1`，否则健康检查会被 Host 校验拒绝。compose 的默认值已包含 `localhost,127.0.0.1`，但在 `.env` 里显式覆盖时不会自动补上。compose 使用 `${TRUSTED_HOSTS-localhost,127.0.0.1}`：不设置该变量才套用默认值，显式写成 `TRUSTED_HOSTS=` 会保留空串并关闭 Host 校验。

**在 `.env` 里设置了 `WORKERS`、`THREADS` 或 `LOG_LEVEL`，但没有生效**

`docker-compose.yml` 没有透传这些变量。请把它们加进 compose 的 `environment`（见[配置项](#配置项)），再执行 `docker compose up -d`。`TRUST_PROXY_HEADERS`、`MAX_FORM_MEMORY_SIZE`、`MAX_FORM_PARTS` 已随 compose 透传，可直接在 `.env` 中覆盖；开启 `TRUST_PROXY_HEADERS=true` 时，要确认代理把真实客户端地址追加到 `X-Forwarded-For` 末尾。

**打开页面一直跳登录，或登录页没有“游客登录”按钮**

这是预期行为：除登录、注册、游客登录和健康检查外，所有页面都要求登录。需要免注册访问时，在“设置”中开启“允许游客登录”，登录页才会显示“以游客身份浏览”。开启 `COOKIE_SECURE=true` 后必须通过 HTTPS 访问，否则无法登录；端口 5000 被占用时可改为 `"8080:5000"`，或 macOS 关闭占用 5000 的“隔空播放接收器”。

### 贡献与许可

- 提交 Issue 请使用 [Bug 反馈](.github/ISSUE_TEMPLATE/bug_report.yml) 或 [功能建议](.github/ISSUE_TEMPLATE/feature_request.yml) 模板，附版本、复现步骤、期望结果与实际结果。贴日志前删除 `SECRET_KEY`、`ADMIN_PASSWORD`、反馈正文与他人信息。
- PR 请从 `main` 切出 `fix/…` 或 `feat/…` 分支，按 [PR 模板](.github/PULL_REQUEST_TEMPLATE.md) 填写；数据库结构变更必须在 `models.py` 的 `init_db()` 中幂等升级。
- 提交前运行：

```bash
python -m compileall -q .
python -m ruff check .
python -m ruff format --check .
python -m unittest discover -s tests -v
```

`ruff` 仅覆盖 Python 文件（`ruff.toml` 排除了 Markdown）。CI 在 Python 3.11 上执行 lint、单元测试与 `pip-audit`；JS 回归测试可直接运行 `node tests/js/paper_escape.test.mjs` 与 `node tests/js/passport_guard.test.mjs`。

- 安全问题不要开公开 Issue，请按 [`SECURITY.md`](SECURITY.md) 私密上报。参与讨论即视为同意遵守 [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)。
- 本项目采用 GPL-3.0 许可证，详见 [`LICENSE`](LICENSE)。

<a id="english"></a>
## English

### Overview

Feedback Platform is a feedback ledger and lightweight ticket system built with Flask and SQLite. Registered users publish immediately, while posts from the shared `tourist` account wait in a moderation queue until an administrator or sub-administrator approves them. Every post has an ID, a derived status, a threaded discussion, and at most one accepted answer. The application runs as a single Docker container and stores everything in one SQLite file, so no separate database service is required.

### Features

- **Guest submissions with moderation** — Tourist posts have `is_approved = NULL` and are visible only to staff until approved; rejected posts remain available in a dedicated view.
- **Four-role model** — Administrator, sub-administrator, regular user, and a shared tourist account. Role rules are enforced in the model layer and by SQLite triggers.
- **Threaded comments and one accepted answer** — Replies nest up to `MAX_COMMENT_DEPTH = 5`; each post can have at most one active accepted comment, which marks the post as solved.
- **Soft deletion and restore** — Posts and comments are soft-deleted. Staff can inspect and restore them, and deleted comments keep a placeholder so reply threads remain readable.
- **Admin console** — Dashboard counters for users, posts, today's activity, pending moderation, deleted and pinned posts, plus the 10 most recent activity log entries. Includes user editing, bans, role changes, guest moderation, and platform settings.
- **Database export** — Administrators download a timestamped `.db` snapshot created through the SQLite backup API; the temporary file is removed after the response finishes.
- **Security defaults** — Global CSRF protection, security headers, Host validation, login rate limiting, session invalidation on password change, and request/form size limits.
- **Single-file storage** — SQLite with WAL mode, foreign keys, and a 30-second busy timeout; backup and migration involve one file.
- **CI gates** — GitHub Actions runs `ruff check`, `ruff format --check`, `unittest`, and `pip-audit`.

### Roles and workflow

#### Permissions

| Capability | Tourist `tourist` | Regular user | Sub-admin | Admin |
|:---|:---|:---|:---|:---|
| Browse the ledger and post details after login | Yes | Yes | Yes | Yes |
| Submit a post | Yes, requires review | Yes, published immediately | Yes | Yes |
| Comment and reply | Controlled by `allow_tourist_comment` | Yes | Yes | Yes |
| Edit own profile | No | Yes | Yes | Yes |
| Edit a regular user's profile | No | No | Yes | Yes |
| Delete own posts or comments | No | Yes | Yes | Yes |
| Delete anyone's posts or comments | No | No | Yes | Yes |
| Accept or unaccept a comment | No | Only on own posts, and not own comments | Any post | Any post |
| Pin, restore, or review guest posts | No | No | Yes | Yes |
| Ban regular users | No | No | Yes | Yes |
| Change user roles | No | No | No | Yes |
| Platform settings and database export | No | No | No | Yes |

Additional constraints:

- Every non-public route requires authentication; anonymous requests are redirected to `/login`. The only public endpoints are `/healthz`, `/login`, `/register`, `/tourist-login`, and `/static/*`.
- `admin` and `tourist` are system accounts. `admin` cannot be renamed, demoted, or banned. `tourist` cannot be renamed or granted admin roles.
- Sub-administrators can edit and ban regular users only. They cannot manage administrators or other sub-administrators, change roles, open settings, or export the database.
- Tourists cannot edit their profile, delete posts or comments, or accept/unaccept comments. Guest posting checks `allow_tourist`; guest commenting checks both `allow_tourist` and `allow_tourist_comment`.
- Administrators cannot remove their own admin role or ban themselves.

#### Post lifecycle

```mermaid
flowchart TD
    L["Login page"] -->|"Tourist login"| T["Shared tourist account"]
    L -->|"Register / sign in"| U["Regular user"]

    T --> TP["Submit post<br/>is_approved = NULL"]
    U --> UP["Submit post<br/>is_approved = true"]

    TP --> R{"Admin / sub-admin review"}
    R -->|"Approve"| PUB["Visible in the ledger"]
    R -->|"Reject"| REJ["Rejected<br/>staff only"]

    UP --> PUB
    PUB --> C["Comments / replies<br/>up to 5 levels"]
    REJ --> C
    C --> A["Post author or staff accepts one comment"]
    A --> S["Status: solved"]
    PUB -->|"Soft delete"| DEL["Deleted<br/>staff can restore"]
    S -->|"Soft delete"| DEL
```

### Quick start

#### Docker Compose (recommended)

Requirements: Docker Engine and Compose v2; `docker compose version` must work.

```bash
git clone https://github.com/Qianxia666/feedback-platform.git
cd feedback-platform

cat > .env <<'EOF'
ADMIN_PASSWORD='ReplaceWithAStrongPass123!'
EOF

docker compose up -d --build
docker compose ps
curl -fsS http://127.0.0.1:5000/healthz
```

`ADMIN_PASSWORD` must be at least 12 characters. It is used only when the database is first initialized to create the `admin` account. When the health check returns `{"status":"ok"}`, open <http://localhost:5000> and sign in as `admin` with that password.

Inspect startup logs with:

```bash
docker compose logs --tail=80
```

The first build downloads the `python:3.12-slim` image and installs dependencies; duration depends on your network.

#### Run locally

Python 3.11+ is required. The Docker image uses Python 3.12.

```bash
git clone https://github.com/Qianxia666/feedback-platform.git
cd feedback-platform

python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt

export ADMIN_PASSWORD='ReplaceWithAStrongPass123!'
python app.py
```

Windows PowerShell:

```powershell
git clone https://github.com/Qianxia666/feedback-platform.git
cd feedback-platform

python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

$env:ADMIN_PASSWORD = "ReplaceWithAStrongPass123!"
python app.py
```

The development server listens on `127.0.0.1:5000`. To expose it on a LAN:

```bash
FLASK_HOST=0.0.0.0 python app.py
```

Running locally does not read `.env`. The database and auto-generated key live in `feedback.db` and `.secret_key` in the project root. Removing them wipes all data, and the next start requires `ADMIN_PASSWORD` again.

#### Administrator bootstrap

- On first start, `init_db()` creates `admin` with email `admin@example.com` and the password from `ADMIN_PASSWORD`. Passwords shorter than 12 characters cause startup to fail.
- A shared `tourist` account is created with a random password. If it is missing, tourist login recreates it.
- Once an `admin` row exists, changing `ADMIN_PASSWORD` has no effect. Sign in and use “Edit profile” to change the password; the current password is required and the session ends after a successful change.
- There is no password recovery flow. Without another administrator, recovery requires editing the database or deleting the data and reinitializing.

### Configuration

| Variable | Default | Description |
|:---|:---|:---|
| `ADMIN_PASSWORD` | None; required on first start | Password for the initial `admin` account; at least 12 characters |
| `SECRET_KEY` | Generated automatically | At least 32 characters when set explicitly; otherwise read from or written to `SECRET_KEY_FILE` |
| `SECRET_KEY_FILE` | `$DB_DIR/.secret_key` | Path for the generated key; must be a regular file with mode `0600`. The container entrypoint always uses `/app/data/.secret_key` |
| `DB_DIR` | Project root; `/app/data` in the container | Directory holding the SQLite database and session key |
| `COOKIE_SECURE` | `false` | When `true`, session and remember cookies are sent over HTTPS only |
| `TRUSTED_HOSTS` | Empty (`localhost,127.0.0.1` when unset in compose) | Comma-separated Host allowlist; no Host validation when empty. When set, it must include `127.0.0.1` for the health check; compose uses `${TRUSTED_HOSTS-localhost,127.0.0.1}`, so an explicit empty value disables Host validation |
| `TRUST_PROXY_HEADERS` | `false` | When `true`, login rate limiting uses the rightmost `X-Forwarded-For` address |
| `MAX_CONTENT_LENGTH` | `1048576` | Request body limit in bytes (1 MiB) |
| `MAX_FORM_MEMORY_SIZE` | `262144` | Form parsing memory limit in bytes (256 KiB) |
| `MAX_FORM_PARTS` | `64` | Maximum number of form parts |
| `FLASK_HOST` | `127.0.0.1`; `0.0.0.0` in the container | Used only by `python app.py`; gunicorn binds in the container |
| `PORT` | `5000` | Used only by `python app.py`; gunicorn always listens on 5000 in the container |
| `FLASK_DEBUG` | `0` | In the container, `1` switches to `python app.py`; local debugging only |
| `WORKERS` | `2` | Gunicorn worker count, 1–32 |
| `THREADS` | `2` | Threads per worker, 1–64 |
| `LOG_LEVEL` | `info` | Gunicorn log level: `debug`, `info`, `warning`, `error`, or `critical` |

`docker-compose.yml` passes `SECRET_KEY`, `ADMIN_PASSWORD`, `COOKIE_SECURE`, `MAX_CONTENT_LENGTH`, `MAX_FORM_MEMORY_SIZE`, `MAX_FORM_PARTS`, `TRUSTED_HOSTS`, `TRUST_PROXY_HEADERS`, `FLASK_APP`, `FLASK_DEBUG`, `FLASK_HOST`, and `DB_DIR` into the container. When `TRUSTED_HOSTS` is unset it defaults to `localhost,127.0.0.1`, so the container health check is never rejected by Host validation; setting it to an empty value (`TRUSTED_HOSTS=`) keeps the empty string and therefore disables Host validation, which only makes sense when a reverse proxy validates `Host` itself. To override `WORKERS`, `THREADS`, or `LOG_LEVEL`, append entries to the existing compose `environment` list:

```yaml
      - WORKERS=4
      - THREADS=4
      - LOG_LEVEL=warning
```

Values placed only in `.env` are not visible inside the container. Recreate the container with `docker compose up -d` after changing them. `SECRET_KEY_FILE` and `PORT` only affect a local `python app.py` run: the container entrypoint fixes the key at `/app/data/.secret_key`, and gunicorn always listens on 5000.

### Usage

#### Accounts and sign-in

- Registration requires a username and password; the email address is optional. Usernames are 3–20 characters and may contain letters, digits, underscores, dots, or hyphens. Passwords are 8–128 characters. A blank email is stored as `NULL`; when provided it must be valid and unique case-insensitively.
- `admin` and `tourist` are reserved names. Username login is case-insensitive.
- “Remember me” issues a 14-day remember cookie. Changing a password, whether by the user or an administrator, increments `auth_version` and invalidates existing sessions and remember tokens.
- Banned accounts cannot sign in. A signed-in user who gets banned is logged out on the next request.
- The “Continue as tourist” button appears only when `allow_tourist` is `true`. Tourists share the `tourist` account and cannot edit its profile.

#### Posts and comments

- Use “New post” in the top bar or the floating button on the home page. Titles are 3–100 characters; bodies are 10–1000 characters.
- Regular users publish immediately. Tourist posts enter the moderation queue and are visible only to staff until approved.
- On a post page, “Reply” fills the hidden `parent_id`. Comments are 2–500 characters and nest up to 5 levels. `Ctrl` / `Cmd` + `Enter` submits the comment form.
- The post author or staff can accept one comment and cancel acceptance. A post has at most one active accepted comment. Regular users cannot accept their own comments.
- Deletion is soft. Authors can delete their own posts and comments; staff can delete and restore anything. Tourists cannot delete content.

#### Admin console

- The “Admin” entry is visible to administrators and sub-administrators. Tabs are Overview, Users, Review, and Settings; Settings is admin-only.
- Overview shows user and post counts, today's new users and posts, pending moderation and its share, deleted/pinned counts, and the 10 most recent activity entries.
- Users lists accounts with pagination. Staff can open profiles, edit accounts, and ban/unban. Only administrators can grant or revoke roles, reset user passwords, and ban the shared `tourist` account (banning it turns guest access off). There is no admin-side account creation; accounts come from the registration page.
- Review provides pending, rejected, and deleted views for tourist posts, with approve, reject, and restore actions.
- Settings edits the platform name (1–80 characters), guest login, guest commenting, and the system timezone. The same page offers database export. The server accepts any valid `pytz` timezone; the form lists six common ones. Defaults are the name “反馈平台”, both guest switches `true`, and `Asia/Shanghai`; changes are written to the `settings` table and take effect immediately.
- Displayed times and “today” statistics use the configured timezone, defaulting to `Asia/Shanghai`.

#### Derived statuses

| Status | Condition |
|:---|:---|
| Open | Not deleted, not pending/rejected, and no active accepted comment |
| Solved | Has an active accepted comment |
| Pending review | Tourist post with `is_approved IS NULL`, not deleted |
| Blocked | Tourist post with `is_approved = 0`, not deleted |
| Deleted | `is_deleted = 1` |
| Pinned | `is_pinned = 1`; may coexist with the statuses above |

Lists sort pinned posts first, then by creation time descending. Posts and users are paginated at 10 per page.

### Routes

The application renders HTML; there is no separate JSON API. Except for `/healthz` and `/static/*`, every endpoint returns HTML or a redirect. All POST requests are CSRF-protected.

| Method | Path | Access | Purpose |
|:---|:---|:---|:---|
| GET | `/healthz` | Public | Runs `SELECT 1`; returns `{"status":"ok"}` or 503 |
| GET | `/`, `/index` | Signed in | Feedback ledger; staff may pass `include_pending=true` or `include_deleted=true` |
| GET, POST | `/login` | Public | Sign in; `next` must be a local path |
| POST | `/tourist-login` | Public | Sign in as `tourist`; requires `allow_tourist = true` |
| GET, POST | `/register` | Public | Register a regular user |
| POST | `/logout` | Signed in | Sign out |
| GET | `/user/<username>` | Signed in | User profile; username lookup is case-insensitive |
| GET, POST | `/edit-profile` | Signed in | Edit own profile and password; tourists are rejected |
| GET | `/admin/users` | Admin, sub-admin | Paginated user list |
| GET, POST | `/admin/user/<int:user_id>/edit` | Admin, sub-admin | Edit a user; sub-admins are limited to regular users |
| GET, POST | `/admin/user/<int:user_id>/ban` | Admin, sub-admin | Ban with a reason; cannot target self or an admin, and sub-admins cannot target other staff accounts |
| POST | `/admin/user/<int:user_id>/unban` | Admin, sub-admin | Unban |
| POST | `/admin/user/<int:user_id>/promote/<role>` | Admin | `role` is `admin` or `sub_admin` |
| POST | `/admin/user/<int:user_id>/demote` | Admin | Remove admin or sub-admin role |
| GET, POST | `/create` | Signed in | Publish a post; tourists require `allow_tourist = true` |
| GET, POST | `/post/<int:id>` | Signed in | Post detail; POST adds a comment. Pending and rejected tourist posts are staff-only; deleted posts are limited to the author and staff |
| POST | `/post/<int:post_id>/delete` | Signed in | Author or staff; tourists are rejected |
| POST | `/post/<int:post_id>/pin` | Admin, sub-admin | Pin; deleted or unapproved tourist posts cannot be pinned |
| POST | `/post/<int:post_id>/unpin` | Admin, sub-admin | Unpin |
| POST | `/post/<int:post_id>/restore` | Admin, sub-admin | Restore a deleted post |
| POST | `/comment/<int:id>/delete` | Signed in | Comment author or staff; tourists are rejected |
| POST | `/comment/<int:id>/restore` | Admin, sub-admin | Restore a deleted comment |
| POST | `/comment/<int:id>/accept` | Signed in | Post author or staff; tourists are rejected; regular users cannot accept their own comments |
| POST | `/comment/<int:id>/cancel-accept` | Signed in | Post author or staff; tourists are rejected |
| POST | `/post/<int:post_id>/approve` | Admin, sub-admin | Approve a tourist post |
| POST | `/post/<int:post_id>/reject` | Admin, sub-admin | Reject a tourist post and clear its pin |
| GET | `/admin/pending-posts` | Admin, sub-admin | `status=pending`, `rejected`, or `deleted`; defaults to `pending` |
| GET | `/admin/dashboard` | Admin, sub-admin | Admin overview |
| GET, POST | `/admin/settings` | Admin | Platform settings and export entry point |
| POST | `/admin/export-database` | Admin | Download `feedback_backup_YYYYmmdd_HHMMSS.db` |

Error handlers cover 400, 403, 404, 413, and 500. Untrusted Hosts also receive a readable 400 page.

### Security

- **CSRF** — `CSRFProtect(app)` is enabled globally; every mutating form carries a `csrf_token`. `WTF_CSRF_TIME_LIMIT = 3600` seconds.
- **Login rate limiting** — Two dimensions apply at once: failures are counted per client address plus username (five failures within 15 minutes block further attempts, and a successful login clears that key), and separately per client address (30 failures within 15 minutes block too, which stops password spraying across usernames and only resets when the window expires). The client address is `request.remote_addr` by default. `X-Forwarded-For` is read only when `TRUST_PROXY_HEADERS=true`, using the rightmost valid IP.
- **Sessions** — The session cookie is named `feedback_session` and is `HttpOnly` and `SameSite=Lax`; `COOKIE_SECURE=true` adds `Secure`. The remember cookie lasts 14 days. Session IDs include `auth_version`, so a password change invalidates old sessions and remember tokens.
- **Open redirect protection** — `next` must start with `/` and must not contain a scheme, netloc, `//`, or a backslash.
- **XSS** — Jinja2 autoescaping is active. The `nl2br` filter escapes content before inserting `<br>`, so user text is never treated as HTML.
- **Host validation** — With `TRUSTED_HOSTS` set, non-allowlisted Host headers receive 400. Error pages build URLs through a fallback adapter so they still render when the request has no trusted host.
- **Security headers** — `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`, `Cross-Origin-Opener-Policy: same-origin`, and `X-Permitted-Cross-Domain-Policies: none`. Dynamic responses also set `Cache-Control: no-store, private`. The CSP is `base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'`.
- **Request caps** — Defaults are 1 MiB per request body, 256 KiB of form memory, and 64 form parts; oversized requests return 413.
- **Database invariants** — SQLite triggers reject dual admin roles, admin roles for `tourist`, renames of system accounts, cross-post comment parents, invalid pins, and invalid accepted comments. A partial unique index allows at most one active accepted comment per post.
- **Least-privilege container** — The image runs as non-root user `flask`, with a read-only root filesystem, `cap_drop: ALL`, `no-new-privileges`, `pids_limit: 100`, a 64 MiB tmpfs at `/tmp`, and CPU/memory limits of 0.5 cores / 512 MiB.
- **File permissions** — The data directory is created with `0700`; the database is set to `0600` on POSIX where possible, and the generated `.secret_key` is `0600`.
- **No upload endpoint** — The application has no file upload route. The current CSP does not restrict `script-src`, and templates still contain small inline scripts; tightening CSP requires refactoring those scripts.

### Project layout

<details>
<summary>Expand the directory tree</summary>

```text
.
├── app.py                     # App factory, routes, hooks, security headers, error pages
├── config.py                  # Settings, env parsing, session-key loading/generation
├── models.py                  # Schema, idempotent migrations, models, triggers, indexes
├── forms.py                   # WTForms and the single source of length limits
├── timeutils.py               # ISO time parsing; invalid input returns None
├── templates/
│   ├── base.html
│   ├── index.html
│   ├── post.html
│   ├── create_post.html
│   ├── login.html
│   ├── register.html
│   ├── user_profile.html
│   ├── edit_profile.html
│   ├── admin/
│   │   ├── dashboard.html
│   │   ├── users.html
│   │   ├── edit_user.html
│   │   ├── ban_user.html
│   │   ├── pending_posts.html
│   │   └── settings.html
│   └── 400.html · 403.html · 404.html · 413.html · 500.html
├── static/
│   ├── css/issue.css
│   └── js/
│       ├── paper.js
│       └── passport.js
├── tests/
│   ├── test_app.py
│   ├── test_login_rate_limit.py
│   ├── test_p1_*.py
│   ├── test_identifier_guard.py
│   └── js/
├── .github/
│   ├── workflows/ci.yml
│   ├── ISSUE_TEMPLATE/
│   └── PULL_REQUEST_TEMPLATE.md
├── Dockerfile
├── docker-compose.yml
├── docker-entrypoint.sh
├── requirements.txt
├── requirements-dev.txt
├── ruff.toml
├── .env.example
├── SECURITY.md
├── CONTRIBUTING.md
├── CHANGELOG.md
├── CODE_OF_CONDUCT.md
├── AUDIT_REPORT.md
└── LICENSE                    # GPL-3.0
```

</details>

Stack: Python 3.12 in Docker, Flask 3.1.3, Flask-Login, Flask-WTF/WTForms, SQLite with WAL, Jinja2, pytz, and Gunicorn. The frontend is server-rendered HTML with local CSS and JavaScript; there is no build step and no CDN dependency.

### FAQ

**Startup fails with `ADMIN_PASSWORD is missing a value` or “at least 12 characters”**

The first database initialization requires `ADMIN_PASSWORD` with at least 12 characters. Put it in `.env` for Docker. The `:?` expression in `docker-compose.yml` requires a non-empty value on every start, even when the database already exists; in that case it no longer changes the password. An explicitly set `SECRET_KEY` shorter than 32 characters also prevents startup.

**I changed `ADMIN_PASSWORD` in `.env`, but the admin password did not change**

The variable is used only when no `admin` row exists. After bootstrap, change the password through “Edit profile”. If it is lost and no other administrator exists, recovery means editing the database or deleting the data and reinitializing.

**The container becomes `unhealthy` after I set `TRUSTED_HOSTS`**

The container health check requests `http://127.0.0.1:5000/healthz`. `TRUSTED_HOSTS` must keep `127.0.0.1`, for example `example.com,www.example.com,127.0.0.1`; otherwise Host validation rejects the probe. The compose default already includes `localhost,127.0.0.1`, but an explicit override in `.env` does not add it back. Compose uses `${TRUSTED_HOSTS-localhost,127.0.0.1}`: the default applies only when the variable is unset, while `TRUSTED_HOSTS=` keeps an empty string and turns Host validation off.

**I set `WORKERS`, `THREADS`, or `LOG_LEVEL` in `.env`, but nothing changed**

`docker-compose.yml` does not pass those variables through. Add them to the compose `environment` list (see [Configuration](#configuration)) and run `docker compose up -d`. `TRUST_PROXY_HEADERS`, `MAX_FORM_MEMORY_SIZE`, and `MAX_FORM_PARTS` are already passed through, so they can be overridden in `.env`. When enabling `TRUST_PROXY_HEADERS=true` behind a proxy, make sure the proxy appends the real client address to the end of `X-Forwarded-For`.

**Every page redirects to login, or the tourist button is missing**

This is intentional: all pages except sign-in, registration, tourist login, and the health check require authentication. To allow guest access, enable “Allow tourist login” in Settings; the sign-in page then shows “Continue as tourist”. If `COOKIE_SECURE=true`, access must use HTTPS or sign-in will fail. If port 5000 is occupied, map `"8080:5000"` or, on macOS, disable the AirPlay Receiver that commonly holds port 5000.

### Contributing and license

- Use the [bug report](.github/ISSUE_TEMPLATE/bug_report.yml) or [feature request](.github/ISSUE_TEMPLATE/feature_request.yml) template and include the version, reproduction steps, expected result, and actual result. Remove `SECRET_KEY`, `ADMIN_PASSWORD`, post contents, and personal information from logs before posting.
- Branch from `main` as `fix/…` or `feat/…` and follow the [PR template](.github/PULL_REQUEST_TEMPLATE.md). Schema changes must be idempotent inside `init_db()` in `models.py`.
- Before submitting:

```bash
python -m compileall -q .
python -m ruff check .
python -m ruff format --check .
python -m unittest discover -s tests -v
```

`ruff` covers Python files only (`ruff.toml` excludes Markdown). CI runs lint, unit tests, and `pip-audit` on Python 3.11. The JavaScript regressions can be run directly with `node tests/js/paper_escape.test.mjs` and `node tests/js/passport_guard.test.mjs`.

- Report security issues privately as described in [`SECURITY.md`](SECURITY.md); do not open a public issue. Participation is governed by [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).
- Licensed under GPL-3.0. See [`LICENSE`](LICENSE).
