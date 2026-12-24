"""Read published job boards without sending search criteria or profiles to them."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from urllib.parse import urljoin
from zoneinfo import ZoneInfo
from html import unescape
import re

import requests

from domain import day, norm
from integrations import IntegrationError, canonical_link, official_job_url, safe_url
from profile_catalog import COUNTRIES, contains_term, role_terms, location_matches
from portal_search import fetch_portals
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
    ("Canonical", "greenhouse", "canonical"),
    ("CookUnity", "greenhouse", "cookunity"),
)
MODALITIES = {"remote": "Remoto", "hybrid": "Híbrido", "onsite": "Presencial", "on-site": "Presencial", "on site": "Presencial"}
LEVEL_WORDS = (
    ("Trainee", ("trainee", "intern", "internship", "pasantia", "practicante", "graduate", "new grad")),
    ("Junior", ("junior", "jr", "entry level", "entry-level", "early career", "associate")),
    ("Semi Senior", ("semi senior", "semi-senior", "semisenior", "ssr", "mid level", "mid-level")),
    ("Lead", ("lead", "principal", "staff")),
    ("Senior", ("senior", "sr")),
)
TALENT_POOLS = ("talent pool", "talent community", "talent network", "general application", "open application", "bolsa de talento")
LATAM = {"uruguay", "argentina", "brasil", "brazil", "chile", "colombia", "mexico", "peru", "ecuador", "paraguay",
         "bolivia", "venezuela", "costa rica", "panama", "guatemala", "honduras", "el salvador", "nicaragua", "republica dominicana"}


def clean_text(value):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", str(value or ""))).split())


def level_from_title(title):
    return next((level for level, words in LEVEL_WORDS if any(contains_term(norm(title), word) for word in words)), "Sin especificar")


def workplace_mode(workplace, location="", title=""):
    tag = MODALITIES.get(str(workplace).casefold())
    if tag:
        return tag
    text = norm(f"{location} {title}")
    if any(contains_term(text, term) for term in ("hybrid", "hibrido", "hibrida")):
        return "Híbrido"
    if any(contains_term(text, term) for term in ("remote", "remoto", "remota", "home based", "work from home", "desde casa")):
        return "Remoto"
    if any(contains_term(text, term) for term in ("onsite", "on-site", "presencial")):
        return "Presencial"
    return "Sin indicar"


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
    elif provider == "greenhouse":
        title, url, apply = item.get("title", ""), item.get("absolute_url", ""), ""
        description = posting_text(unescape(item.get("content") or ""), "")
        location = (item.get("location") or {}).get("name", "")
        workplace = ""
        # Greenhouse's updated_at is NOT a publication date.
        published = str(item.get("first_published") or "")[:10]
        kind = ""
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
    tag = level_from_title(title)
    return {"title": title, "company": company, "url": url, "apply_url": apply if official_job_url(apply) else "",
            "sources": [url], "description": description[:12000], "requirements": requirements,
            "location": location, "mode": workplace_mode(workplace, location, title),
            "seniority": tag, "date": published, "kind": kind, "status": "Abierta"}


def fetch_board(board):
    company, provider, slug = board
    if provider == "ashby":
        endpoint = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
        params = {}
    elif provider == "greenhouse":
        endpoint = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
        params = {"content": "true"}
    else:
        endpoint = f"https://api.lever.co/v0/postings/{slug}"
        params = {"mode": "json"}
    try:
        response = requests.get(endpoint, params=params, timeout=(3, 12))
        response.raise_for_status()
        payload = response.json()
        items = payload.get("jobs", []) if provider in ("ashby", "greenhouse") and isinstance(payload, dict) else payload
        if not isinstance(items, list):
            return endpoint, None
        return endpoint, [job for item in items if isinstance(item, dict) and (job := normalize_posting(provider, item, company))]
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        return endpoint, None


FING_URL = "https://www.fing.edu.uy/es/llamados"


def fetch_fing(today=None):
    """Read the official listing, including deadlines, without guessing publication dates."""
    from bs4 import BeautifulSoup
    today = today or datetime.now(ZoneInfo("America/Montevideo")).date()
    jobs = []
    try:
        for page in range(2):
            response = requests.get(FING_URL, params={"page": page} if page else {}, timeout=(3, 8))
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
            rows = soup.select(".view-content li.list-group-item")
            if not rows:
                break
            for row in rows:
                anchor = row.select_one("h4 a[href]")
                deadline = row.select_one(".views-field-field-fecha-de-fin-hora1 time")
                begins = row.select_one(".views-field-field-fecha time")
                if not anchor or not deadline:
                    continue
                try:
                    closing = datetime.fromisoformat(deadline["datetime"]).astimezone(ZoneInfo("America/Montevideo"))
                    opening = datetime.fromisoformat(begins["datetime"]).astimezone(ZoneInfo("America/Montevideo")).date() if begins else None
                except (KeyError, ValueError):
                    continue
                if closing.date() < today:
                    continue
                url = urljoin(FING_URL, anchor["href"])
                if not official_job_url(url) or not url.startswith("https://www.fing.edu.uy/es/node/"):
                    continue
                description = row.select_one(".views-field-field-textarea-opcional-2 .field-content")
                kind = row.select_one(".views-field-field-tipo-llamado .field-content")
                title = anchor.get_text(" ", strip=True)
                jobs.append({"title": title, "company": "Facultad de Ingeniería · Udelar",
                             "url": url, "apply_url": "", "sources": [url], "description": description.get_text(" ", strip=True) if description else "",
                             "requirements": [], "location": "Montevideo, Uruguay", "mode": "Sin indicar",
                             "seniority": "Sin especificar", "date": "", "deadline": closing.date().isoformat(),
                             "deadline_time": closing.strftime("%H:%M"), "kind": kind.get_text(" ", strip=True) if kind else "",
                             "status": "Abierta" if opening and opening <= today else "Sin verificar"})
            if not soup.select_one('a[rel="next"], .pager__item--next a'):
                break
        return FING_URL, jobs
    except (requests.RequestException, ValueError, ImportError):
        return FING_URL, jobs if jobs else None


def geography(job, rules):
    countries = tuple(map(norm, rules["countries"]))
    location = norm(job["location"])
    if not countries or not location:
        return "Por confirmar"
    if "uruguay" in countries and any(contains_term(location, city) for city in ("montevideo", "maldonado", "punta del este", "piriapolis", "canelones")):
        return "Compatible"
    if any(contains_term(location, country) for country in countries):
        return "Compatible"
    if job["mode"] == "Remoto" and set(countries) & LATAM:
        remote_region = f"{location} {norm(job['title'])}"
        if any(contains_term(remote_region, label) for label in ("latam", "latin america", "latinoamerica", "south america", "worldwide", "americas")):
            return "Compatible"
    if job["mode"] == "Remoto" and set(countries) & LATAM and any(contains_term(location, region) for region in ("emea", "europe", "north america", "apac", "asia pacific")):
        return "Incompatible"
    if any(contains_term(location, country) for country in (*COUNTRIES, "usa", "brazil", "united states", "united kingdom")):
        return "Incompatible"
    return "Por confirmar"


def preference_rank(job, rules):
    levels, places = rules["seniorities"], rules["locations"]
    seniority = next((len(levels) - i + 1 for i, level in enumerate(levels) if level == job["seniority"]), 1 if levels and job["seniority"] == "Sin especificar" else 0)
    location = next((len(places) - i for i, place in enumerate(places)
                     if location_matches(job, place)), 0)
    if rules["priority"] == "location":
        return location, seniority
    if rules["priority"] == "seniority":
        return seniority, location
    return 0, 0


def offer_links(job):
    return {canonical_link(url) for value in [job.get("url"), job.get("apply_url"), *job.get("sources", [])]
            if (url := safe_url(value))}


def fingerprint(job):
    location = norm(job.get("location", ""))
    cities = tuple(city for city in ("montevideo", "maldonado", "punta del este", "canelones", "paysandu", "salto")
                   if contains_term(location, city))
    if not job.get("date"):
        return None
    return (norm(job["company"]).strip(), norm(job["title"]).strip(), cities or location,
            job["mode"], job["date"])


def merge_postings(jobs):
    unique, by_link, by_fingerprint = [], {}, {}
    # Board-fed jobs have an authoritative published record; give them priority.
    for job in sorted(jobs, key=lambda row: (row["status"] == "Abierta", len(row.get("description", ""))), reverse=True):
        links, key = offer_links(job), fingerprint(job)
        existing = next((by_link[link] for link in links if link in by_link), None)
        if existing is None and key and key in by_fingerprint:
            possible = by_fingerprint[key]
            # Distinct official requisitions with similar names must not merge.
            if not (possible["status"] == job["status"] == "Abierta"):
                existing = possible
        if existing is None:
            unique.append(job)
            existing = job
        else:
            existing["sources"] = list(dict.fromkeys([*existing["sources"], job["url"], *job["sources"]]))
            if job.get("portal_match"):
                existing["portal_match"] = True
            if not existing.get("description"):
                existing["description"] = job.get("description", "")
            if not existing.get("date"):
                existing["date"] = job.get("date", "")
        for link in links:
            by_link[link] = existing
        if key:
            by_fingerprint.setdefault(key, existing)
    return unique


def discover_jobs(rules):
    # Keep the heavy portal subprocess separate from large ATS payloads.
    with ThreadPoolExecutor(max_workers=3) as pool:
        board_futures = [pool.submit(fetch_board, board) for board in BOARDS]
        fing_future = pool.submit(fetch_fing) if not rules["countries"] or "uruguay" in map(norm, rules["countries"]) else None
        feeds = [future.result() for future in board_futures]
        if fing_future:
            feeds.append(fing_future.result())
    portal_rows, reports, queries, limited = fetch_portals(rules, level_from_title)
    sources = [endpoint for endpoint, rows in feeds if rows is not None]
    board_labels = [board[0] for board in BOARDS] + (["FING · Udelar"] if fing_future else [])
    reports = [{"source": label, "status": "No disponible" if rows is None else "Consultada" if rows else "Sin resultados",
                "count": len(rows or [])} for label, (_, rows) in zip(board_labels, feeds)] + reports
    if not sources and not any(report["status"] in ("Consultada", "Sin resultados", "Parcial") for report in reports):
        raise IntegrationError("No respondieron las fuentes de empleo. Podés volver a intentarlo más tarde.")
    all_jobs = merge_postings([*portal_rows, *(job for _, rows in feeds for job in rows or [])])
    group_terms = {key: [term.strip() for term in group["terms"].split(",") if term.strip()] or [group["name"]]
                   for key, group in rules["groups"].items()}
    roles = {alias for role in rules["roles"] for alias in role_terms(role)}
    keywords = set(re.findall(r"[a-z0-9+#]{3,}", norm(" ".join([*roles, *[term for group in group_terms.values() for term in group]]))))
    keywords -= {"analista", "desarrollador", "ingeniero", "asistente", "para", "con", "the", "and", "engineer", "developer", "analyst", "assistant", "consultant", "specialist", "manager"}
    start, end = day(rules["date_from"]), day(rules["date_to"])
    ranked = []
    filtered = {"date": 0, "mode": 0, "location": 0, "generic": 0, "unknown_date": 0}
    for job in all_jobs:
        published = day(job["date"])
        if published and ((start and published < start) or (end and published > end)):
            filtered["date"] += 1
            continue
        if not published and (start or end):
            # Unknown dates are not fake dates. Keep them explicitly marked;
            # many ATS feeds don't expose first publication at all.
            filtered["unknown_date"] += 1
            job["tags"] = list(dict.fromkeys([*job.get("tags", []), "Por revisar"]))
            job["tag_reason"] = "Fecha de publicación no disponible; comprobá el rango en la fuente." + (" " + job["tag_reason"] if job.get("tag_reason") else "")

        if rules["work_modes"] and job["mode"] not in (*rules["work_modes"], "Sin indicar"):
            filtered["mode"] += 1
            continue
        job["eligibility"] = geography(job, rules)
        if job["eligibility"] == "Incompatible":
            filtered["location"] += 1
            continue
        title = norm(job["title"])
        body = " ".join(norm(job["description"]).split())
        combined = f"{title} {body}"
        if any(term in title for term in TALENT_POOLS):
            filtered["generic"] += 1
            continue
        title_hit = any(contains_term(title, role) for role in roles)
        matching_skills = [skill for skill in rules["skills"] if contains_term(combined, skill)]
        skill_hits = len(matching_skills)
        strong_skill = any(norm(skill) not in {"excel", "git", "ingles", "espanol", "microsoft office", "google workspace"}
                           for skill in matching_skills)
        role_in_body = any(contains_term(combined, role) for role in roles)
        job["rubros"] = [key for key, terms in group_terms.items() if any(contains_term(combined, term) for term in terms)]
        nearby = sum(contains_term(title, word) for word in keywords)
        job["search_related"] = bool(title_hit or skill_hits >= 2 or strong_skill or role_in_body or job["rubros"] or nearby)
        # Junior preference is a ranking signal, not an exact-match filter.
        level = job["seniority"]
        preferred_levels = rules["seniorities"]
        level_bonus = (16 if level in preferred_levels else 7 if level == "Sin especificar" else 0) if preferred_levels else 8
        if preferred_levels and level in ("Senior", "Lead") and level not in preferred_levels:
            level_bonus = -10
        location_bonus = 12 if job["eligibility"] == "Compatible" else 3
        place_bonus = 8 if any(location_matches(job, p) for p in rules["locations"]) else 0
        score = (34 if title_hit else 16 if role_in_body else min(nearby * 7, 20)) + min(skill_hits * 7, 25)
        score += (12 if job["rubros"] else 0) + level_bonus + location_bonus + place_bonus
        if "Posible spam" in job.get("tags", []):
            score -= 8
        job["discovery_score"] = max(0, min(100, score))
        priority = preference_rank(job, rules)
        ranked.append(((job["search_related"], *priority, job["discovery_score"], job["status"] == "Abierta", job["date"]), job))
    ranked.sort(key=lambda match: match[0], reverse=True)
    related = [job for _, job in ranked if job["search_related"]]
    wider = [job for _, job in ranked if not job["search_related"]]
    # Keep all strong matches and let IA reconsider adjacent roles.
    # Keep every matching vacancy. Portal results also remain inspectable even
    # if the local heuristic missed a synonym or the card lacks a description.
    portal_additional = [job for job in wider if job.get("portal_match")]
    other_adjacent = [job for job in wider if not job.get("portal_match")][:4]
    candidates = [*related, *portal_additional, *other_adjacent]
    meta = {"prompt": "", "version": 2, "queries": queries, "sources": sources, "suggestions": "",
            "model": "Fuentes oficiales + JobSpy", "source_report": reports, "query_limited": limited,
            "discovered": len(all_jobs), "filtered": filtered, "unavailable": sum(report["status"] in ("No disponible", "Parcial") for report in reports)}
    return candidates, meta

