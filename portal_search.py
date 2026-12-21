"""Bounded discovery through JobSpy's public job-board adapters.

Do not send CVs, personal details or Google credentials to search providers.
Only the professional search terms and selected search locations are used.
"""
from datetime import date
import logging
import os
from urllib.parse import parse_qs, urlsplit

from domain import day, norm
from integrations import official_job_url, safe_url
from profile_catalog import LOCATIONS, ROLES_BY_GROUP, role_terms

MAX_QUERIES = 6
RESULTS_PER_QUERY = 24
log = logging.getLogger(__name__)


def portal_url(value, site):
    """Accept only individual, public listing URLs, not search pages."""
    url = safe_url(value)
    if not url:
        return ""
    parts = urlsplit(url)
    host = parts.hostname.removeprefix("www.")
    if site == "linkedin" and host == "linkedin.com" and parts.path.startswith("/jobs/view/"):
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
        # The Spanish and English aliases are complementary; English is common
        # on tech boards, while the national search also includes Spanish terms.
        aliases = role_terms(role)
        technical = role in (*ROLES_BY_GROUP["dev"], *ROLES_BY_GROUP["data"])
        # Local administrative and service roles are normally advertised in Spanish.
        terms.append(aliases[1] if technical and len(aliases) > 1 else role)
    for group in rules["groups"].values():
        terms.append(group["name"])
    if not terms:
        terms.extend(rules["skills"])
    terms = list(dict.fromkeys(term.strip() for term in terms if term.strip()))
    uruguayan_cities = {norm(p) for p in LOCATIONS[:LOCATIONS.index("Buenos Aires")]}
    foreign_cities = {norm(p) for p in LOCATIONS[LOCATIONS.index("Buenos Aires"):] }
    local = [p for p in places if norm(p) in uruguayan_cities or
             ("uruguay" in countries and norm(p) not in foreign_cities | {"uruguay", "remoto desde uruguay", "latinoamerica"})]
    # Country-wide queries cover Montevideo/remote roles; give the most preferred
    # explicit cities dedicated coverage too, rather than filtering them exactly.
    candidates = []
    if terms and local:
        candidates.append((terms[0], f"{local[0]}, Uruguay"))
    candidates.extend((term, "Uruguay") for term in terms)
    if terms:
        # Give the most preferred city another distinct role before spending
        # the budget on cities already covered by the country-wide search.
        if len(terms) > 1 and local:
            candidates.append((terms[-1], f"{local[0]}, Uruguay"))
        candidates.extend((terms[0], f"{place}, Uruguay") for place in local[1:])
    for role in rules["roles"]:
        candidates.append((role, "Uruguay"))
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
    description = text(item.get("description"))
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


def fetch_portals(rules, level_from_title):
    queries, limited = plan_queries(rules)
    reports, jobs = [], []
    if not queries:
        return jobs, reports, [], limited
    if os.getenv("PIQUES_JOBSPY_ENABLED", "1") != "1":
        return jobs, [{"source": "JobSpy", "status": "Desactivada", "count": 0}], [], limited
    try:
        from jobspy import scrape_jobs
    except ImportError:
        return jobs, [{"source": "JobSpy", "status": "No disponible", "count": 0}], [], limited

    start = day(rules["date_from"])
    # No hard date cutoff when no date range is selected, or when only an upper
    # bound is selected; the result cap still bounds provider load.
    hours = max(24, ((date.today() - start).days + 1) * 24) if start else None
    stats = {site: {"source": label, "status": "Sin resultados", "count": 0, "attempts": 0, "failures": 0}
             for site, label in (("indeed", "Indeed"), ("linkedin", "LinkedIn"))}
    recorded = []
    for index, (term, location) in enumerate(queries):
        # Indeed performed more reliably in Uruguay. Limit LinkedIn to two
        # requests, and stop querying it on a rate limit or other failure.
        sites = [site for site in stats if stats[site]["failures"] == 0 and (site != "linkedin" or index < 2)]
        if not sites:
            break
        recorded.append({"term": term, "location": location, "sites": sites})
        for site in sites:
            stats[site]["attempts"] += 1
        try:
            frame = scrape_jobs(site_name=sites, search_term=term, location=location,
                                country_indeed="Uruguay", results_wanted=RESULTS_PER_QUERY,
                                hours_old=hours, fetch_description=True, verbose=0)
            errors = frame.attrs.get("errors", {})
            for site in sites:
                if site in errors:
                    stats[site]["failures"] += 1
            for item in frame.to_dict("records"):
                if job := normalize_portal(item, level_from_title):
                    jobs.append(job)
                    if item.get("site") in stats:
                        stats[item["site"]]["count"] += 1
        except Exception as error:
            # A provider or parser failure cannot prevent ATS results from saving.
            log.warning("JobSpy discovery failed: %s", type(error).__name__)
            for site in sites:
                stats[site]["failures"] += 1
    for report in stats.values():
        report["status"] = ("Parcial" if report["count"] and report["failures"] else
                            "No disponible" if report["failures"] else
                            "Consultada" if report["count"] else "Sin resultados")
        reports.append(report)
    return jobs, reports, recorded, limited
