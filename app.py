import base64
from contextlib import contextmanager
from datetime import datetime, timedelta
import hashlib
import hmac
from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
from threading import Lock, RLock
from urllib.parse import urlencode
from uuid import uuid4
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from cryptography.fernet import Fernet, InvalidToken
from flask import Flask, abort, flash, g, redirect, render_template, request, send_file, session, url_for

from domain import ENCAJE_CRITERIA, ENCAJE_STATUS, LEVELS, MODES, RULES, DETAIL_TAGS, INTEREST, match_breakdown, assess, choice, day, default_state, demo_jobs, norm, offer_tip, closing_label, upsert
from integrations import DRIVE_SCOPE, DriveStore, GoogleSessionExpired, IntegrationError, ask_google, drive_token, official_search_sites, remove_token, safe_url, save_token, token_request
from job_feeds import discover_jobs, preference_rank
from model_analysis import ANALYSIS_PROMPT, application_draft, evaluate_jobs
from profile_catalog import CATALOGS, current_choices, MULTIPLE_FIELDS, ROLE_ALIASES, suggest_choices, LOCATION_FILTERS, location_matches
from mailer import GMAIL_SCOPE, application_email, send_with_gmail
from text_content import description_blocks, model_text
from tracking import CONTACT_FIELDS, APPLICATION_FIELDS, read_excel, write_excel


load_dotenv()
app = Flask(__name__, instance_path=os.getenv("PIQUES_INSTANCE_PATH") or None)
app.logger.setLevel("INFO")
instance = Path(app.instance_path)
instance.mkdir(mode=0o700, parents=True, exist_ok=True)


def local_secret():
    path = instance / "secret"
    try:
        with path.open("x") as file:
            file.write(secrets.token_hex(48))
        path.chmod(0o600)
    except FileExistsError:
        pass
    return path.read_text().strip()


for key in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GROQ_API_KEY", "GROQ_MODEL", "PUBLIC_URL"):
    app.config[key] = os.getenv(key, "")
app.config["GROQ_MODEL"] = app.config["GROQ_MODEL"] or "openai/gpt-oss-20b"
app.config["PUBLIC_URL"] = app.config["PUBLIC_URL"] or os.getenv("RENDER_EXTERNAL_URL") or "http://localhost:5000"
app.config.update(SECRET_KEY=os.getenv("SECRET_KEY") or local_secret(), MAX_CONTENT_LENGTH=12 * 1024 * 1024,
                  PERMANENT_SESSION_LIFETIME=timedelta(days=30), SESSION_REFRESH_EACH_REQUEST=False,
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=app.config["PUBLIC_URL"].startswith("https://"))
app.config["PIQUES_ALLOW_DEMO"] = os.getenv("PIQUES_ALLOW_DEMO", "1") == "1"
app.config["PIQUES_GMAIL_SEND"] = os.getenv("PIQUES_GMAIL_SEND", "0") == "1"
lock = RLock()
search_lock = Lock()

def google_session_cipher():
    key = hmac.digest(app.secret_key.encode(), b"piques:google-refresh-cookie:v1", "sha256")
    return Fernet(base64.urlsafe_b64encode(key))


def remember_google_session(refresh_token):
    if refresh_token:
        session["google_refresh"] = google_session_cipher().encrypt(refresh_token.encode()).decode()
        session.permanent = True


def google_headers():
    if "google_headers" not in g:
        refresh_token = ""
        if encrypted := session.get("google_refresh"):
            try:
                ttl = int(app.permanent_session_lifetime.total_seconds())
                refresh_token = google_session_cipher().decrypt(encrypted.encode(), ttl=ttl).decode()
            except InvalidToken:
                pass
        token = drive_token(app.config, instance, session["sid"], refresh_token)
        if token.get("refresh_token") != refresh_token:
            remember_google_session(token.get("refresh_token"))
        g.google_headers = {"Authorization": "Bearer " + token["access_token"]}
    return g.google_headers


def now():
    return datetime.now(ZoneInfo("America/Montevideo"))


