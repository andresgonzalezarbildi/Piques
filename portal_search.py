"""Bounded discovery through JobSpy's public job-board adapters.

Do not send CVs, personal details or Google credentials to search providers.
Only the professional search terms and selected search locations are used.
"""
from datetime import date
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from domain import day, norm
from integrations import official_job_url, safe_url
from profile_catalog import LOCATIONS, role_terms

MAX_QUERIES = 8
INDEED_QUERIES = 4
RESULTS_PER_QUERY = 18
PORTAL_TIMEOUT = 100
log = logging.getLogger(__name__)


def portal_url(value, site):
    """Accept only individual, public listing URLs, not search pages."""
    url = safe_url(value)
    if not url:
        return ""
    parts = urlsplit(url)
    host = parts.hostname.removeprefix("www.")
    try:
        if parts.port not in (None, 443):
            return ""
    except ValueError:
        return ""
    if site == "linkedin" and (host == "linkedin.com" or re.fullmatch(r"[a-z]{2}\.linkedin\.com", host)) and parts.path.startswith("/jobs/view/"):
        identifier = parts.path.rstrip("/").split("/")[-1].rsplit("-", 1)[-1]
        if identifier.isdigit():
            return f"https://www.linkedin.com/jobs/view/{identifier}"
    if site == "indeed" and (host == "indeed.com" or host.endswith(".indeed.com")):
        keys = parse_qs(parts.query).get("jk", [])
        if parts.path.rstrip("/") == "/viewjob" and len(keys) == 1 and keys[0].isalnum():
            return f"https://{host}/viewjob?jk={keys[0]}"
    return ""


def plan_queries(rules):
    """Prioritize all selected roles, then nearby/local searches within a budget."""
    countries = [norm(country) for country in rules["countries"]]
    places = rules["locations"]
    if countries and "uruguay" not in countries:
        return [], False
    terms = []
    for role in rules["roles"]:
        aliases = role_terms(role)
        terms.append(aliases[1] if len(aliases) > 1 else role)
    for group in rules["groups"].values():
        # Custom groups often use Spanish labels but specify their actual
        # search terms in English or with technology synonyms.
        aliases = [term.strip() for term in group.get("terms", "").split(",") if term.strip()]
        terms.extend(aliases[:2] or [group["name"]])
    if not terms:
        terms.extend(rules["skills"])
    terms = list(dict.fromkeys(term.strip() for term in terms if term.strip()))
    if not terms:
        return [], False
    context = norm(" ".join([*rules["roles"], *rules["skills"], *terms]))
    adjacent = []
    if re.search(r"\b(ai|ia|ml|nlp|rpa|automation|automatizaci[oó]n|machine learning|inteligencia artificial|power automate|n8n|llm)\b", context):
        # Broad discovery finds newer titles that aren't exact role aliases.
        adjacent.extend(["AI Business Consultant", "Forward Deployed AI", "AI", "Automation", "Business Analyst"])
    if re.search(r"\b(data|datos|etl|bi|analytics|sql)\b", context):
        adjacent.append("Data")
    uruguayan_cities = {norm(p) for p in LOCATIONS[:LOCATIONS.index("Buenos Aires")]}
    foreign_cities = {norm(p) for p in LOCATIONS[LOCATIONS.index("Buenos Aires"):]}
    local = [p for p in places if norm(p) in uruguayan_cities or
             ("uruguay" in countries and norm(p) not in foreign_cities | {"uruguay", "remoto desde uruguay", "latinoamerica"})]
    candidates = [(term, "Uruguay") for term in terms[:2]]
    # Don't let an explicit city consume the national query for another role.
    if adjacent:
        candidates.append((adjacent[0], "Uruguay"))
    if len(adjacent) > 1:
        candidates.append((adjacent[1], "Uruguay"))
    candidates.extend((term, "Uruguay") for term in terms[2:3])
    if len(adjacent) > 2:
        candidates.append((adjacent[2], "Uruguay"))
    if local:
        candidates.append((terms[0], f"{local[0]}, Uruguay"))
    # LinkedIn offers remote regional vacancies that aren't indexed under Uruguay.
    regional = "Remoto" in rules["work_modes"] or any(norm(place) in {"remoto desde uruguay", "latinoamerica"} for place in places)
    if regional:
        candidates.append(((adjacent[0] if adjacent else terms[0]), "Latin America"))
    candidates.extend((term, "Uruguay") for term in terms[3:])
    candidates.extend((term, "Uruguay") for term in adjacent[3:])
    candidates.extend((role, "Uruguay") for role in rules["roles"])
    candidates.extend((terms[0], f"{place}, Uruguay") for place in local[1:])
    candidates = list(dict.fromkeys(candidates))
    return candidates[:MAX_QUERIES], len(candidates) > MAX_QUERIES


def text(value):
    return value.strip() if isinstance(value, str) else ""


