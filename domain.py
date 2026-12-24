from datetime import date, timedelta
import re
import unicodedata
from urllib.parse import urlsplit

from integrations import canonical_link, link_id, safe_url, valid_email
from text_content import model_text


LEVELS = ["Trainee", "Junior", "Semi Senior", "Senior", "Lead", "Sin especificar"]
MODES = ["Remoto", "Híbrido", "Presencial", "Sin indicar"]
RULES = ["Priorizar", "Incluir", "Excluir"]
DETAIL_TAGS = ["Republicada", "Aviso genérico", "Bolsa de talento", "Posible fraude", "Posible spam", "Por revisar"]
INTEREST = ["Sin marcar", "Me interesa", "Postulada", "Descartada"]


ENCAJE_CRITERIA = {
    "role": ("Cargo y tareas", 40),
    "skills": ("Habilidades y requisitos", 30),
    "seniority": ("Nivel de experiencia", 15),
    "location": ("Ubicación y modalidad", 15),
}
ENCAJE_STATUS = {"match": ("Coincide", 1), "partial": ("Coincide en parte", .5),
                 "gap": ("Hay una brecha", 0), "unknown": ("Por confirmar", None)}


def match_breakdown(raw):
    if not isinstance(raw, dict):
        return {}
    criteria = {}
    for key in ENCAJE_CRITERIA:
        item = raw.get(key)
        if not isinstance(item, dict):
            continue
        status, reason = item.get("status"), item.get("reason")
        if isinstance(status, str) and status in ENCAJE_STATUS and isinstance(reason, str) and reason.strip():
            criteria[key] = {"status": status, "reason": model_text(reason)[:190]}
    return criteria


def ai_match_score(criteria):
    available = points = 0
    for key, item in criteria.items():
        fraction = ENCAJE_STATUS[item["status"]][1]
        if fraction is not None:
            weight = ENCAJE_CRITERIA[key][1]
            available += weight
            points += weight * fraction
    return round(points * 100 / available) if available else None