def field(key, length=400):
    return request.form.get(key, "").strip()[:length]


def configured():
    return bool(app.config["GOOGLE_CLIENT_ID"] and app.config["GOOGLE_CLIENT_SECRET"])


def load_state():
    if "state" not in g:
        if session.get("mode") == "demo":
            g.path = instance / (session["sid"] + ".json")
            g.state = json.loads(g.path.read_text()) if g.path.exists() else default_state(True)
        else:
            g.store = DriveStore(google_headers())
            g.state = g.store.load() or default_state()
        g.state.setdefault("contacts", {})
        g.state.setdefault("applications", {})
    return g.state


@contextmanager
def edit_state():
    with lock:
        g.pop("state", None)
        state = load_state()
        yield state
        if session["mode"] == "demo":
            temp = g.path.with_suffix(".tmp")
            temp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            temp.replace(g.path)
        else:
            g.store.save(state)


@app.before_request
def require_session():
    if request.endpoint == "health":
        return None
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(24)
    if request.method == "POST" and not secrets.compare_digest(session["csrf"], request.form.get("csrf", "")):
        abort(400)
    if request.endpoint not in {"static", "landing", "demo", "login", "callback"} and not session.get("sid"):
        return redirect(url_for("landing"))


@app.context_processor
def shared():
    return {"levels": LEVELS, "modes": MODES, "rules": RULES, "interests": INTEREST, "tags": DETAIL_TAGS,
            "csrf": session.get("csrf"), "is_demo": session.get("mode") == "demo",
            "ai_ready": bool(app.config["GROQ_API_KEY"]), "safe_url": safe_url,
            "catalogs": CATALOGS, "current_choices": current_choices, "multiple_fields": MULTIPLE_FIELDS, "role_aliases": ROLE_ALIASES}


@app.errorhandler(IntegrationError)
def failed(error):
    return render_template("forms.html", page="error", error=str(error)), 502


@app.errorhandler(GoogleSessionExpired)
def google_session_expired(error):
    if session.get("mode") == "google" and session.get("sid"):
        remove_token(instance, session["sid"])
    session.clear()
    flash(str(error))
    return redirect(url_for("landing"), code=303)


@app.errorhandler(413)
def too_big(_error):
    return render_template("forms.html", page="error", error="El archivo supera los 12 MB."), 413


@app.get("/healthz")
def health():
    return {"status": "ok"}


@app.get("/")
def landing():
    if session.get("sid"):
        return redirect(url_for("offers"))
    return render_template("forms.html", page="landing", google_ready=configured(), allow_demo=app.config["PIQUES_ALLOW_DEMO"])


@app.post("/demo")
def demo():
    if not app.config["PIQUES_ALLOW_DEMO"]:
        abort(404)
    if not session.get("sid"):
        session.update(mode="demo", sid=uuid4().hex, account="Modo demo")
    return redirect(url_for("offers"))