def normalize_portal(item, level_from_title):
    site = text(item.get("site"))
    url = portal_url(item.get("job_url"), site)
    title, company = text(item.get("title")), text(item.get("company"))
    if not (url and title and company):
        return None
    direct = safe_url(item.get("job_url_direct"))
    primary = direct if official_job_url(direct) else url
    description = text(item.get("description"))[:12000]
    location = text(item.get("location"))
    # Never assume that a search for Uruguay means the posting actually accepts
    # candidates in Uruguay. Only use the location that the listing provided.
    remote = item.get("is_remote")
    mode = "Remoto" if remote is True else "Sin indicar"
    workplace = norm(f'{title} {location}')
    if any(word in workplace for word in ("hybrid", "hibrido", "hibrida")):
        mode = "Híbrido"
    elif remote is True or any(word in workplace for word in ("remoto", "remote", "desde casa")):
        mode = "Remoto"
    elif any(word in workplace for word in ("presencial", "on-site", "onsite")):
        mode = "Presencial"
    published = text(item.get("date_posted"))
    raw_date = item.get("date_posted")
    if isinstance(raw_date, date):
        published = raw_date.isoformat()[:10]
    published = published[:10] if day(published[:10]) else ""
    tags, reason = [], ""
    if "bairesdev" in norm(company):
        tags = ["Posible spam"]
        reason = "Empresa señalada para revisión por avisos recurrentes; no implica que la publicación sea falsa."
    # Only known individual job URLs participate in deduplication. An arbitrary
    # external "direct" URL may be a company's general careers page.
    return {"title": title, "company": company, "url": primary,
            "apply_url": direct if official_job_url(direct) and direct != primary else "",
            "sources": list(dict.fromkeys(link for link in (url, direct) if link and (link == url or official_job_url(link)))),
            "description": description[:12000], "requirements": [],
            "location": location, "mode": mode, "seniority": level_from_title(title),
            "date": published, "kind": text(item.get("job_type")), "status": "Sin verificar",
            "tags": tags, "tag_reason": reason, "portal_match": True}


def worker(input_data, output_path):
    """Run JobSpy outside the web process and commit each completed query."""
    from jobspy import scrape_jobs
    from job_feeds import level_from_title

    failed = set()
    with open(output_path, "w", encoding="utf-8") as output:
        def report(event):
            output.write(json.dumps(event, ensure_ascii=False) + "\n")
            output.flush()

        for index, (term, location) in enumerate(input_data["queries"]):
            sites = ["linkedin"] + (["indeed"] if index < INDEED_QUERIES and location != "Latin America" else [])
            for site in sites:
                if site in failed:
                    continue
                report({"event": "start", "site": site, "term": term, "location": location})
                try:
                    frame = scrape_jobs(site_name=[site], search_term=term, location=location,
                                        country_indeed="Uruguay", results_wanted=RESULTS_PER_QUERY,
                                        hours_old=input_data["hours"], fetch_description=False, verbose=0)
                    errors = frame.attrs.get("errors", {})
                    jobs = []
                    for item in frame.head(RESULTS_PER_QUERY).to_dict("records"):
                        if job := normalize_portal(item, level_from_title):
                            jobs.append(job)
                    error = site in errors
                    del frame
                except Exception as exc:
                    log.warning("JobSpy provider failed: %s (%s)", site, type(exc).__name__)
                    jobs, error = [], True
                if error:
                    failed.add(site)  # Respect limits and don't retry a rejected provider.
                report({"event": "result", "site": site, "jobs": jobs, "failed": error})


def fetch_portals(rules, level_from_title):
    queries, limited = plan_queries(rules)
    if not queries:
        return [], [], [], limited
    if os.getenv("PIQUES_JOBSPY_ENABLED", "1") != "1":
        return [], [{"source": "JobSpy", "status": "Desactivada", "count": 0}], [], limited

    start = day(rules["date_from"])
    hours = max(24, ((date.today() - start).days + 1) * 24) if start else None
    stats = {site: {"source": label, "status": "Sin resultados", "count": 0, "attempts": 0, "failures": 0}
             for site, label in (("linkedin", "LinkedIn"), ("indeed", "Indeed"))}
    jobs, recorded, pending = [], [], set()
    completed = False
    # A completed query is durable even if a later provider gets stuck.
    # The child process releases pandas/NumPy, networking buffers and thread
    # allocations when it exits. No CV or Google credentials are sent to it.
    with tempfile.TemporaryDirectory(prefix="piques-portals-") as tmp:
        path = Path(tmp) / "results.jsonl"
        env = {**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
        for key in ("SECRET_KEY", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GROQ_API_KEY"):
            env.pop(key, None)
        try:
            result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", str(path)],
                                    input=json.dumps({"queries": queries, "hours": hours}), text=True,
                                    stdout=subprocess.DEVNULL, stderr=None, env=env, timeout=PORTAL_TIMEOUT)
            completed = result.returncode == 0
            if not completed:
                log.warning("Portal worker exited with code %s", result.returncode)
        except (subprocess.TimeoutExpired, OSError):
            log.warning("Portal worker interrupted or could not start")
        if path.exists():
            with path.open(encoding="utf-8") as stream:
                for line in stream:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue  # Partial final line if killed during a write.
                    site = event.get("site")
                    if site not in stats:
                        continue
                    if event.get("event") == "start":
                        stats[site]["attempts"] += 1
                        pending.add(site)
                        recorded.append({"term": event["term"], "location": event["location"], "sites": [site]})
                    elif event.get("event") == "result":
                        pending.discard(site)
                        rows = event["jobs"]
                        jobs.extend(rows)
                        stats[site]["count"] += len(rows)
                        stats[site]["failures"] += int(event["failed"])
    for site, report in stats.items():
        if site in pending or (not completed and report["attempts"] == 0):
            report["failures"] += 1
        planned = len(queries) if site == "linkedin" else min(INDEED_QUERIES, len(queries))
        interrupted = not completed and report["attempts"] < planned
        report["status"] = ("Parcial" if report["count"] and (report["failures"] or interrupted) else
                            "No disponible" if report["failures"] or interrupted else
                            "Consultada" if report["count"] else "Sin resultados")
    return jobs, list(stats.values()), recorded, limited or not completed


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--worker":
    worker(json.load(sys.stdin), sys.argv[2])