def day(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def norm(value):
    value = unicodedata.normalize("NFKD", str(value).casefold())
    return "".join(ch for ch in value if not unicodedata.combining(ch))


def choice(value, options, default):
    return value if value in options else default


def default_state(demo=False):
    profile = {key: "" for key in ("name", "skills", "summary", "target", "cv", "cv_name", "seniority", "work_mode", "date_from", "date_to", "priority", "search_rubros")}
    profile.update(location="Maldonado, Montevideo" if demo else "", country="Uruguay" if demo else "")
    rubros = {}
    if demo:
        for key, name, terms in [
            ("dev", "Desarrollo", "Desarrollador, Software Developer, Software Engineer, Backend, Frontend"),
            ("data", "Datos y ETL", "Data Analyst, Analista de Datos, Data Engineer, ETL"),
            ("automation", "Automatización", "RPA, Power Automate, Automatización de procesos"),
        ]:
            rubros[key] = {"name": name, "terms": terms, "levels": {level: "Priorizar" if level in ("Junior", "Trainee") else "Incluir" for level in LEVELS}}
    state = {"schema": 1, "profile": profile, "rubros": rubros, "jobs": {}, "runs": [], "preferences": {}}
    if demo:
        profile.update(name="Perfil de prueba", skills="Python, SQL, Power Automate Desktop, Git",
                       summary="Estudiante de Ingeniería en Computación. Automatización de tareas de back office y trabajo con planillas.",
                       target="Desarrollador backend", search_rubros="dev")
        for category in rubros:
            for item in demo_jobs(category):
                upsert(state, item, category)
    return state


def demo_jobs(rubro):
    samples = {
        "dev": [
            ("bruma", "Desarrollador Backend Junior", "Bruma Software", "Híbrido", "Montevideo, Uruguay", 2, "Junior",
             ["Python", "SQL", "Git", "Docker"], 2, "Publicado", "55.000–70.000 UYU / mes", 55000, []),
            ("faro", "Pasantía en desarrollo de software", "Faro Digital", "Presencial", "Maldonado, Uruguay", None, "Sin especificar",
             ["Git", "Estudiante de Ingeniería", "JavaScript"], 5, "Sin dato", "", None, []),
        ],
        "data": [
            ("delta", "Analista de Datos Jr.", "Delta Estudio", "Remoto", "Uruguay", None, "Junior", ["SQL", "Python", "Estadística"],
             3, "Sin dato", "", None, []),
            ("marea", "Data Engineer", "Marea Sistemas", "Remoto", "Latinoamérica", None, "Semi Senior", ["Python", "SQL", "Airflow"],
             6, "Publicado", "1.600–2.200 USD / mes", 1600, ["Republicada"]),
        ],
        "automation": [
            ("nube", "Analista de automatización RPA", "Nube Operaciones", "Remoto", "Uruguay", None, "Trainee",
             ["Power Automate Desktop", "Excel", "Python"], 1, "Sin dato", "", None, []),
            ("litoral", "Talento en automatización", "Litoral Tech", "Remoto", "Latinoamérica", None, "Sin especificar",
             ["Automatización", "Python"], 8, "Sin dato", "", None, ["Aviso genérico", "Bolsa de talento"]),
        ],
    }
    for key, title, company, mode, location, days, level, reqs, age, salary_type, salary, amount, tags in samples.get(rubro, []):
        yield {"id": "demo-" + key, "title": title, "company": company, "mode": mode, "location": location, "eligibility": "Compatible",
               "onsite_days": days, "seniority": level, "date": str(date.today() - timedelta(days=age)), "tags": tags,
               "tag_reason": "Aviso de ejemplo para mostrar la etiqueta." if tags else "",
               "requirements": [{"text": item, "type": "Obligatorio" if index < 2 else "Deseable"} for index, item in enumerate(reqs)],
               "salary_type": salary_type, "salary": salary, "salary_value": amount, "currency": "USD" if key == "marea" else "UYU",
               "kind": "Pasantía" if key == "faro" else "Tiempo completo", "status": "Abierta", "demo": True}


def upsert(state, raw, rubro):
    def string(key, limit=300):
        value = raw.get(key)
        return value.strip()[:limit] if isinstance(value, str) else ""

    url = safe_url(raw.get("url"))
    if not url and not raw.get("demo"):
        return None
    identifier = link_id(url) if url else raw["id"]
    title, company = string("title"), string("company")
    if not title or not company:
        return None
    # Preserve application IDs when a portal later exposes an official job URL.
    if url and identifier not in state["jobs"]:
        new_links = {canonical_link(link) for value in [url, raw.get("apply_url"), *(raw.get("sources") or [])]
                     if (link := safe_url(value))}
        for existing_id, existing in state["jobs"].items():
            existing_links = {canonical_link(link) for value in [existing.get("url"), existing.get("apply_url"), *existing.get("sources", [])]
                              if (link := safe_url(value))}
            if new_links & existing_links:
                identifier = existing_id
                break
    previous = state["jobs"].get(identifier, {})
    # Keep the employer link and description, without claiming current verification.
    if previous.get("status") == "Abierta" and raw.get("status") == "Sin verificar":
        raw = {**raw, "url": previous["url"], "apply_url": previous.get("apply_url", ""),
               "description": previous.get("description") or raw.get("description", ""),
               "requirements": previous.get("requirements") or raw.get("requirements", [])}
        url = previous["url"]
    if previous:
        raw = {**raw, "description": raw.get("description") or previous.get("description", ""),
               "requirements": raw.get("requirements") or previous.get("requirements", [])}
    date_options = [value for value in (day(previous.get("date")), day(raw.get("date"))) if value]
    onsite = raw.get("onsite_days")
    amount = raw.get("salary_value")
    salary_type = choice(raw.get("salary_type"), ["Publicado", "Estimado", "Laudo", "Sin dato"], "Sin dato")
    salary_source = safe_url(raw.get("salary_source"))
    if not string("salary") or (salary_type in {"Estimado", "Laudo"} and not salary_source):
        salary_type = "Sin dato"
    requirements = raw.get("requirements") if isinstance(raw.get("requirements"), list) else []
    requirements = [{"text": entry["text"].strip()[:400], "type": choice(entry.get("type"),
                     ["Obligatorio", "Deseable", "Por aclarar"], "Por aclarar")}
                    for entry in requirements[:30] if isinstance(entry, dict) and isinstance(entry.get("text"), str) and entry["text"].strip()]
    tags = raw.get("tags") if isinstance(raw.get("tags"), list) else []
    sources = raw.get("sources") if isinstance(raw.get("sources"), list) else []
    criteria = match_breakdown(raw.get("ai_criteria"))
    matched_groups = raw.get("rubros", [rubro] if rubro else [])
    job = {
        "id": identifier, "title": title, "company": company, "url": url, "apply_url": safe_url(raw.get("apply_url")),
        "source": "Ejemplo" if raw.get("demo") else urlsplit(url).hostname.removeprefix("www."),
        "sources": list(dict.fromkeys([*previous.get("sources", []), *(link for item in [previous.get("url"), *sources] if (link := safe_url(item)))]))[-12:],
        "location": string("location"), "mode": choice(raw.get("mode"), MODES, "Sin indicar"),
        "eligibility": choice(raw.get("eligibility"), ["Compatible", "Por confirmar", "Incompatible"], "Por confirmar"),
        "date": str(min(date_options)) if date_options else "", "onsite_days": onsite if type(onsite) is int and 0 <= onsite <= 7 else None,
        "seniority": choice(raw.get("seniority"), LEVELS, "Sin especificar"), "inferred": choice(raw.get("inferred"), LEVELS, ""),
        "reason": string("reason"), "status": choice(raw.get("status"), ["Abierta", "Cerrada", "Sin verificar"], "Sin verificar"),
        "salary": string("salary") if salary_type != "Sin dato" else "", "salary_type": salary_type,
        "salary_value": amount if salary_type in {"Publicado", "Estimado"} and type(amount) in (float, int) and 0 < amount < 10**10 else None,
        "currency": string("currency", 3).upper(), "salary_source": salary_source, "requirements": requirements,
        "tags": list(dict.fromkeys(tag for tag in tags if tag in DETAIL_TAGS)), "tag_reason": string("tag_reason", 600),
        "kind": string("kind"), "description": string("description", 12000), "demo": bool(raw.get("demo")),
        "ai_criteria": criteria,
        "discovery_score": raw["discovery_score"] if type(raw.get("discovery_score")) is int and 0 <= raw["discovery_score"] <= 100 else previous.get("discovery_score"),
        "ai_score": ai_match_score(criteria),
        "ai_reason": string("ai_reason", 260),
        "tip": string("tip", 220) or previous.get("tip", ""),
        "deadline": str(parsed_deadline) if (parsed_deadline := day(raw.get("deadline"))) else "",
        "deadline_time": string("deadline_time", 5) if re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", string("deadline_time")) else "",
        "contact_email": valid_email(string("contact_email")) or previous.get("contact_email", ""),
        "mail_subject": " ".join(string("mail_subject").splitlines()) or previous.get("mail_subject", ""),
        "rubros": list(dict.fromkeys([*previous.get("rubros", []), *(group for group in matched_groups if group in state["rubros"])])),
        "interest": previous.get("interest", INTEREST[0]), "note": previous.get("note", ""), "draft": previous.get("draft", {}),
    }
    state["jobs"][identifier] = job
    return job


def assess(job, profile):
    profile_text = norm(" ".join(profile.get(field, "") for field in ("skills", "summary", "cv")))
    if not profile_text.strip():
        return None, [{**req, "evidence": "Sin evaluar"} for req in job["requirements"]]
    total = covered = 0
    checks = []
    for req in job["requirements"]:
        term = norm(req["text"])
        matched = bool(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", profile_text))
        weight = 2 if req["type"] == "Obligatorio" else 1
        total += weight
        covered += weight if matched else 0
        checks.append({**req, "evidence": "Coincidencia textual" if matched else "Revisar en el perfil"})
    return (round(covered / total * 100) if total else None), checks


def offer_tip(job, checks, today):
    if job["status"] == "Cerrada" or ((deadline := day(job.get("deadline"))) and deadline < today):
        return "El plazo ya pasó. Si te interesa la empresa, guardá el contacto para próximos llamados."
    if "Bolsa de talento" in job["tags"]:
        return "Consultá si hay una vacante concreta antes de preparar un CV para este aviso."
    if job["eligibility"] == "Incompatible":
        return "La ubicación figura fuera del alcance de tu búsqueda. Confirmala antes de dedicarle tiempo."
    if job["mode"] == "Híbrido" and job["onsite_days"] is None:
        return "Preguntá cuántos días por semana piden ir a la oficina."
    if job["mode"] == "Remoto" and job["eligibility"] == "Por confirmar":
        return "Confirmá si aceptan candidaturas desde tu país antes de preparar la postulación."
    if job.get("tip"):
        return job["tip"]
    matched = next((check["text"] for check in checks if check["evidence"] == "Coincidencia textual"), "")
    if matched:
        return f"Destacá un proyecto o tarea donde hayas usado {matched[:80].rstrip('.')} y contá qué resolviste."
    if job.get("contact_email"):
        return "La postulación es por correo. Revisá la referencia del aviso antes de enviar el CV."
    return "Revisá el aviso y elegí una experiencia concreta que puedas relacionar con las tareas del puesto."


def closing_label(job, today):
    deadline = day(job.get("deadline"))
    if not deadline:
        return ""
    delta = (deadline - today).days
    if delta < 0:
        return f"Cerró el {deadline:%d/%m}"
    if delta == 0:
        time = job.get("deadline_time")
        return f"Cierra hoy a las {time}" if time else "Cierra hoy"
    return f"Cierra el {deadline:%d/%m}"