@app.get("/google")
def login():
    if not configured():
        flash("Configurá las credenciales de Google para iniciar sesión.")
        return redirect(url_for("landing"))
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    session.update(oauth_state=state, oauth_verifier=verifier, oauth_time=now().timestamp())
    scopes = ["openid", "email", "profile", DRIVE_SCOPE]
    if app.config["PIQUES_GMAIL_SEND"]:
        scopes.append(GMAIL_SCOPE)
    params = {"client_id": app.config["GOOGLE_CLIENT_ID"], "redirect_uri": callback_url(), "response_type": "code",
              "scope": " ".join(scopes), "access_type": "offline", "prompt": "consent",
              "state": state, "code_challenge": challenge, "code_challenge_method": "S256"}
    return redirect("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params))


def callback_url():
    return app.config["PUBLIC_URL"].rstrip("/") + "/oauth/callback"


@app.get("/oauth/callback")
def callback():
    expected = session.pop("oauth_state", "")
    verifier = session.pop("oauth_verifier", "")
    started = session.pop("oauth_time", 0)
    if (not expected or not secrets.compare_digest(expected, request.args.get("state", ""))
            or now().timestamp() - started > 600 or not request.args.get("code")):
        flash("Google no completó el acceso. Volvé a intentarlo.")
        return redirect(url_for("landing"))
    token = token_request(app.config, grant_type="authorization_code", redirect_uri=callback_url(),
                          code=request.args["code"], code_verifier=verifier)
    if DRIVE_SCOPE not in token.get("scope", "").split():
        flash("Para sincronizar, habilitá el permiso de Drive al acceder con Google.")
        return redirect(url_for("landing"))
    user = ask_google("GET", "https://openidconnect.googleapis.com/v1/userinfo",
                      headers={"Authorization": "Bearer " + token["access_token"]})
    sid = uuid4().hex
    save_token(instance, sid, token)
    if session.get("mode") == "google":
        remove_token(instance, session["sid"])
    session.clear()
    session.update(sid=sid, mode="google", account=user.get("name") or user.get("email", "Cuenta de Google"),
                   email=user.get("email", ""), gmail_send=GMAIL_SCOPE in token.get("scope", "").split())
    remember_google_session(token.get("refresh_token"))
    return redirect(url_for("offers"))


@app.post("/salir")
def logout():
    if session["mode"] == "google":
        remove_token(instance, session["sid"])
    session.clear()
    return redirect(url_for("landing"))


@app.get("/ofertas")
def offers():
    state = load_state()
    filters = request.args
    selected = {rubro for rubro in filters.getlist("rubro") if rubro in state["rubros"]}
    active = state["rubros"].get(next(iter(selected))) if len(selected) == 1 else None
    run_id = filters.get("run", "")
    current_run = None
    if run_id:
        current_run = next((run for run in reversed(state["runs"]) if run.get("id") == run_id), None)
        if current_run is None:
            abort(404)
    run_jobs = {job["id"] for job in current_run["results"] if isinstance(job, dict) and job.get("id")} if current_run else None
    rows = []
    since, until = day(filters.get("since")), day(filters.get("until"))
    single_currency = sum(bool(item) for item in filters.getlist("currency")) == 1
    for record in state["jobs"].values():
        if run_jobs is not None and record["id"] not in run_jobs:
            continue
        if selected and not selected.intersection(record["rubros"]):
            continue
        level = record["seniority"] if record["seniority"] != "Sin especificar" else record["inferred"] or "Sin especificar"
        values = {"mode": record["mode"], "level": level, "interest": record["interest"],
                  "currency": record["currency"] if record["salary_value"] is not None else "", "eligibility": record["eligibility"]}
        if any(filters.getlist(key) and any(filters.getlist(key)) and value not in filters.getlist(key) for key, value in values.items()):
            continue
        if (places := filters.getlist("location")) and any(places) and not any(place and location_matches(record, place) for place in places):
            continue
        if (tags := filters.getlist("tag")) and any(tags) and not set(tags).intersection(record["tags"]):
            continue
        if filters.get("q") and norm(filters["q"]) not in norm(record["title"] + " " + record["company"]):
            continue
        if since or until:
            published = day(record["date"])
            if not published or (since and published < since) or (until and published > until):
                continue
        if (minimum := filters.get("salary", type=int)) is not None:
            if single_currency and (record["salary_value"] is None or record["salary_value"] < minimum):
                continue
        match, checks = assess(record, state["profile"])
        rows.append({**record, "match": match, "level": level,
                     "tip": model_text(offer_tip(record, checks, now().date())), "closing": closing_label(record, now().date())})
    prefs = profile_search(state)
    order = filters.get("sort") or prefs["priority"]
    def order_key(row):
        score = row.get("ai_score")
        fit = (score if score is not None else row.get("discovery_score") if row.get("discovery_score") is not None else row["match"] or 0, score is not None)
        priority = (0, 0) if order == "encaje" else preference_rank(row, {**prefs, "priority": order})
        return ("Por revisar" not in row.get("tags", []), *priority, *fit, row["date"])

    if order == "fecha":
        rows.sort(key=lambda row: row["date"], reverse=True)
    elif order == "sueldo" and single_currency:
        rows.sort(key=lambda row: row["salary_value"] or -1, reverse=True)
    else:
        rows.sort(key=order_key, reverse=True)
    visible_groups = {group for job in state["jobs"].values() for group in job["rubros"]} | set(prefs["groups"])
    # Stable location catalog: selected legacy/custom filters remain selectable,
    # but raw LinkedIn/Indeed locations never populate the menu.
    locations = list(dict.fromkeys([*LOCATION_FILTERS, *prefs["locations"], *(value for value in filters.getlist("location") if value)]))
    view = "lista" if filters.get("view") == "lista" else "tarjetas"
    total = len(rows)
    show_all = filters.get("show") == "all" or view == "lista" or bool(getattr(g, "static_preview", False))
    limit = total if show_all else max(24, filters.get("show", 24, type=int))
    shown = rows[:limit]
    def results_url(**changes):
        args = {key: filters.getlist(key) for key in filters if key not in {"show", "view"}}
        args.update(changes)
        return url_for("offers", **args)
    return render_template("offers.html", state=state, jobs=shown, filters=filters, active=active,
                           current_run=current_run, preferences=prefs, visible_groups=visible_groups, locations=locations, order=order,
                           total=total, view=view, shown=len(shown),
                           more_url=results_url(view="tarjetas", show=limit+24, _anchor="offer-"+rows[limit]["id"]) if limit < total else "",
                           list_url=results_url(view="lista", show="all", _anchor="results-title"),
                           cards_url=results_url(view="tarjetas", _anchor="results-title"))


@app.route("/buscar", methods=["GET", "POST"])
def search():
    if request.method == "GET":
        return redirect(url_for("profile", _anchor="preferencias"))
    state = load_state()
    config = profile_search(state)
    if field("action") == "google":
        groups = config["groups"].values()
        expressions = [*config["roles"], *(group["name"] for group in groups)]
        terms = " OR ".join(f'"{term.replace(chr(34), "")}"' for term in expressions[:6])
        places = " OR ".join(f'"{place.replace(chr(34), "")}"' for place in (config["locations"] or config["countries"])[:5])
        dates = [f"after:{config['date_from']}" if config["date_from"] else "",
                 f"before:{config['date_to']}" if config["date_to"] else ""]
        query = " ".join(part for part in (f"({terms})" if terms else "", "empleo OR vacante",
                                          f"({places})" if places else "", *dates,
                                          f"({official_search_sites()})") if part)
        response = redirect("https://www.google.com/search?" + urlencode({"q": query}), code=303)
        response.headers["Referrer-Policy"] = "no-referrer"
        return response
    if not (config["roles"] or config["skills"] or config["groups"]):
        flash("Elegí al menos un cargo, una habilidad o un rubro para buscar.")
        return redirect(url_for("profile", _anchor="preferencias"), code=303)
    professional_profile = state["profile"]
    del state
    return run_search(professional_profile, config)


def profile_search(state):
    profile = state["profile"]
    groups = {identifier: state["rubros"][identifier] for identifier in current_choices(profile, "search_rubros")
              if identifier in state["rubros"]}
    return {"roles": current_choices(profile, "target"), "skills": current_choices(profile, "skills"),
            "locations": [place for place in current_choices(profile, "location") if place not in CATALOGS["country"]],
            "countries": current_choices(profile, "country"),
            "seniorities": current_choices(profile, "seniority"), "work_modes": current_choices(profile, "work_mode"),
            "groups": groups, "priority": choice(profile.get("priority"), ("encaje", "seniority", "location"), "encaje"),
            "date_from": profile.get("date_from", ""), "date_to": profile.get("date_to", "")}


def memory_stats():
    # Linux/Render: current RSS and memory usage for the whole container.
    stats = {}
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                stats["rss_mib"] = round(int(line.split()[1]) / 1024, 1)
                break
    except (OSError, ValueError, IndexError):
        pass
    for path in ("/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory/memory.usage_in_bytes"):
        try:
            stats["container_mib"] = round(int(Path(path).read_text()) / 1024**2, 1)
            break
        except (OSError, ValueError):
            pass
    try:
        import resource
        stats["child_peak_rss_mib"] = round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024, 1)
    except ImportError:
        pass
    return stats


