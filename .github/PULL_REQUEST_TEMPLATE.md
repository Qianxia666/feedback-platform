## 变更说明

<!-- 一段话讲清这次改了什么。涉及多个文件时，用 3–5 条列点。 -->

**问题现象**

<!-- 改之前会发生什么，用户看到的是什么。 -->

**原因**

<!-- 为什么会出现这个问题，指到具体的函数/模板/SQL。 -->

**改法**

<!-- 关键改动与取舍；如果动到了权限判断、CSRF、模板转义或数据库结构，单独说明。 -->

## 关联 Issue

Closes #

## 测试情况

<!-- 贴真实命令与真实输出，不要写「已测试」。 -->

```text
$ .venv/bin/python -m unittest discover -s tests -q
Ran 87 tests in 35.548s

OK
```

## 检查清单

- [ ] `python -m unittest discover -s tests -v` 全部通过，输出已贴在上方
- [ ] `ruff check .` 无告警（口径见 `ruff.toml`）
- [ ] `python -m compileall -q app.py config.py forms.py models.py timeutils.py` 通过
- [ ] `pip-audit -r requirements.txt` 没有新增已知漏洞
- [ ] 改了数据库结构时，`models.init_db()` 对新库与旧库都能幂等建表/迁移，且补了对应测试用例
- [ ] 改了用户可见行为或配置项时，同步更新了 `README.md`（配置项一节）与 `CHANGELOG.md`
- [ ] 新增或修改 `.env` 变量时，同步更新了 `.env.example`（只放变量名与示例值）
- [ ] 没有提交 `.env`、`data/`、`*.db`、`__pycache__` 等本地文件
- [ ] 若这是安全修复，公开 PR 中没有可利用细节（漏洞先按 SECURITY.md 走私有渠道）

## 补充说明

<!-- 兼容性影响、回滚方式、需要维护者手动做的事（例如轮换密钥）写在这里。 -->
