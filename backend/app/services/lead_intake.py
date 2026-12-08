"""Conservative rule-based suggestions for incoming lead-group messages.

This module does not auto-create or dispatch tasks. An operator reviews every intake.
"""
import re


def classify_lead_message(content: str, sender_name: str = "") -> dict[str, str]:
    text = (content or "").strip()
    lines = [line.strip(" \t-•*#") for line in text.splitlines() if line.strip()]
    title = lines[0] if lines else "Yêu cầu mới từ nhóm Lead"
    title = re.sub(r"^(?:yêu cầu|task|nhiệm vụ)\s*[:：-]\s*", "", title, flags=re.I).strip()
    if len(title) > 230:
        title = title[:227].rstrip() + "..."
    if not title:
        title = f"Yêu cầu mới từ {sender_name or 'nhóm Lead'}"

    lowered = text.lower()
    if any(word in lowered for word in ("giá bán", "giá sp", "giá sản phẩm", "đối chiếu giá", "giá hiện tại", "target price")):
        task_type = "price_check"
    elif any(word in lowered for word in ("banner", "mô tả", "nội dung", "hình ảnh", "ảnh sản phẩm", "content")):
        task_type = "content_update"
    elif any(word in lowered for word in ("campaign", "khuyến mãi", "chương trình", "deal", "flash sale")):
        task_type = "campaign"
    else:
        task_type = "general"

    priority = "urgent" if any(word in lowered for word in ("khẩn", "gấp", "urgent", "trong hôm nay", "ngay lập tức")) else "normal"
    shop_match = re.search(r"(?:shop|seller)\s*[:：-]\s*([^\n,;|]+)", text, flags=re.I)
    shop_name = shop_match.group(1).strip()[:180] if shop_match else ""
    platform = ""
    if "shopee" in lowered:
        platform = "Shopee"
    elif "tiktok" in lowered:
        platform = "TikTok Shop"
    elif "lazada" in lowered:
        platform = "Lazada"

    return {
        "suggested_title": title,
        "suggested_task_type": task_type,
        "suggested_priority": priority,
        "suggested_shop_name": shop_name,
        "suggested_platform": platform,
    }
