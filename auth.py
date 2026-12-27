import base64
import ctypes
import threading
import time
import uuid
import webbrowser
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from minecraft_launcher_lib import exceptions, microsoft_account

from .build_info import CLIENT_ID
from .config import DATA_DIR, read_json, write_json

ACCOUNT_FILE = DATA_DIR / "account.json"
TOKEN_LIFETIME = 12 * 3600
LOGIN_TIMEOUT = 300


class AuthError(Exception):
    pass


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, encrypt: bool) -> bytes:
    """Szyfruje dane kluczem bieżącego użytkownika Windows (DPAPI)."""
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    function = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    buffer = ctypes.create_string_buffer(data, len(data))
    source = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    result = _Blob()
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        kernel32.LocalFree(result.pbData)


def resolve_client_id(configured: str) -> str:
    value = configured.strip() or CLIENT_ID.strip()
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise AuthError(
            "Brak poprawnego Client ID aplikacji Azure. Wpisz go w zakładce Ustawienia."
        ) from None


def _translate(error: Exception) -> AuthError:
    if isinstance(error, exceptions.AzureAppNotPermitted):
        return AuthError(
            "Ten Client ID nie ma jeszcze zgody Mojang. Złóż wniosek: aka.ms/mce-reviewappid"
        )
    if isinstance(error, exceptions.AccountNotOwnMinecraft):
        return AuthError("To konto nie posiada Minecraft: Java Edition.")
    if isinstance(error, exceptions.InvalidRefreshToken):
        return AuthError("Sesja wygasła. Zaloguj się ponownie.")
    if isinstance(error, KeyError):
        return AuthError(
            "Microsoft lub Xbox odrzucił logowanie. Sprawdź Client ID, profil Xbox "
            "i zgodę rodzica, jeśli to konto dziecka."
        )
    return AuthError(f"Logowanie nie powiodło się: {error}")


class Account:
    def __init__(self):
        self._lock = threading.Lock()
        self._session: dict | None = None
        self._session_time = 0.0
        self.name = read_json(ACCOUNT_FILE).get("name", "")

    def _store(self, data: dict) -> dict:
        token = _dpapi(data["refresh_token"].encode(), True)
        write_json(
            ACCOUNT_FILE,
            {
                "name": data["name"],
                "uuid": data["id"],
                "refresh_token": base64.b64encode(token).decode(),
            },
        )
        self.name = data["name"]
        self._session = {
            "username": data["name"],
            "uuid": data["id"],
            "token": data["access_token"],
        }
        self._session_time = time.time()
        return self._session

    def login(self, configured_id: str, cancel: threading.Event) -> str:
        client_id = resolve_client_id(configured_id)
        answer: dict[str, str] = {}

        class Handler(BaseHTTPRequestHandler):
            timeout = 2

            def do_GET(self):
                query = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                valid = query.get("state") == state and ("code" in query or "error" in query)
                if valid:
                    answer.update(query)
                text = "Możesz wrócić do Vex Client." if valid else "Nieprawidłowe żądanie."
                body = (
                    "<!doctype html><meta charset='utf-8'><title>Vex Client</title>"
                    "<body style='background:#0b0c10;color:#fff;font:20px sans-serif;"
                    f"text-align:center;padding-top:20vh'>{text}</body>"
                ).encode()
                self.send_response(200 if valid else 400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                return

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            server.timeout = 0.5
            redirect = f"http://localhost:{server.server_port}"
            url, state, verifier = microsoft_account.get_secure_login_data(client_id, redirect)
            webbrowser.open(url)
            deadline = time.monotonic() + LOGIN_TIMEOUT
            while not answer:
                if cancel.is_set():
                    raise AuthError("Logowanie anulowane.")
                if time.monotonic() > deadline:
                    raise AuthError("Upłynął czas logowania. Spróbuj ponownie.")
                server.handle_request()

        if "code" not in answer:
            raise AuthError(answer.get("error_description", answer["error"]))
        try:
            data = microsoft_account.complete_login(
                client_id, None, redirect, answer["code"], verifier
            )
        except Exception as error:
            raise _translate(error) from error
        with self._lock:
            self._store(data)
        return self.name

    def session(self, configured_id: str) -> dict:
        """Zwraca ważną sesję, w razie potrzeby odświeżając token."""
        with self._lock:
            if self._session and time.time() - self._session_time < TOKEN_LIFETIME:
                return self._session
            saved = read_json(ACCOUNT_FILE).get("refresh_token")
            if not saved:
                raise AuthError("Najpierw zaloguj się kontem Microsoft.")
            client_id = resolve_client_id(configured_id)
            try:
                refresh = _dpapi(base64.b64decode(saved), False).decode()
            except (OSError, ValueError) as error:
                raise AuthError("Nie można odczytać sesji. Zaloguj się ponownie.") from error
            try:
                data = microsoft_account.complete_refresh(client_id, None, None, refresh)
            except Exception as error:
                raise _translate(error) from error
            return self._store(data)

    def logout(self) -> None:
        with self._lock:
            ACCOUNT_FILE.unlink(missing_ok=True)
            self._session = None
            self.name = ""
