"""Rule-based Vietnamese Lead parser. Suggestions are reviewed by an operator."""
from __future__ import annotations
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Any

TZ = ZoneInfo("Asia/Ho_Chi_Minh")

def _deadline(text: str) -> datetime | None:
    now = datetime.now(TZ)
    t = text.lower()
    # Relative deadlines
    m = re.search(r"(?:trong|sau)\s+(\d+)\s*(giờ|h|tiếng|ngày|day|hours?)", t)
    if m:
        n = int(m.group(1)); unit = m.group(2)
        return now + (timedelta(days=n) if unit in {"ngày", "day"} else timedelta(hours=n))
    if re.search(r"\b(ngày mai|mai)\b", t):
        tm = re.search(r"(?:trước|lúc|vào)?\s*(\d{1,2})(?::(\d{2}))?\s*(?:h|giờ)", t)
        base = (now + timedelta(days=1)).replace(hour=23, minute=59, second=0, microsecond=0)
        if tm: base = base.replace(hour=min(int(tm.group(1)),23), minute=int(tm.group(2) or 0))
        return base
    if re.search(r"\b(hôm nay|trong hôm nay|today)\b", t):
        tm = re.search(r"(?:trước|lúc|vào)?\s*(\d{1,2})(?::(\d{2}))?\s*(?:h|giờ)", t)
        if tm: return now.replace(hour=min(int(tm.group(1)),23), minute=int(tm.group(2) or 0), second=0, microsecond=0)
        return now.replace(hour=23, minute=59, second=0, microsecond=0)
    # Time preceding an explicit date: "17h ngày 12/12/2026".
    before_date = re.search(r"(\d{1,2})(?::([0-5]\d))?\s*(?:h|giờ)\s*(?:ngày)?\s*([0-3]?\d)[/.-]([01]?\d)(?:[/.-](20\d{2}))?", t)
    if before_date:
        try:
            day, month, year = int(before_date.group(3)), int(before_date.group(4)), int(before_date.group(5) or now.year)
            result = datetime(year, month, day, min(int(before_date.group(1)), 23), int(before_date.group(2) or 0), tzinfo=TZ)
            if not before_date.group(5) and result < now - timedelta(days=1): result = result.replace(year=year + 1)
            return result
        except ValueError: pass
    # Explicit date: dd/mm/yyyy, dd-mm-yyyy, dd.mm.yyyy, optional time
    m = re.search(r"(?<!\d)([0-3]?\d)[/.-]([01]?\d)(?:[/.-](20\d{2}))?(?:\s*[,;]?\s*(?:lúc|trước|@)?\s*(\d{1,2})(?::([0-5]\d))?\s*(?:h|giờ)?)?", t)
    if m:
        day, month = int(m.group(1)), int(m.group(2)); year = int(m.group(3) or now.year)
        hour = int(m.group(4) or 23)
        minute = int(m.group(5) or (0 if m.group(4) else 59))
        try:
            result = datetime(year, month, day, min(hour,23), minute, tzinfo=TZ)
            if not m.group(3) and result < now - timedelta(days=1): result = result.replace(year=year+1)
            return result
        except ValueError: pass
    return None

def classify_lead_message(content: str, sender_name: str = "") -> dict[str, Any]:
    text = (content or "").strip()
    lines = [line.strip(" \t-•*#") for line in text.splitlines() if line.strip()]
    title_lines = [line for line in lines if not re.match(r"^(?:shop|seller|tên shop|gian hàng|deadline|hạn|due|platform|sàn|link)\s*[:：=-]", line, flags=re.I)]
    title = title_lines[0] if title_lines else (lines[0] if lines else "Yêu cầu mới từ nhóm Lead")
    title = re.sub(r"^(?:yêu cầu|task|nhiệm vụ|lead)\s*[:：-]\s*", "", title, flags=re.I).strip()
    if len(title) > 230: title = title[:227].rstrip() + "..."
    low = text.casefold()
    if any(x in low for x in ("giá bán", "giá sp", "giá sản phẩm", "đối chiếu giá", "giá hiện tại", "target price", "price check")): kind="price_check"
    elif any(x in low for x in ("banner", "mô tả", "nội dung", "hình ảnh", "ảnh sản phẩm", "content", "seo")): kind="content_update"
    elif any(x in low for x in ("campaign", "khuyến mãi", "chương trình", "deal", "flash sale", "voucher")): kind="campaign"
    else: kind="general"
    priority = "urgent" if any(x in low for x in ("khẩn", "gấp", "urgent", "trong hôm nay", "ngay lập tức", "asap")) else ("high" if any(x in low for x in ("ưu tiên cao", "high priority", "quan trọng")) else "normal")
    shop_patterns = [r"(?:tên\s*shop|shop\s*(?:name|liên quan)?|seller|gian hàng)\s*[:：=-]\s*([^\n,;|]+)", r"(?:shop|seller)\s+([A-Z0-9À-Ỹ][^\n,;|]{2,70})"]
    shop_name = ""
    for pattern in shop_patterns:
        m = re.search(pattern, text, flags=re.I)
        if m:
            candidate = re.split(r"\s+(?:deadline|hạn|due|trước ngày|platform)\b", m.group(1), flags=re.I)[0].strip(" .-:")
            if candidate and candidate.lower() not in {"này", "đó", "shop"}: shop_name = candidate[:180]; break
    platform = next((name for key,name in (("shopee","Shopee"),("tiktok","TikTok Shop"),("lazada","Lazada")) if key in low), "")
    deadline = _deadline(text)
    if deadline:  # SQLite drops the offset, and every stored time is read back as UTC
        deadline = deadline.astimezone(timezone.utc)
    return {"suggested_title": title or f"Yêu cầu mới từ {sender_name or 'nhóm Lead'}", "suggested_task_type": kind, "suggested_priority": priority, "suggested_shop_name": shop_name, "suggested_platform": platform, "suggested_deadline": deadline}
