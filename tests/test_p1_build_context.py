"""P1 安全回归：Docker 构建上下文不得带入密钥文件。

``Dockerfile`` 用 ``COPY . .`` 复制整个构建上下文，而 ``docker-compose`` 的
``.env`` 里放着 ``ADMIN_PASSWORD`` / ``SECRET_KEY``。只要 ``.dockerignore``
漏掉 ``.env``，镜像层就会永久留存管理员口令与会话签名密钥（任何拿到镜像的人
都能解出，并据此登录后台或伪造 session cookie）。

用例直接用 ``tar --exclude-from=.dockerignore`` 复现 Docker 的上下文裁剪，
是国内环境可离线执行的等价验证（无需 docker 守护进程）。
"""

import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCKERIGNORE = os.path.join(ROOT, ".dockerignore")
DOCKERFILE = os.path.join(ROOT, "Dockerfile")


def read_patterns():
    with open(DOCKERIGNORE, encoding="utf-8") as handle:
        return [
            line.strip()
            for line in handle
            if line.strip() and not line.strip().startswith("#")
        ]


class DockerBuildContextTestCase(unittest.TestCase):
    def test_dockerignore_covers_secret_files(self):
        patterns = read_patterns()
        for required in (".env", ".env.*", ".secret_key", "*.db"):
            self.assertIn(
                required,
                patterns,
                msg=f".dockerignore 缺少 {required!r}，构建上下文会带上密钥/数据文件",
            )

    def test_dockerfile_still_copies_whole_context(self):
        """风险前提固定下来：一旦 `COPY . .` 换成按需 COPY，本文件可退役。"""
        with open(DOCKERFILE, encoding="utf-8") as handle:
            self.assertIn("COPY . .", handle.read())

    def test_build_context_excludes_env_and_db(self):
        if shutil.which("tar") is None:
            self.skipTest("tar 不可用，跳过构建上下文模拟")

        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(DOCKERIGNORE, os.path.join(tmp, ".dockerignore"))
            for name, content in (
                (".env", "ADMIN_PASSWORD=Sup3rSecret!Pass123\nSECRET_KEY=deadbeef\n"),
                (".secret_key", "deadbeef\n"),
                ("feedback.db", "sqlite\n"),
                ("app.py", "print('hello')\n"),
            ):
                with open(os.path.join(tmp, name), "w", encoding="utf-8") as handle:
                    handle.write(content)

            archive = os.path.join(tmp, "context.tar")
            subprocess.run(
                ["tar", "-cf", archive, "--exclude-from=.dockerignore", "."],
                cwd=tmp,
                check=True,
                capture_output=True,
            )
            listing = subprocess.run(
                ["tar", "-tf", archive],
                cwd=tmp,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.splitlines()

            self.assertIn("./app.py", listing)
            for leaked in ("./.env", "./.secret_key", "./feedback.db"):
                self.assertNotIn(
                    leaked,
                    listing,
                    msg=f"{leaked} 会进入 Docker 构建上下文（被 COPY . . 打进镜像）",
                )


if __name__ == "__main__":
    unittest.main()
