"""P1-1 回归：整型环境变量单点收口，非法值回退安全默认且不得抛异常。"""

import importlib
import os
import unittest
from unittest.mock import patch

# 避免在项目目录落 .secret_key 文件，与既有测试保持一致。
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import config as config_module


class EnvIntConfigTestCase(unittest.TestCase):
    def tearDown(self):
        # 还原 Config 类属性，避免 reload 后的临时值污染其它用例。
        importlib.reload(config_module)

    def test_invalid_env_value_falls_back_to_default(self):
        with patch.dict(os.environ, {"MAX_CONTENT_LENGTH": "not-a-number"}):
            importlib.reload(config_module)
            self.assertEqual(config_module.Config.MAX_CONTENT_LENGTH, 1024 * 1024)
            self.assertEqual(config_module.Config.MAX_FORM_PARTS, 64)

    def test_non_positive_env_value_falls_back_to_default(self):
        with patch.dict(
            os.environ, {"MAX_FORM_MEMORY_SIZE": "0", "MAX_FORM_PARTS": "-3"}
        ):
            importlib.reload(config_module)
            self.assertEqual(config_module.Config.MAX_FORM_MEMORY_SIZE, 256 * 1024)
            self.assertEqual(config_module.Config.MAX_FORM_PARTS, 64)

    def test_valid_env_value_is_converted_to_int(self):
        with patch.dict(os.environ, {"MAX_CONTENT_LENGTH": " 2048 "}):
            importlib.reload(config_module)
            self.assertEqual(config_module.Config.MAX_CONTENT_LENGTH, 2048)

    def test_blank_env_value_falls_back_to_default(self):
        with patch.dict(os.environ, {"MAX_FORM_PARTS": "   "}):
            importlib.reload(config_module)
            self.assertEqual(config_module.Config.MAX_FORM_PARTS, 64)


if __name__ == "__main__":
    unittest.main()
