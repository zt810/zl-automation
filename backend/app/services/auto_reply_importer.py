from __future__ import annotations

import csv
import io
import re
import unicodedata
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from openpyxl import load_workbook

from .auto_reply import normalize_text

MAX_IMPORT_FILE_BYTES = 5 * 1024 * 1024
MAX_IMPORT_RULES = 100
MAX_TITLE_LENGTH = 180
MAX_ANSWER_LENGTH = 5000
MAX_KEYWORD_LENGTH = 100
MAX_KEYWORDS_PER_RULE = 30
MAX_CSV_ROWS = 1000
MAX_XLSX_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
MAX_XLSX_MEMBERS = 1000


class RuleImportError(ValueError):
    """Raised when an uploaded rule file cannot be safely parsed."""


@dataclass(slots=True)
class RuleImportResult:
    rules: list[dict[str, Any]]
    warnings: list[str]
    total_data_rows: int


def _normalize_header(value: Any) -> str:
    text = str(value or "").strip().lower().replace("đ", "d").replace("Đ", "d")
    text = unicodedata.normalize("NFD", text)
    text = "".join(char for char in text if unicodedata.category(char) != "Mn")
    return re.sub(r"[^a-z0-9]+", "", text)


_HEADER_ALIASES: dict[str, set[str]] = {
    "title": {
        "tenquytac", "title", "rule", "rulename", "name", "tenquytacphanhoi",
    },
    "keywords": {
        "tukhoa", "keywords", "keyword", "trigger", "triggers",
    },
    "answer": {
        "noidungtraloi", "answer", "reply", "response", "replytext", "content",
    },
    "enabled": {
        "bat", "enabled", "active", "status", "trangthai",
    },
}


def _resolve_headers(headers: Iterable[Any]) -> dict[str, int]:
    resolved: dict[str, int] = {}

    for index, raw_header in enumerate(headers):
        normalized = _normalize_header(raw_header)
        if not normalized:
            continue

        for field_name, aliases in _HEADER_ALIASES.items():
            if normalized in aliases:
                if field_name in resolved:
                    raise RuleImportError(
                        f"File có nhiều cột cùng ánh xạ tới trường '{field_name}'."
                    )
                resolved[field_name] = index
                break

    required = {"title", "keywords", "answer"}
    missing = sorted(required - resolved.keys())
    if missing:
        display_names = {
            "title": "Tên quy tắc",
            "keywords": "Từ khóa",
            "answer": "Nội dung trả lời",
        }
        missing_text = ", ".join(display_names[item] for item in missing)
        raise RuleImportError(
            f"Thiếu cột bắt buộc: {missing_text}. "
            "Hãy dùng đúng mẫu file quy tắc."
        )

    return resolved


def _get_cell(row: Iterable[Any], index: int | None) -> Any:
    if index is None:
        return None

    values = list(row)
    return values[index] if index < len(values) else None


def _to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    return str(value).strip()


def _parse_enabled(value: Any) -> tuple[bool, bool]:
    """Return (enabled, valid); blank values default to enabled."""
    if value is None or not str(value).strip():
        return True, True

    if isinstance(value, bool):
        return value, True

    normalized = _normalize_header(value)
    truthy = {"true", "1", "yes", "y", "on", "bat", "active", "enabled"}
    falsy = {"false", "0", "no", "n", "off", "tat", "inactive", "disabled"}

    if normalized in truthy:
        return True, True
    if normalized in falsy:
        return False, True
    return True, False


def _parse_keywords(value: Any) -> list[str]:
    raw = _to_text(value)
    if not raw:
        return []

    parts = re.split(r"[;,|\n\r]+", raw)
    unique: list[str] = []
    seen: set[str] = set()

    for part in parts:
        keyword = part.strip()
        if not keyword:
            continue

        normalized = normalize_text(keyword)
        if normalized and normalized not in seen:
            unique.append(keyword)
            seen.add(normalized)

    return unique


