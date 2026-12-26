"""Google Calendar seam via OAuth (desktop app flow).

Requires credentials.json (from Google Cloud Console — OAuth client,
Desktop app type) in the project root. First use opens a browser for
one-time consent; after that, a cached token in data/google_token.json
handles renewal automatically without asking again.
"""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CREDENTIALS_PATH = PROJECT_ROOT / "credentials.json"
TOKEN_PATH = PROJECT_ROOT / "data" / "google_token.json"
SCOPES = ["https://www.googleapis.com/auth/calendar"]

_service = None


def get_service():
    global _service
    if _service is not None:
        return _service

    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not CREDENTIALS_PATH.exists():
                raise RuntimeError(
                    "credentials.json not found — download it from Google Cloud Console "
                    "(OAuth client, Desktop app type) and place it at the memphys project root."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_PATH), SCOPES)
            creds = flow.run_local_server(port=0)
        TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")

    _service = build("calendar", "v3", credentials=creds)
    return _service
