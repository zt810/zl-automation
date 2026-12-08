"""S2S pricing: find Uncompetitive SKUs in the operator's Google Sheet / file and group them by shop.

Sheet layout seen in the client's "S2S" file: banner rows on top, a header row with
tt_item_name, tt_model_name, shp_price, tts_price and "Price comp status"
(Competitive / Uncompetitive / No status), one SKU per row.
"""
from __future__ import annotations

import csv
import io
import re
from typing import Any
from urllib.parse import urlparse

from openpyxl import load_workbook

from .auto_reply_importer import _normalize_header, _validate_xlsx_archive, MAX_IMPORT_FILE_BYTES

MAX_ROWS = 20000
MAX_ITEMS_PER_SHOP = 500
HEADER_SCAN_ROWS = 15

# First alias found wins, so Shopee-side names come before TikTok-side ones.
_COLUMNS: dict[str, list[str]] = {
    "status": ["pricecompstatus", "pricestatus", "compstatus", "trangthaigia", "status", "trangthai"],
    "shop": ["shopname", "tenshop", "shop", "sellername", "seller", "shpshopname", "shopid", "shpshopid"],
    "item": ["shpitemname", "itemname", "tensanpham", "sanpham", "productname", "ttitemname"],
    "model": ["shpmodelname", "modelname", "phanloai", "variation", "ttmodelname"],
    "shp_price": ["shpprice", "shopeeprice", "giashopee"],
    "tts_price": ["ttsprice", "tiktokprice", "giatiktok", "ttprice"],
}


class S2SError(ValueError):
    pass


def sheet_ref(url: str) -> tuple[str, str]:
    """(spreadsheet id, gid) of a Google Sheets link; gid is "" when the link names no tab."""
    parsed = urlparse(url.strip())
    if parsed.scheme != "https" or parsed.hostname != "docs.google.com":
        raise S2SError("Chỉ hỗ trợ link Google Sheets (https://docs.google.com/spreadsheets/...).")
    match = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", parsed.path)
    if not match:
        raise S2SError("Link không chứa ID của Google Sheet.")
    gid_match = re.search(r"gid=(\d+)", url)  # in the query or the #fragment
    return match.group(1), gid_match.group(1) if gid_match else ""


def google_csv_url(url: str) -> str:
    """CSV export URL of a Google Sheets link (sheet must be shared "anyone with the link")."""
    sheet_id, gid = sheet_ref(url)
    return f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv" + (f"&gid={gid}" if gid else "")


