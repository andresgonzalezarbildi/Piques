import hashlib
import json
import re
import sqlite3
import time
import uuid
from urllib.parse import urlencode, urlsplit, urlunsplit

import requests


GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"
DRIVE = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
SEARCH_VERSION = 3
OFFICIAL_SOURCES = {
    "uruguayconcursa.gub.uy": "",
    "concursos.udelar.edu.uy": "",
    "fing.edu.uy": "",
    "career.globant.com": "/job/",
    "xmartlabs.com": "/careers",
    "jobs.ashbyhq.com": "",
    "jobs.lever.co": "",
    "jobs.eu.lever.co": "",
    "boards.greenhouse.io": "",
    "job-boards.greenhouse.io": "",
    "job-boards.eu.greenhouse.io": "",
    "apply.workable.com": "/j/",
    "careers.switchsoftware.io": "/jobs/",
    "mercadolibre.eightfold.ai": "/careers/job/",
    "careers.cookunity.com": "/open-roles",
    "talent.fullstack.com": "/jobs/",
}
ATS_JOB_PATHS = {
    "talent.fullstack.com": r"/jobs/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",
    "jobs.ashbyhq.com": r"/[\w.-]+/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?:/application)?",
    **{host: r"/[\w.-]+/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?:/apply)?"
       for host in ("jobs.lever.co", "jobs.eu.lever.co")},
    **{host: r"/[\w.-]+/jobs/[0-9]+"
       for host in ("boards.greenhouse.io", "job-boards.greenhouse.io", "job-boards.eu.greenhouse.io")},
}

PROMPTS = {
    "directa": "Priorizá coincidencias por cargos y sus sinónimos.",
    "habilidades": "Buscá cargos afines donde las habilidades indicadas se apliquen a las tareas.",
    "primer-empleo": "Priorizá trainee, junior y pasantías. Incluí avisos de entrada con seniority sin especificar.",
}


class IntegrationError(Exception):
    pass


class GoogleSessionExpired(IntegrationError):
    def __init__(self):
        super().__init__("Tu sesión de Google venció. Volvé a iniciar sesión.")


def ask_google(method, url, **kwargs):
    timeout = kwargs.pop("timeout", 20)
    try:
        response = requests.request(method, url, timeout=timeout, **kwargs)
    except requests.RequestException as exc:
        raise IntegrationError("No se pudo conectar con Google. Probá de nuevo.") from exc
    if not response.ok:
        if (url == GOOGLE_TOKEN and response.status_code == 400
                and kwargs.get("data", {}).get("grant_type") == "refresh_token"):
            try:
                detail = response.json()
            except ValueError:
                detail = {}
            if isinstance(detail, dict) and detail.get("error") == "invalid_grant":
                raise GoogleSessionExpired()
        raise IntegrationError(f"Google devolvió un error ({response.status_code}). Revisá la conexión o la configuración.")
    return response.json()


def token_request(config, **fields):
    return ask_google("POST", GOOGLE_TOKEN, data={
        **fields, "client_id": config["GOOGLE_CLIENT_ID"], "client_secret": config["GOOGLE_CLIENT_SECRET"],
    })


