"""Read published job boards without sending search criteria or profiles to them."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html import unescape
import re

import requests

from domain import day, norm
from integrations import IntegrationError, official_job_url
from profile_catalog import contains_term, current_choices, role_terms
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
    country = norm(rules.get("country", ""))
    place = norm(rules.get("location", ""))
    location = norm(job["location"])
    title = norm(job["title"])
    if not (place or country) or not location:
        return "Por confirmar"
    if job["mode"] != "Remoto":
        target = place or country
        return "Compatible" if contains_term(location, target) else "Incompatible"
    region = f"{location} {title}"
    if country and contains_term(region, country):
        return "Compatible"
    if country in LATAM and any(contains_term(region, term) for term in ("latam", "latin america", "latinoamerica", "south america")):
        return "Compatible"
    if country and any(contains_term(region, term) for term in LATAM):
        return "Incompatible"
    return "Por confirmar"


def discover_jobs(rules, today, profile):
    with ThreadPoolExecutor(max_workers=len(BOARDS)) as pool:
        feeds = list(pool.map(fetch_board, BOARDS))
    sources = [endpoint for endpoint, rows in feeds if rows is not None]
    if not sources:
        raise IntegrationError("Las bolsas oficiales no respondieron. Podés abrir la búsqueda en Google desde esta pantalla.")
    terms = [part.strip() for part in rules["terms"].split(",") if part.strip()]
    skills = [part.strip() for part in rules.get("skills", "").split(",") if part.strip()]
    preferred_levels = set(current_choices(profile, "seniority"))
    if rules["strategy"] == "primer-empleo":
        preferred_levels.update(("Trainee", "Junior"))
    modes = [rules["mode"]] if rules["mode"] else current_choices(profile, "work_mode")
    cutoff = today - timedelta(days=int(rules["days"]))
    ranked = []
    seen = set()
    for _, rows in feeds:
        for job in rows or []:
            if job["url"] in seen or (job["date"] and (published := day(job["date"])) and published < cutoff):
                continue
            if modes and job["mode"] not in (*modes, "Sin indicar"):
                continue
            job["eligibility"] = geography(job, rules)
            if job["eligibility"] == "Incompatible":
                continue
            title = norm(job["title"])
            body = " ".join(norm(job["description"]).split())
            title_hit = any(contains_term(title, alias) for term in terms for alias in role_terms(term))
            skill_hits = sum(contains_term(title, skill) or contains_term(body, skill) for skill in skills)
            role_in_body = any(contains_term(body[:4500], alias) for term in terms for alias in role_terms(term))
            related = title_hit or role_in_body or ((rules["strategy"] == "habilidades" or rules.get("semantic")) and skill_hits)
            if (terms or skills) and not related:
                continue
            policy = rules["levels"].get(job["seniority"], "Incluir")
            if policy == "Excluir":
                continue
            priority = job["seniority"] in preferred_levels or policy == "Priorizar"
            ranked.append(((priority, job["eligibility"] == "Compatible", title_hit, skill_hits, job["date"]), job))
            seen.add(job["url"])
    ranked.sort(key=lambda match: match[0], reverse=True)
    meta = {"prompt": "", "version": 1, "queries": [], "sources": sources, "suggestions": "",
            "model": "Bolsas oficiales", "unavailable": len(feeds) - len(sources)}
    return [job for _, job in ranked[:8]], meta
