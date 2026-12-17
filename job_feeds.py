"""Read published job boards without sending search criteria or profiles to them."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html import unescape
import re

import requests

from domain import day, norm
from integrations import IntegrationError, official_job_url
from profile_catalog import COUNTRIES, contains_term, role_terms
from text_content import posting_text


BOARDS = (
    ("Bluelight Consulting", "lever", "bluelightconsulting"),
    ("Coderio", "lever", "coderio"),
    ("Talentus Global", "lever", "TalentusGlobal"),
    ("Hire Hangar", "ashby", "hirehangar"),
    ("Moovx", "ashby", "moovx"),
    ("Truelogic", "ashby", "truelogic"),
    ("SunnyData", "ashby", "sunnydata"),
    ("Makai Labs", "ashby", "makai-labs"),
)
MODALITIES = {"remote": "Remoto", "hybrid": "Híbrido", "onsite": "Presencial", "on-site": "Presencial", "on site": "Presencial"}
LEVEL_WORDS = (
    ("Trainee", ("trainee", "intern", "internship", "pasantia", "practicante")),
    ("Junior", ("junior", "jr", "entry level", "entry-level", "associate")),
    ("Semi Senior", ("semi senior", "semi-senior", "semisenior", "ssr", "mid level", "mid-level")),
    ("Lead", ("lead", "principal", "staff")),
    ("Senior", ("senior", "sr")),
)
TALENT_POOLS = ("talent pool", "talent community", "talent network", "general application", "open application", "bolsa de talento")
LATAM = {"uruguay", "argentina", "brasil", "brazil", "chile", "colombia", "mexico", "peru", "ecuador", "paraguay",
         "bolivia", "venezuela", "costa rica", "panama", "guatemala", "honduras", "el salvador", "nicaragua", "republica dominicana"}


def clean_text(value):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", str(value or ""))).split())


def normalize_posting(provider, item, company):
    if provider == "ashby":
        if item.get("isListed") is False:
            return None
        title, url, apply = item.get("title", ""), item.get("jobUrl", ""), item.get("applyUrl", "")
        description = posting_text(item.get("descriptionHtml"), item.get("descriptionPlain"))
        location = ", ".join(dict.fromkeys(filter(None, [item.get("location"), *[
            office.get("location") for office in item.get("secondaryLocations") or [] if isinstance(office, dict)
        ]])))
        workplace = item.get("workplaceType") or ("Remote" if item.get("isRemote") else "")
        published = str(item.get("publishedAt") or "")[:10]
        kind = item.get("employmentType") or ""
    else:
        categories = item.get("categories") or {}
        title, url, apply = item.get("text", ""), item.get("hostedUrl", ""), item.get("applyUrl", "")
        description = posting_text(item.get("description"), item.get("descriptionPlain"))
        location = categories.get("location") or ""
        workplace = item.get("workplaceType") or ""
        timestamp = item.get("createdAt")
        published = datetime.fromtimestamp(timestamp / 1000, tz=timezone.utc).date().isoformat() if isinstance(timestamp, (int, float)) and 0 < timestamp < 4000000000000 else ""
        kind = categories.get("commitment") or ""
    if not title.strip() or not official_job_url(url) or any(term in norm(title) for term in TALENT_POOLS):
        return None
    provider_fields = item.get("lists") or []
    requirements = []
    for block in provider_fields:
        if not isinstance(block, dict):
            continue
        heading = clean_text(block.get("text"))
        body = posting_text(block.get("content"), "")
        if body:
            description = "\n\n".join(part for part in (description, f"## {heading}" if heading else "", body) if part)
        if not any(word in norm(heading) for word in ("requirement", "qualif", "requisit", "must have")):
            continue
        for line in re.findall(r"<li[^>]*>(.*?)</li>", block.get("content") or "", re.IGNORECASE | re.DOTALL):
            if text := clean_text(line)[:400]:
                requirements.append({"text": text, "type": "Por aclarar"})
    if provider == "lever" and (closing := posting_text(item.get("additional"), item.get("additionalPlain"))):
        description = "\n\n".join(part for part in (description, closing) if part)
    tag = next((level for level, words in LEVEL_WORDS if any(contains_term(norm(title), word) for word in words)), "Sin especificar")
    return {"title": title, "company": company, "url": url, "apply_url": apply if official_job_url(apply) else "",
            "sources": [url], "description": description[:12000], "requirements": requirements,
            "location": location, "mode": MODALITIES.get(workplace.casefold(), "Sin indicar"),
            "seniority": tag, "date": published, "kind": kind, "status": "Abierta"}


def fetch_board(board):
    company, provider, slug = board
    if provider == "ashby":
        endpoint = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
        params = {}
    else:
        endpoint = f"https://api.lever.co/v0/postings/{slug}"
        params = {"mode": "json"}
    try:
        response = requests.get(endpoint, params=params, timeout=(3, 7))
        response.raise_for_status()
        payload = response.json()
        items = payload.get("jobs", []) if provider == "ashby" and isinstance(payload, dict) else payload
        if not isinstance(items, list):
            return endpoint, None
        return endpoint, [job for item in items if isinstance(item, dict) and (job := normalize_posting(provider, item, company))]
    except (requests.RequestException, ValueError):
        return endpoint, None


def geography(job, rules):
    countries = tuple(map(norm, rules["countries"]))
    location = norm(job["location"])
    if not countries or not location:
        return "Por confirmar"
    if any(contains_term(location, country) for country in countries):
        return "Compatible"
    if job["mode"] == "Remoto" and set(countries) & LATAM:
        remote_region = f"{location} {norm(job['title'])}"
        if any(contains_term(remote_region, label) for label in ("latam", "latin america", "latinoamerica", "south america")):
            return "Compatible"
    if any(contains_term(location, country) for country in (*COUNTRIES, "usa", "brazil", "united states")):
        return "Incompatible"
    return "Por confirmar"


def preference_rank(job, rules):
    levels, places = rules["seniorities"], rules["locations"]
    seniority = next((len(levels) - i for i, level in enumerate(levels) if level == job["seniority"]), 0)
    location = next((len(places) - i for i, place in enumerate(places)
                     if contains_term(norm(job["location"]), place)), 0)
    if rules["priority"] == "location":
        return location, seniority
    if rules["priority"] == "seniority":
        return seniority, location
    return 0, 0


def discover_jobs(rules):
    with ThreadPoolExecutor(max_workers=len(BOARDS)) as pool:
        feeds = list(pool.map(fetch_board, BOARDS))
    sources = [endpoint for endpoint, rows in feeds if rows is not None]
    if not sources:
        raise IntegrationError("Las bolsas oficiales no respondieron. Podés volver a intentarlo o consultar Google desde tu perfil.")
    group_terms = {key: [term.strip() for term in group["terms"].split(",") if term.strip()] or [group["name"]]
                   for key, group in rules["groups"].items()}
    roles = {alias for role in rules["roles"] for alias in role_terms(role)}
    keywords = set(re.findall(r"[a-z0-9+#]{3,}", norm(" ".join([*roles, *[term for group in group_terms.values() for term in group]]))))
    keywords -= {"analista", "desarrollador", "ingeniero", "asistente", "para", "con", "the", "and"}
    start, end = day(rules["date_from"]), day(rules["date_to"])
    ranked = []
    seen = set()
    for _, rows in feeds:
        for job in rows or []:
            published = day(job["date"])
            if job["url"] in seen or ((start or end) and (not published or (start and published < start) or (end and published > end))):
                continue
            if rules["work_modes"] and job["mode"] not in (*rules["work_modes"], "Sin indicar"):
                continue
            job["eligibility"] = geography(job, rules)
            if job["eligibility"] == "Incompatible":
                continue
            title = norm(job["title"])
            body = " ".join(norm(job["description"]).split())
            combined = f"{title} {body[:6000]}"
            title_hit = any(contains_term(title, role) for role in roles)
            skill_hits = sum(contains_term(combined, skill) for skill in rules["skills"])
            role_in_body = any(contains_term(combined, role) for role in roles)
            job["rubros"] = [key for key, terms in group_terms.items() if any(contains_term(combined, term) for term in terms)]
            nearby = sum(contains_term(title, word) for word in keywords)
            job["search_related"] = bool(title_hit or skill_hits or role_in_body or job["rubros"] or nearby)
            priority = preference_rank(job, rules)
            ranked.append(((title_hit, bool(job["rubros"]), role_in_body, nearby, skill_hits, *priority, job["date"]), job))
            seen.add(job["url"])
    ranked.sort(key=lambda match: match[0], reverse=True)
    related = [job for _, job in ranked if job["search_related"]]
    wider = [job for _, job in ranked if not job["search_related"]]
    wider.sort(key=lambda job: (*preference_rank(job, rules), job["date"]), reverse=True)
    reserve = min(len(wider), 4)
    candidates = [*related[:10 - reserve], *wider[:reserve]]
    meta = {"prompt": "", "version": 1, "queries": [], "sources": sources, "suggestions": "",
            "model": "Bolsas oficiales", "unavailable": len(feeds) - len(sources)}
    return candidates, meta
