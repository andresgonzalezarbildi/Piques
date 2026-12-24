import unittest
from datetime import date
from unittest.mock import patch
from io import BytesIO

from domain import default_state, upsert
from job_feeds import discover_jobs, geography, level_from_title, merge_postings, normalize_posting
from portal_search import MAX_QUERIES, fetch_portals, normalize_portal, plan_queries, portal_url
from tracking import read_excel, write_excel


def rules(**changes):
    return {"roles": ["Desarrollador backend", "Analista de datos"], "skills": ["Python", "SQL"],
            "locations": ["Maldonado", "Montevideo"], "countries": ["Uruguay"],
            "seniorities": ["Junior", "Trainee"], "work_modes": [], "priority": "seniority",
            "groups": {}, "date_from": "", "date_to": "", **changes}


def portal_item(**changes):
    return {"site": "indeed", "title": "Backend Developer Junior", "company": "Example",
            "location": "Maldonado, Uruguay", "date_posted": date(2026, 12, 18),
            "job_url": "https://uy.indeed.com/viewjob?jk=abc123&utm_source=foo",
            "job_url_direct": "https://jobs.lever.co/example/12345678-1234-1234-1234-123456789abc",
            "description": "Python and SQL", "is_remote": True, **changes}


class DiscoveryTests(unittest.TestCase):
    def test_query_budget_and_multi_role(self):
        queries, _ = plan_queries(rules())
        self.assertLessEqual(len(queries), MAX_QUERIES)
        self.assertIn(("Backend Developer", "Maldonado, Uruguay"), queries)
        self.assertIn(("Data Analyst", "Uruguay"), queries)
        self.assertEqual(plan_queries(rules(countries=["Chile"])), ([], False))
        queries, _ = plan_queries(rules(roles=["Desarrollador backend", "Analista de datos", "Analista de automatización"],
                                        skills=["Python", "SQL", "Machine Learning"]))
        self.assertIn(("AI", "Uruguay"), queries)
        self.assertIn(("Forward Deployed AI", "Uruguay"), queries)
        self.assertIn(("AI Business Consultant", "Uruguay"), queries)
        self.assertIn(("Automation Analyst", "Uruguay"), queries)

    def test_individual_urls_and_evidence(self):
        self.assertEqual(portal_url("https://www.linkedin.com/jobs/view/my-role-123456?trk=test", "linkedin"),
                         "https://www.linkedin.com/jobs/view/123456")
        self.assertEqual(portal_url("https://www.linkedin.com/jobs/search", "linkedin"), "")
        self.assertEqual(portal_url("https://uy.linkedin.com/jobs/view/junior-forward-deployed-ai-business-consultant-remote-latin-america-at-fullstack-4497849967", "linkedin"),
                         "https://www.linkedin.com/jobs/view/4497849967")
        self.assertEqual(portal_url("https://linkedin.com.evil.com/jobs/view/4497849967", "linkedin"), "")
        self.assertEqual(portal_url("https://uy.linkedin.com:8080/jobs/view/4497849967", "linkedin"), "")
        result = normalize_portal(portal_item(), level_from_title)
        self.assertEqual(result["status"], "Sin verificar")
        self.assertEqual(result["seniority"], "Junior")
        self.assertEqual(result["date"], "2026-12-18")
        self.assertEqual(result["url"], portal_item()["job_url_direct"])
        self.assertIn("https://uy.indeed.com/viewjob?jk=abc123", result["sources"])
        self.assertNotIn("Posible spam", result["tags"])
        self.assertIn("Posible spam", normalize_portal(portal_item(company="BairesDev"), level_from_title)["tags"])
        self.assertIsNone(normalize_portal(portal_item(job_url="https://uy.indeed.com/jobs?q=x"), level_from_title))

    @patch("job_feeds.fetch_fing", return_value=("fing", []))
    @patch("job_feeds.fetch_board", return_value=("ats", []))
    @patch("job_feeds.fetch_portals")
    def test_fullstack_regression(self, portals, board, fing):
        # Real published title/link, with fixture data rather than a live scrape.
        offer = normalize_portal(portal_item(site="linkedin", company="FullStack",
            title="Junior Forward Deployed AI - Business Consultant - Remote - Latin America",
            location="Montevideo, Montevideo, Uruguay",
            job_url="https://uy.linkedin.com/jobs/view/junior-forward-deployed-ai-business-consultant-remote-latin-america-at-fullstack-4497849967",
            job_url_direct=None, date_posted=None, description="", is_remote=True), level_from_title)
        self.assertIsNotNone(offer)
        portals.return_value = ([offer], [{"source":"LinkedIn", "status":"Consultada","count":1}], [], False)
        rows, meta = discover_jobs(rules(roles=["Analista de automatización"], work_modes=["Remoto"], date_from="2026-12-01"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["seniority"], "Junior")
        self.assertEqual(rows[0]["eligibility"], "Compatible")
        self.assertTrue(rows[0]["search_related"])
        self.assertIn("Por revisar", rows[0]["tags"])
        self.assertEqual(meta["filtered"]["unknown_date"], 1)

    def test_worker_timeout_preserves_completed_results(self):
        import json
        import subprocess
        from pathlib import Path
        offer = normalize_portal(portal_item(), level_from_title)
        def interrupted(args, **kwargs):
            Path(args[-1]).write_text("\n".join(json.dumps(event) for event in [
                {"event":"start","site":"linkedin","term":"AI","location":"Uruguay"},
                {"event":"result","site":"linkedin","jobs":[offer],"failed":False},
                {"event":"start","site":"indeed","term":"AI","location":"Uruguay"},
            ]) + "\n")
            raise subprocess.TimeoutExpired(args, 100)
        with patch("portal_search.subprocess.run", side_effect=interrupted):
            jobs, reports, queries, limited = fetch_portals(rules(), level_from_title)
        self.assertEqual(jobs, [offer])
        self.assertEqual(reports[0]["status"], "Parcial")
        self.assertEqual(reports[1]["status"], "No disponible")
        self.assertEqual(len(queries), 2)
        self.assertTrue(limited)

    def test_lightweight_refresh_retains_description(self):
        state = default_state()
        original = normalize_portal(portal_item(job_url_direct=None), level_from_title)
        stored = upsert(state, original, "")
        stored["interest"] = "Postulada"
        result = upsert(state, {**original, "description":""}, "")
        self.assertEqual(result["description"], original["description"])
        self.assertEqual(result["interest"], "Postulada")

    def test_fullstack_direct_job_url(self):
        from integrations import official_job_url
        self.assertTrue(official_job_url("https://talent.fullstack.com/jobs/136063ff-afcf-4c68-8214-b782de3dcf9a"))
        self.assertFalse(official_job_url("https://talent.fullstack.com/jobs"))

    def test_greenhouse_uses_publication_not_update(self):
        job = normalize_posting("greenhouse", {"title":"Junior Developer", "location":{"name":"LATAM (Remote)"},
              "absolute_url":"https://job-boards.greenhouse.io/example/jobs/123",
              "updated_at":"2026-12-19T00:00:00Z","content":"&lt;p&gt;Python&lt;/p&gt;"}, "Example")
        self.assertEqual(job["date"], "")
        self.assertEqual(job["mode"], "Remoto")
        self.assertIn("Python",job["description"])
        self.assertEqual(geography(job, rules()), "Compatible")

    def test_dupe_and_workspace_identity(self):
        portal = normalize_portal(portal_item(job_url_direct=None), level_from_title)
        official = normalize_portal(portal_item(), level_from_title)
        official.update(status="Abierta")
        result = merge_postings([portal, official])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["status"], "Abierta")
        state = default_state()
        existing = upsert(state, portal, "")
        existing["interest"] = "Postulada"
        existing["note"] = "keep"
        existing["draft"] = {"message":"keep"}
        renewed = upsert(state, official, "")
        self.assertEqual(renewed["id"], existing["id"])
        self.assertEqual(renewed["interest"], "Postulada")
        self.assertEqual(renewed["note"], "keep")
        self.assertEqual(renewed["draft"], {"message":"keep"})
        self.assertEqual(len(state["jobs"]), 1)

    @patch("job_feeds.fetch_fing", return_value=("fing", []))
    @patch("job_feeds.fetch_board", return_value=("ats", None))
    @patch("job_feeds.fetch_portals")
    def test_discovery_survives_source_failure_and_prefers_junior(self, portals, board, fing):
        base = normalize_portal(portal_item(job_url_direct=None), level_from_title)
        senior = normalize_portal(portal_item(title="Backend Developer Senior", job_url="https://uy.indeed.com/viewjob?jk=senior", job_url_direct=None), level_from_title)
        abroad = normalize_portal(portal_item(location="United States", job_url="https://uy.indeed.com/viewjob?jk=foreign", job_url_direct=None), level_from_title)
        portals.return_value = ([senior, base, abroad], [{"source":"Indeed","status":"Consultada","count":3}], [], False)
        rows, meta = discover_jobs(rules(date_from="2026-12-17"))
        self.assertEqual([j["seniority"] for j in rows], ["Junior", "Senior"])
        self.assertGreater(meta["unavailable"], 0)
        self.assertGreater(rows[0]["discovery_score"], rows[1]["discovery_score"])


    def test_google_workspace_route_preserves_existing_data(self):
        import copy
        from app import app
        state = default_state()
        state["profile"].update(target="Desarrollador backend", country="Uruguay", location="Maldonado")
        state.update(contacts={"contact":{"name":"keep"}}, applications={"application":{"notes":"keep"}})
        record = normalize_portal(portal_item(), level_from_title)
        record["search_related"] = True
        meta = {"model":"test","version":2,"prompt":"","queries":[],"sources":[],"suggestions":"",
                "source_report":[{"source":"Indeed","status":"Consultada","count":1}],"discovered":1}
        app.config["TESTING"] = True
        with app.test_client() as client, patch("app.google_headers",return_value={}), patch("app.DriveStore") as store, patch("app.discover_jobs",return_value=([record],meta)):
            backing = copy.deepcopy(state)
            store.return_value.load.side_effect = lambda: copy.deepcopy(backing)
            def save(value):
                backing.clear()
                backing.update(copy.deepcopy(value))
            store.return_value.save.side_effect = save
            with client.session_transaction() as session:
                session.update(mode="google", sid="test", csrf="csrf")
            result = client.post("/buscar",data={"csrf":"csrf"},follow_redirects=True)
            self.assertEqual(result.status_code, 200)
            self.assertIn("Fuentes consultadas", result.get_data(as_text=True))
            self.assertIn("Backend Developer Junior", result.get_data(as_text=True))
            self.assertEqual(backing["profile"]["country"], "Uruguay")
            self.assertEqual(backing["contacts"], state["contacts"])
            self.assertEqual(backing["applications"], state["applications"])
            self.assertEqual(len(backing["jobs"]), 1)
            self.assertEqual(len(backing["runs"]), 1)
            self.assertNotIn("description", backing["runs"][0]["results"][0])
            self.assertIn("id", backing["runs"][0]["results"][0])
            from app import search_lock
            search_lock.acquire()
            try:
                blocked = client.post("/buscar", data={"csrf":"csrf"}, follow_redirects=True)
                self.assertIn("Ya hay una búsqueda en curso", blocked.get_data(as_text=True))
                self.assertEqual(len(backing["runs"]), 1)
            finally:
                search_lock.release()
            self.assertTrue(store.return_value.save.called)

    def test_excel_roundtrip(self):
        state = default_state()
        state.update(contacts={}, applications={})
        record = upsert(state, {**normalize_portal(portal_item(), level_from_title), "discovery_score": 81}, "")
        state["runs"].append({"id":"run","at":"2026-12-20","model":"test","version":2,"filters":rules(),
                              "prompt":"","queries":[],"sources":[],"results":[record],"suggestions":"",
                              "source_report":[{"source":"Indeed","status":"Consultada","count":1}],"discovered":1})
        data = write_excel(state)
        reloaded = read_excel(BytesIO(data) if isinstance(data, bytes) else data)
        self.assertEqual(next(iter(reloaded["jobs"].values()))["discovery_score"], 81)
        self.assertEqual(reloaded["runs"][0]["source_report"][0]["source"], "Indeed")


if __name__ == "__main__":
    unittest.main()

