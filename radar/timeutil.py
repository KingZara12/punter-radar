"""All timestamps are stored as 'YYYY-MM-DDTHH:MM:SSZ' (UTC) so text comparison = time comparison."""
from datetime import datetime, timezone


def iso(value=None) -> str:
    if value is None:
        dt = datetime.now(timezone.utc)
    elif isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    else:
        s = str(value).strip()
        if not s:
            return ""
        s = s.replace("Z", "+00:00")
        if len(s) == 16 + 6 and s[16] == "+":           # 2026-12-16T20:00+00:00 (no seconds)
            s = s[:16] + ":00" + s[16:]
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            return ""
        if not dt.tzinfo:
            dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
