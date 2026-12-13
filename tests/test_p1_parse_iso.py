"""P1-3 回归：外部时间串单点解析，非法输入返回 None 而不是抛 ValueError。"""

import inspect
import os
import unittest
from datetime import UTC, datetime

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-feedback-platform-1234567890")

import app as app_module
import models
from models import User
from timeutils import parse_iso_utc


class ParseIsoUtcTestCase(unittest.TestCase):
    def test_z_suffix_is_parsed_as_utc(self):
        self.assertEqual(
            parse_iso_utc("2024-05-06T07:08:09Z"),
            datetime(2024, 5, 6, 7, 8, 9, tzinfo=UTC),
        )

    def test_explicit_offset_is_normalized_to_utc(self):
        self.assertEqual(
            parse_iso_utc("2024-05-06T15:08:09+08:00"),
            datetime(2024, 5, 6, 7, 8, 9, tzinfo=UTC),
        )

    def test_database_format_is_treated_as_utc(self):
        self.assertEqual(
            parse_iso_utc("2024-05-06 07:08:09"),
            datetime(2024, 5, 6, 7, 8, 9, tzinfo=UTC),
        )

    def test_naive_datetime_gets_utc_timezone(self):
        naive = datetime(2024, 5, 6, 7, 8, 9)
        self.assertEqual(parse_iso_utc(naive), naive.replace(tzinfo=UTC))

    def test_invalid_inputs_return_none_without_raising(self):
        for value in (
            None,
            "",
            "   ",
            "not-a-timestamp",
            "2024-13-45T99:99:99Z",
            12345,
            [],
            b"123",
        ):
            self.assertIsNone(parse_iso_utc(value), repr(value))

    def test_user_last_seen_str_survives_garbage_timestamp(self):
        user = User(
            username="garbage",
            email="garbage@example.com",
            last_seen="garbage-timestamp",
        )
        self.assertEqual(user.get_last_seen_str(), "未知")

    def test_both_call_sites_delegate_to_the_helper(self):
        create_app_source = inspect.getsource(app_module.create_app)
        self.assertIn(
            "parse_iso_utc(value)",
            create_app_source,
            "app.py 的时间过滤器未收敛到 parse_iso_utc",
        )
        self.assertNotIn("fromisoformat(value.replace", create_app_source)

        last_seen_source = inspect.getsource(models.User.get_last_seen_str)
        self.assertIn(
            "parse_iso_utc(self.last_seen)",
            last_seen_source,
            "models.py 的 last_seen 解析未收敛到 parse_iso_utc",
        )
        self.assertNotIn("fromisoformat(self.last_seen", last_seen_source)


if __name__ == "__main__":
    unittest.main()