def _build_rules(
    data_rows: Iterable[tuple[int, Iterable[Any]]],
    headers: Iterable[Any],
) -> RuleImportResult:
    header_indexes = _resolve_headers(headers)
    rules: list[dict[str, Any]] = []
    warnings: list[str] = []
    total_data_rows = 0

    for row_number, row in data_rows:
        if row_number > MAX_CSV_ROWS + 1:
            raise RuleImportError(
                f"File vượt quá giới hạn {MAX_CSV_ROWS} dòng dữ liệu."
            )

        values = list(row)
        if not any(value is not None and str(value).strip() for value in values):
            continue

        total_data_rows += 1
        if total_data_rows > MAX_CSV_ROWS:
            raise RuleImportError(
                f"File vượt quá giới hạn {MAX_CSV_ROWS} dòng dữ liệu."
            )

        title = _to_text(_get_cell(values, header_indexes["title"]))
        raw_keywords = _get_cell(values, header_indexes["keywords"])
        answer = _to_text(_get_cell(values, header_indexes["answer"]))
        enabled_value = _get_cell(values, header_indexes.get("enabled"))
        enabled, enabled_is_valid = _parse_enabled(enabled_value)
        keywords = _parse_keywords(raw_keywords)

        row_errors: list[str] = []
        if not title:
            row_errors.append("thiếu tên quy tắc")
        elif len(title) > MAX_TITLE_LENGTH:
            row_errors.append(f"tên quy tắc vượt {MAX_TITLE_LENGTH} ký tự")

        if not keywords:
            row_errors.append("không có từ khóa")

        if not answer:
            row_errors.append("thiếu nội dung trả lời")
        elif len(answer) > MAX_ANSWER_LENGTH:
            row_errors.append(f"nội dung trả lời vượt {MAX_ANSWER_LENGTH} ký tự")

        if not enabled_is_valid:
            row_errors.append("cột Bật chỉ nhận TRUE/FALSE hoặc để trống")

        valid_keywords: list[str] = []
        for keyword in keywords:
            if len(keyword) > MAX_KEYWORD_LENGTH:
                warnings.append(
                    f"Dòng {row_number}: Bỏ qua từ khóa dài hơn {MAX_KEYWORD_LENGTH} ký tự."
                )
                continue
            valid_keywords.append(keyword)

        if len(valid_keywords) > MAX_KEYWORDS_PER_RULE:
            warnings.append(
                f"Dòng {row_number}: Chỉ giữ {MAX_KEYWORDS_PER_RULE} từ khóa đầu tiên."
            )
            valid_keywords = valid_keywords[:MAX_KEYWORDS_PER_RULE]

        if not valid_keywords:
            row_errors.append("không còn từ khóa hợp lệ sau khi kiểm tra")

        if row_errors:
            warnings.append(f"Dòng {row_number}: " + "; ".join(row_errors) + ".")
            continue

        if len(rules) >= MAX_IMPORT_RULES:
            raise RuleImportError(
                f"File có quá {MAX_IMPORT_RULES} quy tắc hợp lệ. "
                f"Hãy chia thành nhiều file hoặc giảm số quy tắc."
            )

        rules.append(
            {
                "id": f"rule-{uuid.uuid4().hex}",
                "title": title,
                "keywords": valid_keywords,
                "answer": answer,
                "enabled": enabled,
            }
        )

    return RuleImportResult(
        rules=rules,
        warnings=warnings,
        total_data_rows=total_data_rows,
    )


def _read_csv(content: bytes) -> RuleImportResult:
    encodings = ("utf-8-sig", "utf-16", "cp1258", "cp1252")
    decoded: str | None = None
    last_error: UnicodeDecodeError | None = None

    for encoding in encodings:
        try:
            decoded = content.decode(encoding)
            break
        except UnicodeDecodeError as error:
            last_error = error

    if decoded is None:
        raise RuleImportError(
            "Không đọc được bảng mã CSV. Hãy lưu file dưới dạng UTF-8."
        ) from last_error

    # Detect the separator from the header only. Keyword cells may themselves
    # contain semicolons, so sampling the whole file can mis-detect the delimiter.
    first_non_empty_line = next(
        (line for line in decoded.splitlines() if line.strip()),
        "",
    )
    try:
        dialect = csv.Sniffer().sniff(
            first_non_empty_line,
            delimiters=",;\t|",
        )
    except csv.Error:
        dialect = csv.excel

    reader = csv.reader(io.StringIO(decoded, newline=""), dialect)
    try:
        headers = next(reader)
    except StopIteration as error:
        raise RuleImportError("File CSV không có dữ liệu.") from error

    rows = ((row_number, row) for row_number, row in enumerate(reader, start=2))
    return _build_rules(rows, headers)


def _validate_xlsx_archive(content: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            members = archive.infolist()
            if len(members) > MAX_XLSX_MEMBERS:
                raise RuleImportError("File Excel có quá nhiều thành phần bên trong.")

            uncompressed_size = sum(member.file_size for member in members)
            if uncompressed_size > MAX_XLSX_UNCOMPRESSED_BYTES:
                raise RuleImportError(
                    "Dung lượng giải nén của file Excel vượt giới hạn cho phép."
                )
    except zipfile.BadZipFile as error:
        raise RuleImportError("File XLSX không hợp lệ hoặc đã bị hỏng.") from error


def _read_xlsx(content: bytes) -> RuleImportResult:
    _validate_xlsx_archive(content)

    try:
        workbook = load_workbook(
            io.BytesIO(content),
            read_only=True,
            data_only=True,
        )
    except Exception as error:
        raise RuleImportError("Không thể mở file Excel XLSX.") from error

    try:
        if not workbook.worksheets:
            raise RuleImportError("File Excel không có sheet.")

        worksheet = workbook.active
        iterator = worksheet.iter_rows(values_only=True)
        try:
            headers = next(iterator)
        except StopIteration as error:
            raise RuleImportError("Sheet Excel đang trống.") from error

        rows = ((row_number, row) for row_number, row in enumerate(iterator, start=2))
        return _build_rules(rows, headers)
    finally:
        workbook.close()


def parse_auto_reply_rules_file(filename: str, content: bytes) -> RuleImportResult:
    """Parse a CSV/XLSX upload into normalized AutoReplyRule dictionaries."""
    if not content:
        raise RuleImportError("File được tải lên đang trống.")

    if len(content) > MAX_IMPORT_FILE_BYTES:
        raise RuleImportError("File vượt quá dung lượng tối đa 5 MB.")

    extension = Path(filename or "").suffix.lower()
    if extension == ".csv":
        return _read_csv(content)
    if extension == ".xlsx":
        return _read_xlsx(content)

    raise RuleImportError("Chỉ hỗ trợ file CSV (.csv) và Excel (.xlsx).")
