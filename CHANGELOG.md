# 更新日志

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循语义化版本。

> 说明：本文件自本次审查起建立。此前版本未保留结构化变更记录，历史条目不追溯编造。

## [Unreleased]

### 新增
- 移动端浮动"提一条新反馈"入口（`templates/index.html`、`static/css/issue.css`），带 `aria-label` 与键盘焦点样式。
- 登录失败限流：按来源地址滑动窗口，15 分钟内失败 5 次即拒绝登录（`models.LoginAttempt`，`login_attempt` 表）。
- 新增 `TRUST_PROXY_HEADERS` 配置：反向代理部署时可让限流按真实客户端地址计数（默认关闭，防伪造头绕过）。
- 新增回归用例：默认忽略 `X-Forwarded-For`、显式信任时只取最右一跳且校验 IP 格式。
- `SECURITY.md`、`CONTRIBUTING.md`、`CHANGELOG.md`。
- 登录限流回归测试 6 条（`tests/test_login_rate_limit.py`）。

### 修复
- 登录暴力破解防护缺失（原实现无任何失败次数限制）。
- 反向代理模式下限流取 `X-Forwarded-For` 最左值，客户端可每次伪造不同 IP 绕过锁定；改为只信任最右一跳并校验 IP 格式。
- 登录失败计数键改为 `IP + 用户名`，避免同一 NAT 出口下无关账号被连带锁定 15 分钟。
- 用户主页不再向普通登录用户展示管理员填写的封禁原因（仅本人与管理员可见）。
- 依赖漏洞：`Werkzeug` 3.1.3 → 3.1.9，`setuptools` 66.1.1 → 84.2.1，`pip-audit` 由 9 项告警清零。
- 文案术语不一致：回应删除提示统一为"此回应已被删除"。
- 清理无效配置 `FLASK_ENV`（Flask 3 已移除该变量）：移除 `Dockerfile`、`docker-compose.yml`、`docker-entrypoint.sh` 中的相关设置，容器统一以 gunicorn 启动。

### 变更
- `requirements.txt` 中 `Werkzeug` 固定为 `3.1.9`。

### 验证
- `python -m unittest discover -s tests -v` → 53 tests OK。
- `pip-audit` → `No known vulnerabilities found`。
