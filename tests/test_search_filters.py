import unittest
from datetime import date
from unittest.mock import patch
from bs4 import BeautifulSoup
from domain import default_state, upsert
from profile_catalog import location_matches, LOCATION_FILTERS
from job_feeds import discover_jobs, level_from_title
from portal_search import normalize_portal
from test_discovery import rules, portal_item


class SearchFilterTests(unittest.TestCase):
    def test_canonical_location_matches(self):
        mock = {"location": "Punta del Este, MA, Uruguay", "mode": "Presencial"}
        self.assertTrue(location_matches(mock, "Maldonado"))
        self.assertTrue(location_matches(mock, "Punta del Este"))
        self.assertTrue(location_matches(mock, "Uruguay"))
        self.assertFalse(location_matches(mock, "Montevideo"))
        self.assertFalse(location_matches({"location":"Montevideo, Argentina", "mode":"Remoto"}, "Uruguay"))
        self.assertTrue(location_matches({"location":"LATAM (Remote)", "mode":"Remoto"}, "Remoto desde Uruguay"))
        self.assertFalse(location_matches({"location":"United States", "mode":"Remoto"}, "Remoto desde Uruguay"))
        self.assertIn("Maldonado", LOCATION_FILTERS)
        self.assertNotIn(mock["location"], LOCATION_FILTERS)

    @patch("job_feeds.fetch_fing", return_value=("fing", []))
    @patch("job_feeds.fetch_board", return_value=("ats", []))
    @patch("job_feeds.fetch_portals")
    def test_all_matching_results_retained(self, portals, boards, fing):
        jobs=[]
        for i in range(50):
            item=portal_item(job_url=f"https://uy.indeed.com/viewjob?jk=job{i}",job_url_direct=None,company=f"Company {i}")
            jobs.append(normalize_portal(item, level_from_title))
        portals.return_value=(jobs,[{"source":"Indeed","status":"Consultada","count":50}],[],False)
        rows, meta=discover_jobs(rules())
        self.assertEqual(len(rows),50)
        self.assertTrue(all(job["search_related"] for job in rows))

    def test_paging_full_list_and_location_filter(self):
        from app import app
        state=default_state()
        state.update(contacts={},applications={})
        for i in range(60):
            raw=normalize_portal(portal_item(job_url=f"https://uy.indeed.com/viewjob?jk=job{i}",job_url_direct=None,
                    company=f"Company {i}",location="Punta del Este, MA, Uruguay" if i%2==0 else "Montevideo, MO, Uruguay"), level_from_title)
            upsert(state,raw,"")
        app.config["TESTING"]=True
        with app.test_client() as client, patch("app.load_state",return_value=state):
            with client.session_transaction() as session:
                session.update(mode="google",sid="test",csrf="csrf")
            def soup(url):
                response=client.get(url)
                self.assertEqual(response.status_code,200)
                return BeautifulSoup(response.data,"html.parser")
            first=soup("/ofertas")
            self.assertEqual(len(first.select(".offer-card")),24)
            self.assertIn("24 de 60",first.select_one("#result-count").get_text())
            self.assertNotIn("Punta del Este, MA, Uruguay", [label["data-filter-option"] for label in first.select("#menu-location [data-filter-option]")])
            more=soup(first.select_one(".more-results a")["href"])
            self.assertEqual(len(more.select(".offer-card")),48)
            complete=soup(first.select_one('[data-results-view="lista"]')["href"])
            self.assertEqual(len(complete.select(".list-view .offer-card")),60)
            filtered=soup("/ofertas?location=Maldonado&view=lista")
            self.assertEqual(len(filtered.select(".offer-card")),30)
            self.assertTrue(all("Punta del Este" in row.select_one(".place").get_text() for row in filtered.select(".offer-card")))
            # An arbitrary typed location is preserved as a selected filter.
            custom=soup("/ofertas?location=Punta%20del%20Este&view=lista")
            self.assertEqual(len(custom.select(".offer-card")),30)


if __name__=="__main__":
    unittest.main()