def compact_result(record):
    # History is a list of references, not another copy of every description.
    return {key: record[key] for key in ("id", "title", "company", "url", "date", "discovery_score", "ai_score") if key in record}


def run_search(professional_profile, config):
    if not search_lock.acquire(blocking=False):
        flash("Ya hay una búsqueda en curso. Esperá a que termine antes de volver a buscar.")
        return redirect(url_for("offers"), code=303)
    try:
        # Reload under edit_state when results are saved; avoid retaining
        # the previous Drive JSON during the portal scan.
        g.pop("state", None)
        app.logger.info("Search started %s", memory_stats())
        return perform_search(professional_profile, config)
    finally:
        app.logger.info("Search finished %s", memory_stats())
        search_lock.release()


def perform_search(professional_profile, config):
    if session["mode"] == "demo":
        found = [{**job, "rubros": [group]} for group in config["groups"] or ("dev", "data", "automation")
                 for job in demo_jobs(group)
                 if (not config["date_from"] or job["date"] >= config["date_from"])
                 and (not config["date_to"] or job["date"] <= config["date_to"])]
        meta = {"model": "Demo", "version": 1, "prompt": "", "queries": [], "sources": []}
    else:
        try:
            found, meta = discover_jobs(config)
        except IntegrationError as exc:
            flash(str(exc))
            return redirect(url_for("profile", _anchor="preferencias"), code=303)
        if found and not app.config["GROQ_API_KEY"]:
            flash("Se usaron filtros. El análisis de IA todavía no está configurado en el servidor.")
        # Remember local matches before IA can revise their classification.
        for job in found:
            job["local_related"] = job.get("search_related", True)
        try:
            # Evaluate the strongest candidates plus a few adjacent jobs;
            # keep the rest of the relevant deterministic shortlist.
            direct = [job for job in found if job.get("search_related")]
            adjacent = [job for job in found if not job.get("search_related")]
            shortlist = [*direct[:12], *adjacent[:4]]
            analyzed = 0
            for offset in range(0, len(shortlist), 8):
                try:
                    analyzed += evaluate_jobs(app.config, shortlist[offset:offset+8], professional_profile, config)
                except IntegrationError as exc:
                    flash(f"{exc} Se conservó la preselección de las ofertas no evaluadas.")
                    break
            if analyzed:
                meta.update(model=app.config["GROQ_MODEL"], prompt=ANALYSIS_PROMPT, analyzed=analyzed)
        except IntegrationError as exc:
            flash(f"{exc} Se guardaron las ofertas con el orden de los filtros.")
        # IA helps prioritize rather than silently deleting search matches.
        found = [job for job in found if job.get("search_related", True) or job.get("local_related") or job.get("portal_match")]
        for job in found:
            if not job.get("search_related", True):
                job["tags"] = list(dict.fromkeys([*job.get("tags", []), "Por revisar"]))
                job["tag_reason"] = "Coincidencia de búsqueda con encaje no confirmado." + (" " + job["tag_reason"] if job.get("tag_reason") else "")
        if meta.get("unavailable"):
            flash("Algunas fuentes no respondieron por completo. Se usaron las disponibles.")
    run_id = uuid4().hex
    with edit_state() as current:
        records = [record for item in found if (record := upsert(current, item, ""))]
        current["runs"].append({"id": run_id, "at": now().isoformat(), "filters": config, **meta,
                                "results": [compact_result(record) for record in records]})
    flash(f"Se guardó la búsqueda con {len(records)} ofertas." if records else "Se guardó la búsqueda. No se encontraron ofertas afines en las fuentes consultadas.")
    return redirect(url_for("offers", run=run_id), code=303)