def read_table(filename: str, content: bytes) -> list[list[Any]]:
    if not content:
        raise S2SError("File trống.")
    if len(content) > MAX_IMPORT_FILE_BYTES:
        raise S2SError("File vượt quá 5 MB.")
    if filename.lower().endswith(".xlsx"):
        _validate_xlsx_archive(content)
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        try:
            return [list(row) for _, row in zip(range(MAX_ROWS), workbook.active.iter_rows(values_only=True))]
        finally:
            workbook.close()
    for encoding in ("utf-8-sig", "cp1258", "cp1252"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise S2SError("Không đọc được bảng mã file. Hãy lưu dạng CSV UTF-8.")
    if text.lstrip().lower().startswith(("<!doctype html", "<html")):
        raise S2SError("Google trả về trang đăng nhập: hãy chia sẻ Sheet ở chế độ 'Bất kỳ ai có đường liên kết đều xem được', hoặc tải file lên.")
    return [row for _, row in zip(range(MAX_ROWS), csv.reader(io.StringIO(text, newline="")))]


def _price(value: Any) -> int | None:
    """VND prices: 169000, 169000.0 (Excel), "169,000" or "169.000"."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    digits = re.sub(r"\D", "", str(value or ""))
    return int(digits) if digits else None


def find_uncompetitive(table: list[list[Any]]) -> tuple[list[dict[str, Any]], list[str], int]:
    """Return (shops, warnings, total SKU rows).
    Each shop: {"shop", "items", "status_col", "item_col"}; each item keeps its sheet row number."""
    header_index, columns = None, {}
    for index, row in enumerate(table[:HEADER_SCAN_ROWS]):
        names = [_normalize_header(cell) for cell in row]
        found = {key: next((names.index(alias) for alias in aliases if alias in names), None) for key, aliases in _COLUMNS.items()}
        if found["status"] is not None and (found["item"] is not None or found["shp_price"] is not None):
            header_index, columns = index, found
            break
    if header_index is None:
        raise S2SError("Không tìm thấy dòng tiêu đề có cột 'Price comp status' và tên sản phẩm / shp_price.")

    warnings = []
    if columns["shop"] is None:
        warnings.append("Sheet không có cột tên shop: mọi SKU được gom vào một shop, hãy chọn nhóm Zalo nhận.")
    cell = lambda row, key: (row[columns[key]] if columns[key] is not None and columns[key] < len(row) else None)
    shops: dict[str, list[dict[str, Any]]] = {}
    total = 0
    for row_number, row in enumerate(table[header_index + 1:], start=header_index + 2):
        if not any(str(value or "").strip() for value in row):
            continue
        total += 1
        if _normalize_header(cell(row, "status")) != "uncompetitive":
            continue
        shop = str(cell(row, "shop") or "").strip() or "Shop trong file"
        items = shops.setdefault(shop, [])
        if len(items) < MAX_ITEMS_PER_SHOP:
            items.append({
                "item": str(cell(row, "item") or "").strip()[:200],
                "model": str(cell(row, "model") or "").strip()[:120],
                "shp_price": _price(cell(row, "shp_price")),
                "tts_price": _price(cell(row, "tts_price")),
                "row": row_number,
            })
    return [{"shop": name, "items": items, "status_col": columns["status"], "item_col": columns["item"]}
            for name, items in shops.items()], warnings, total


def _column_letter(index: int) -> str:
    letters, n = "", index + 1
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _sheets_service():
    from googleapiclient.discovery import build
    from .google_services import _credentials
    return build("sheets", "v4", credentials=_credentials(), cache_discovery=False)


def _tab(service, sheet_url: str) -> tuple[str, str]:
    """(spreadsheet id, quoted tab name for A1 ranges) of the tab the link points to (first tab without gid)."""
    sheet_id, gid = sheet_ref(sheet_url)
    tabs = service.spreadsheets().get(spreadsheetId=sheet_id, fields="sheets.properties(sheetId,title)").execute()["sheets"]
    tab = next((t["properties"]["title"] for t in tabs if gid in ("", str(t["properties"]["sheetId"]))), None)
    if tab is None:
        raise S2SError(f"Không thấy tab gid={gid} trong Google Sheet.")
    return sheet_id, "'" + tab.replace("'", "''") + "'"


def read_sheet(sheet_url: str, service=None) -> list[list[Any]]:
    """Read the tab through the service account, so the sheet only has to be shared with it."""
    service = service or _sheets_service()
    sheet_id, tab = _tab(service, sheet_url)
    rows = service.spreadsheets().values().get(spreadsheetId=sheet_id, range=f"{tab}!A1:ZZ{MAX_ROWS}", valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    return rows


def mark_competitive(sheet_url: str, status_col: int, item_col: int | None, items: list[dict[str, Any]], service=None) -> tuple[int, list[str]]:
    """Write "Competitive" into the status cell of each SKU row (service account needs Editor access).
    A row is skipped when it no longer holds that Uncompetitive SKU (rows moved since the sheet was
    read) or when the status cell is a formula, so the operator's sheet is never overwritten blindly."""
    service = service or _sheets_service()
    sheet_id, tab = _tab(service, sheet_url)
    prefix = tab + "!"
    items = [item for item in items if item.get("row")]
    if not items:
        return 0, []
    found = service.spreadsheets().values().batchGet(
        spreadsheetId=sheet_id, ranges=[f"{prefix}{item['row']}:{item['row']}" for item in items], valueRenderOption="FORMULA",
    ).execute().get("valueRanges", [])
    data, skipped = [], []
    for item, value_range in zip(items, found):
        cells = (value_range.get("values") or [[]])[0]
        text = lambda index: str(cells[index]) if index is not None and index < len(cells) else ""
        status, label = text(status_col), f"dòng {item['row']} ({item.get('item') or 'SKU'})"
        if _normalize_header(status) == "competitive":
            continue
        if status.startswith("="):
            skipped.append(f"{label}: ô trạng thái là công thức")
        elif _normalize_header(status) != "uncompetitive" or (item_col is not None and text(item_col).strip()[:200] != item.get("item")):
            skipped.append(f"{label}: dữ liệu trên Sheet đã đổi")
        else:
            data.append({"range": f"{prefix}{_column_letter(status_col)}{item['row']}", "values": [["Competitive"]]})
    if data:
        service.spreadsheets().values().batchUpdate(spreadsheetId=sheet_id, body={"valueInputOption": "USER_ENTERED", "data": data}).execute()
    return len(data), skipped


def _money(value: Any) -> str:
    return f"{value:,}đ".replace(",", ".") if isinstance(value, int) else "—"


def build_message(context: dict[str, Any], limit: int = 15) -> str:
    items = context.get("s2s_items") or []
    lines = []
    for number, item in enumerate(items[:limit], start=1):
        name = " - ".join(part for part in (item.get("item"), item.get("model")) if part) or "Sản phẩm"
        lines.append(f"{number}. {name}: Shopee {_money(item.get('shp_price'))}, cần ≤ {_money(item.get('tts_price'))} (giá TikTok)")
    if len(items) > limit:
        lines.append(f"... và {len(items) - limit} sản phẩm khác.")
    deadline = context.get("deadline_text")
    return (
        f"Chào shop {context.get('s2s_shop') or ''}, chương trình S2S: {len(items)} sản phẩm đang có giá Shopee cao hơn TikTok Shop (Uncompetitive):\n"
        + "\n".join(lines)
        + "\nShop chỉnh giá Shopee bằng hoặc thấp hơn giá TikTok (chưa tính voucher) giúp em, xong chụp màn hình gửi vào nhóm để em cập nhật Competitive nha."
        + (f" Hạn: {deadline}." if deadline else "")
    )