def open_db(instance):
    db = sqlite3.connect(instance / "sessions.sqlite3", timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS credentials (sid TEXT PRIMARY KEY, data TEXT NOT NULL, expires INTEGER NOT NULL)")
    return db


def save_token(instance, sid, token):
    token["valid_until"] = time.time() + int(token.get("expires_in", 3600))
    with open_db(instance) as db:
        db.execute("DELETE FROM credentials WHERE expires <= ?", (int(time.time()),))
        db.execute("INSERT OR REPLACE INTO credentials VALUES (?, ?, ?)", (sid, json.dumps(token), int(time.time()) + 30 * 86400))


def remove_token(instance, sid):
    with open_db(instance) as db:
        db.execute("DELETE FROM credentials WHERE sid = ?", (sid,))


def drive_token(config, instance, sid, remembered_refresh=""):
    with open_db(instance) as db:
        row = db.execute("SELECT data FROM credentials WHERE sid = ? AND expires > ?", (sid, int(time.time()))).fetchone()
    token = json.loads(row[0]) if row else {"valid_until": 0}
    if not token.get("refresh_token") and remembered_refresh:
        token["refresh_token"] = remembered_refresh
    if token["valid_until"] <= time.time() + 60:
        if not token.get("refresh_token"):
            raise GoogleSessionExpired()
        token.update(token_request(config, grant_type="refresh_token", refresh_token=token["refresh_token"]))
        save_token(instance, sid, token)
    return token


class DriveStore:
    def __init__(self, headers):
        self.headers = headers
        response = ask_google("GET", DRIVE, headers=headers, params={
            "q": ("trashed = false and (appProperties has { key='pique' and value='workspace-v1' } "
                  "or appProperties has { key='rumbo' and value='workspace-v1' })"),
            "spaces": "drive", "fields": "files(id),nextPageToken", "orderBy": "createdTime",
        })
        files = response.get("files", [])
        self.file_id = files[0]["id"] if files else None

    def load(self):
        return ask_google("GET", f"{DRIVE}/{self.file_id}", headers=self.headers, params={"alt": "media"}) if self.file_id else None

    def save(self, data):
        content = json.dumps(data, ensure_ascii=False).encode()
        if self.file_id:
            ask_google("PATCH", f"{UPLOAD}/{self.file_id}", headers={**self.headers, "Content-Type": "application/json"},
                       params={"uploadType": "media", "fields": "id"}, data=content)
            return
        boundary = uuid.uuid4().hex
        metadata = json.dumps({"name": "Piques.json", "mimeType": "application/json", "appProperties": {"pique": "workspace-v1"}})
        body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{metadata}\r\n"
                f"--{boundary}\r\nContent-Type: application/json\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
        result = ask_google("POST", UPLOAD, headers={**self.headers, "Content-Type": f"multipart/related; boundary={boundary}"},
                            params={"uploadType": "multipart", "fields": "id"}, data=body)
        self.file_id = result["id"]


def safe_url(value):
    if not isinstance(value, str) or not value or len(value) > 2400 or any(c.isspace() for c in value) or "\\" in value:
        return ""
    try:
        url = urlsplit(value)
        if url.scheme == "https" and url.hostname and "." in url.hostname and not url.username and not url.password:
            return value
    except ValueError:
        pass
    return ""


def official_job_url(value):
    url = safe_url(value)
    if not url:
        return False
    parsed = urlsplit(url)
    host = parsed.hostname.removeprefix("www.")
    try:
        if parsed.port not in (None, 443):
            return False
    except ValueError:
        return False
    if host == "careers.cookunity.com":
        from urllib.parse import parse_qs
        return parsed.path.rstrip("/") == "/open-roles" and len(parse_qs(parsed.query).get("gh_jid", [])) == 1 and parse_qs(parsed.query)["gh_jid"][0].isdigit()
    if host == "apply.workable.com":
        return bool(re.fullmatch(r"/j/[a-zA-Z0-9]+", parsed.path.rstrip("/")))
    if host == "careers.switchsoftware.io":
        return bool(re.fullmatch(r"/jobs/[0-9]+(?:-[\w-]+)?", parsed.path.rstrip("/")))
    if host == "mercadolibre.eightfold.ai":
        return bool(re.fullmatch(r"/careers/job/[0-9]+", parsed.path.rstrip("/")))
    if host in ATS_JOB_PATHS:
        return bool(re.fullmatch(ATS_JOB_PATHS[host], parsed.path.rstrip("/"), re.IGNORECASE))
    if host not in OFFICIAL_SOURCES or not parsed.path.strip("/"):
        return False
    prefix = OFFICIAL_SOURCES[host].rstrip("/")
    return not prefix or parsed.path == prefix or parsed.path.startswith(prefix + "/")


def official_search_sites():
    return " OR ".join(f"site:{host}{prefix}" for host, prefix in OFFICIAL_SOURCES.items())


def valid_email(value):
    if not isinstance(value, str) or len(value) > 254:
        return ""
    return value if re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", value) else ""


def canonical_link(value):
    url = urlsplit(value)
    hostname = url.netloc.lower().removeprefix("www.")
    from urllib.parse import parse_qsl
    query = urlencode(sorted((k, v) for k, v in parse_qsl(url.query) if not k.startswith("utm_") and k not in {"trk", "trackingId", "ref", "refId"}))
    return urlunsplit((url.scheme, hostname, url.path.rstrip("/"), query, ""))


def link_id(url):
    return hashlib.sha256(canonical_link(url).encode()).hexdigest()[:24]

