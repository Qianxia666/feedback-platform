"""时间解析工具：外部时间串在此单点收口，任何非法输入都不抛异常。

数据库与请求里的时间串可能来自外部（导入、API、历史数据），直接
``datetime.fromisoformat`` 会在非法输入时抛 ``ValueError`` 并冒泡成 500。
统一走 :func:`parse_iso_utc`，失败返回 ``None``，由调用方决定回退行为。
"""

from datetime import UTC, datetime


def parse_iso_utc(value):
    """把时间值解析成带时区的 UTC ``datetime``，失败返回 ``None``。

    - 字符串：支持 ``2024-01-02T03:04:05Z``、``+08:00`` 偏移量、
      ``2024-01-02 03:04:05``（SQLite 默认格式）、``2024-01-02``；
      无时区信息按 UTC 处理。
    - ``datetime``：无时区按 UTC 补齐，带时区统一换算到 UTC。
    - ``None`` / 空串 / 其他类型 / 非法串：返回 ``None``，绝不抛异常。
    """
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        # Python 3.11+ 的 fromisoformat 已支持 "Z"，这里仍显式归一化，
        # 以便更早的解释器上也能解析同一批数据。
        if text.endswith(("Z", "z")):
            text = f"{text[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)
