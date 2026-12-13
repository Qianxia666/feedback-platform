# 贡献指南

## 环境要求

- Python 3.11+（Docker 镜像基于 `python:3.12-slim`）
- SQLite 3（随 Python 内置，无需单独安装）

## 本地开发

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export SECRET_KEY='请替换为至少32字符的随机字符串'
export ADMIN_PASSWORD='你的管理员初始密码'
python -m flask --app app run --debug
```

首次启动会自动建库并创建管理员账号（用户名 `admin`）。

## 运行测试

提交前必须全绿：

```bash
python -m unittest discover -s tests -v
```

## 提交规范

- 一个提交只做一件事：修缺陷或加功能，不与格式化/重命名混做；
- 修缺陷请附带能复现问题的测试（失败 → 修复后通过）；
- 涉及数据库结构变更时，必须在 `models.py` 的 `init_db()` 里以幂等方式升级（`CREATE TABLE IF NOT EXISTS` / `ALTER TABLE ... ADD COLUMN` 前先探测 `PRAGMA table_info`），不得破坏已有数据；
- 新增页面元素需给出可访问名（`aria-label` 或可见文本），交互元素必须能用键盘触达并有 `:focus-visible` 样式；
- 不引入未使用的依赖；升级依赖时同步更新 `requirements.txt` 并跑 `pip-audit`。

## 安全检查

```bash
pip install pip-audit
pip-audit
```

要求 `No known vulnerabilities found`。

## 文档

- 面向部署者的行为变化写进 `README.md`；
- 面向用户可见的变更写进 `CHANGELOG.md` 的 `Unreleased` 段；
- 安全相关修复请同时更新 `SECURITY.md` 的"已知的内置防护"清单。
