import json
from pathlib import Path
from ..config import settings

SCOPES = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]

def _credentials():
    from google.oauth2 import service_account
    path = settings.google_service_account_file
    if not path or not Path(path).exists():
        raise RuntimeError("Chưa cấu hình GOOGLE_SERVICE_ACCOUNT_FILE hoặc file không tồn tại.")
    return service_account.Credentials.from_service_account_file(path, scopes=SCOPES)

def service_account_email() -> str:
    """Email the operator shares the Sheet with (Editor), or "" when no service account is configured."""
    try:
        return json.loads(Path(settings.google_service_account_file).read_text(encoding="utf-8")).get("client_email", "")
    except (OSError, ValueError):
        return ""

def sync_sheet_rows(spreadsheet_id: str, range_name: str):
    from googleapiclient.discovery import build
    service = build("sheets", "v4", credentials=_credentials(), cache_discovery=False)
    values = service.spreadsheets().values().get(spreadsheetId=spreadsheet_id, range=range_name).execute().get("values", [])
    if not values:
        return [], None
    headers = [str(h).strip().lower() for h in values[0]]
    return [dict(zip(headers, row + [""] * max(0, len(headers) - len(row)))) for row in values[1:]], headers

def update_sheet_status(spreadsheet_id: str, tab: str, row_number: int, status: str):
    from googleapiclient.discovery import build
    service = build("sheets", "v4", credentials=_credentials(), cache_discovery=False)
    headers = service.spreadsheets().values().get(spreadsheetId=spreadsheet_id, range=f"{tab}!1:1").execute().get("values", [[]])[0]
    idx = next((i for i, h in enumerate(headers) if str(h).strip().lower() == "status"), None)
    if idx is None:
        return
    col = ""
    n = idx + 1
    while n:
        n, rem = divmod(n - 1, 26)
        col = chr(65 + rem) + col
    service.spreadsheets().values().update(spreadsheetId=spreadsheet_id, range=f"{tab}!{col}{row_number}", valueInputOption="USER_ENTERED", body={"values": [[status]]}).execute()

def upload_drive_file(file_path: str, folder_id: str, filename: str):
    from googleapiclient.discovery import build
    service = build("drive", "v3", credentials=_credentials(), cache_discovery=False)
    from googleapiclient.http import MediaFileUpload
    metadata = {"name": filename, "parents": [folder_id]}
    result = service.files().create(body=metadata, media_body=MediaFileUpload(file_path), fields="id,webViewLink").execute()
    return result.get("id"), result.get("webViewLink", "")