@app.get("/sugerencias/<identifier>")
def suggestions(identifier):
    markup = next((run.get("suggestions") for run in load_state()["runs"] if run["id"] == identifier), "")
    if not isinstance(markup, str) or not markup:
        abort(404)
    return ("<!doctype html><html lang='es'><meta charset='utf-8'><title>Sugerencias de Google</title>"
            "<base target='_blank'>" + markup + "</html>",
            {"Content-Security-Policy": "sandbox allow-popups; default-src 'none'; style-src 'unsafe-inline'; img-src data: https:; frame-ancestors 'self'",
             "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


@app.get("/historial")
def history():
    return render_template("forms.html", page="history", state=load_state())


@app.route("/rubros", methods=["GET", "POST"])
def categories():
    state = load_state()
    if request.method == "POST":
        name = field("name", 80)
        key = field("id", 40)
        if not name:
            abort(400)
        with edit_state() as current:
            if key and key not in current["rubros"]:
                abort(404)
            current["rubros"][key or uuid4().hex] = {"name": name, "terms": field("terms", 800),
                "levels": {level: choice(field(f"level_{i}"), RULES, "Incluir") for i, level in enumerate(LEVELS)}}
        flash("Rubro guardado.")
        return redirect(url_for("categories"))
    return render_template("forms.html", page="categories", state=state)


@app.route("/perfil", methods=["GET", "POST"])
def profile():
    state = load_state()
    previous = state["profile"]
    if request.method == "GET":
        return render_template("forms.html", page="profile", profile=previous, rubros=state["rubros"])
    values = {key: field(key, limit) for key, limit in (("name", 150), ("summary", 6000), ("cv", 22000))}
    for key, options in CATALOGS.items():
        if key not in request.form.getlist("picker_present"):
            values[key] = previous.get(key, "")
            continue
        legacy = current_choices(previous, key)
        picks = []
        for option in dict.fromkeys(value.strip() for value in request.form.getlist(key)):
            custom = key in {"target", "skills", "location"} and 1 <= len(option) <= 80 and not any(c in option for c in ",\r\n")
            if option and (option in options or option in legacy or custom):
                picks.append(option)
        values[key] = ", ".join(picks[:30]) if key in MULTIPLE_FIELDS else next(iter(picks), "")
    file = request.files.get("cv_file")
    if file and file.filename:
        try:
            if file.filename.lower().endswith(".pdf"):
                from pypdf import PdfReader
                document = PdfReader(file.stream)
                values["cv"] = "\n".join(page.extract_text() or "" for page in document.pages[:20])[:22000].strip()
            elif file.filename.lower().endswith(".txt"):
                values["cv"] = file.read().decode("utf-8-sig")[:22000].strip()
            else:
                raise ValueError("extension")
            if not values["cv"]:
                raise ValueError("empty")
        except Exception:
            flash("No pude extraer texto. Usá un PDF con texto seleccionable, un TXT o pegá el contenido.")
            return render_template("forms.html", page="profile", profile={**previous, **values}, rubros=state["rubros"]), 400
        values["cv_name"] = Path(file.filename).name[:180]
    if values["cv"] and (values["cv"] != previous.get("cv") or (file and file.filename)):
        for key, suggested in suggest_choices(values["cv"]).items():
            if suggested and not values.get(key):
                values[key] = suggested
    from_raw, to_raw = field("date_from", 10), field("date_to", 10)
    start, end = day(from_raw), day(to_raw)
    values.update(date_from=from_raw, date_to=to_raw,
                  priority=choice(field("priority"), ("encaje", "seniority", "location"), "encaje"),
                  search_rubros=", ".join(dict.fromkeys(
                      group for group in request.form.getlist("search_rubros") if group in state["rubros"]
                  )))
    if (from_raw and not start) or (to_raw and not end) or (start and end and start > end):
        flash("Revisá el rango de fechas. Desde debe ser anterior o igual a Hasta.")
        return render_template("forms.html", page="profile", profile={**previous, **values}, rubros=state["rubros"]), 400
    with edit_state() as current:
        chosen = current_choices(values, "search_rubros")
        for name in field("new_rubros", 800).split(","):
            name = name.strip()[:80]
            if not name:
                continue
            identifier = next((identifier for identifier, group in current["rubros"].items()
                               if norm(group["name"]) == norm(name)), None)
            if not identifier:
                identifier = uuid4().hex
                current["rubros"][identifier] = {"name": name, "terms": name,
                                                  "levels": dict.fromkeys(LEVELS, "Incluir")}
            chosen.append(identifier)
        values["search_rubros"] = ", ".join(dict.fromkeys(chosen))
        current["profile"].update(values)
    flash("Perfil guardado.")
    config = profile_search(current)
    if config["roles"] or config["skills"] or config["groups"]:
        professional_profile = current["profile"]
        del current, state
        return run_search(professional_profile, config)
    flash("Elegí un cargo, una habilidad o un rubro para empezar a buscar.")
    return redirect(url_for("profile", _anchor="preferencias"), code=303)


@app.route("/oferta/<identifier>", methods=["GET", "POST"])
def detail(identifier):
    state = load_state()
    job = state["jobs"].get(identifier)
    if not job:
        abort(404)
    if request.method == "POST":
        action = field("action")
        generated = None
        if action == "draft":
            if session["mode"] == "demo":
                generated = {"cv": "Destacá los proyectos y las tareas del perfil que se relacionan con el cargo.",
                             "message": f"Hola, me interesa el puesto de {job['title']}. Quedo a disposición para conversar sobre el rol.",
                             "fit": "Borrador de muestra. Podés editarlo antes de usarlo."}
            elif app.config["GROQ_API_KEY"]:
                generated = application_draft(app.config, job, state["profile"])
            else:
                flash("El servidor todavía no tiene disponible la redacción asistida.")
                return redirect(url_for("detail", identifier=identifier), code=303)
        with edit_state() as current:
            record = current["jobs"][identifier]
            if action == "save":
                record.update(interest=choice(field("interest"), INTEREST, INTEREST[0]), note=field("note", 8000),
                              tags=[tag for tag in DETAIL_TAGS if tag in request.form.getlist("tags")],
                              tag_reason=field("tag_reason", 600))
            elif action == "draft":
                record["draft"] = {key: str(generated.get(key, ""))[:8000] for key in ("cv", "message", "fit")}
            elif action == "save-draft":
                record["draft"] = {key: field(key, 8000) for key in ("cv", "message", "fit")}
            elif action == "track":
                application_record(current, record)
                return redirect(url_for("tracking", section="applications"))
            else:
                abort(400)
        flash("Cambios guardados.")
        return redirect(url_for("detail", identifier=identifier))
    match, checks = assess(job, state["profile"])
    criteria = match_breakdown(job.get("ai_criteria"))
    return render_template(
        "forms.html", page="detail", job=job, match=match, checks=checks,
        tip=model_text(offer_tip(job, checks, now().date())), closing=closing_label(job, now().date()),
        criteria=criteria, weights=ENCAJE_CRITERIA, statuses=ENCAJE_STATUS,
        assessed=sum(item["status"] != "unknown" for item in criteria.values()),
        description=description_blocks(job.get("description") or ""),
    )


def application_record(state, job):
    for entry in state["applications"].values():
        if entry.get("offer_id") == job["id"]:
            return entry
    entry = {"offer_id": job["id"], "company": job["company"], "role": job["title"], "url": job["url"],
             "kind": job["kind"], "source": job["source"], "added": now().date().isoformat(), "status": "Por postular"}
    state["applications"][uuid4().hex] = entry
    return entry


@app.route("/oferta/<identifier>/correo", methods=["GET", "POST"])
def application_mail(identifier):
    state = load_state()
    job = state["jobs"].get(identifier)
    if not job:
        abort(404)
    can_send = bool(app.config["PIQUES_GMAIL_SEND"] and session.get("gmail_send") and session.get("mode") == "google")
    values = {"recipient": job.get("contact_email", ""),
              "subject": job.get("mail_subject") or f"Postulación — {job['title']}",
              "body": job["draft"].get("message", "")}
    if request.method == "POST":
        values = {key: field(key, 8000 if key == "body" else 254) for key in values}
        action = field("action")
        try:
            message, attached = application_email(**values, upload=request.files.get("attachment"),
                                                  sender=session.get("email", ""))
            if action == "download":
                message["X-Unsent"] = "1"
                return send_file(BytesIO(message.as_bytes()), as_attachment=True, download_name="Postulacion.eml",
                                 mimetype="message/rfc822", max_age=0)
            if action != "send" or not can_send:
                abort(403)
            if not attached or request.form.get("confirm") != "yes":
                raise ValueError("Adjuntá tu CV en PDF y confirmá la revisión del correo.")
            send_with_gmail(instance, google_headers(), message, job["id"])
        except (ValueError, IntegrationError) as error:
            flash(str(error))
            return render_template("forms.html", page="mail", job=job, values=values, can_send=can_send), 400
        try:
            with edit_state() as current:
                record = current["jobs"][identifier]
                record["interest"] = "Postulada"
                entry = application_record(current, record)
                entry.update(email=values["recipient"], sent=now().date().isoformat(), status="Postulada")
        except IntegrationError:
            flash("Gmail confirmó el envío. Drive no pudo actualizar el registro de la postulación.")
        else:
            flash("Correo enviado y postulación registrada.")
        return redirect(url_for("detail", identifier=identifier))
    return render_template("forms.html", page="mail", job=job, values=values, can_send=can_send)


@app.route("/registro/<section>", methods=["GET", "POST"])
def tracking(section):
    if section not in ("contacts", "applications"):
        abort(404)
    fields = CONTACT_FIELDS if section == "contacts" else APPLICATION_FIELDS
    state = load_state()
    if request.method == "POST":
        identifier = field("id", 40)
        record = {key: field(key, 8000 if key in {"notes", "spark"} else 1000) for key, _ in fields}
        required = "name" if section == "contacts" else "company"
        if not record[required]:
            flash("Completá el nombre del contacto o la empresa.")
        else:
            with edit_state() as current:
                if identifier and identifier not in current[section]:
                    abort(404)
                current[section].setdefault(identifier or uuid4().hex, {}).update(record)
            flash("Registro guardado.")
        return redirect(url_for("tracking", section=section))
    term = norm(request.args.get("q", ""))
    records = {key: item for key, item in state[section].items() if term in norm(" ".join(str(v) for v in item.values()))}
    return render_template("forms.html", page="tracking", section=section, fields=fields, records=records,
                           item=state[section].get(request.args.get("edit", ""), {}))


@app.route("/excel", methods=["GET", "POST"])
def excel():
    if request.method == "POST":
        file = request.files.get("file")
        if not file or not file.filename.lower().endswith(".xlsx"):
            flash("Elegí un archivo .xlsx.")
            return redirect(url_for("excel"))
        try:
            imported = read_excel(file.stream)
            with edit_state() as current:
                for key, records in imported.items():
                    if key in {"contacts", "applications", "jobs", "rubros", "profile"}:
                        current[key].update(records)
                    elif key == "runs":
                        runs = {run["id"]: run for run in current["runs"]}
                        runs.update({run["id"]: run for run in records})
                        current["runs"] = list(runs.values())
                    else:
                        current[key] = records
        except (ValueError, KeyError, TypeError) as error:
            flash(f"No se importó el archivo. {error}")
        else:
            flash("Excel importado. Los registros existentes se combinaron por ID.")
        return redirect(url_for("excel"))
    if request.args.get("download") == "1":
        return send_file(BytesIO(write_excel(load_state())), as_attachment=True, download_name="Piques.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", max_age=0)
    return render_template("forms.html", page="excel")


if __name__ == "__main__":
    app.run(port=5000)

