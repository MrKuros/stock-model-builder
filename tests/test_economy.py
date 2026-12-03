"""Economy (economy.py) on trimmed real answers kept as fixtures (tests/fixtures/economy): MoSPI's open API for CPI,
WPI, IIP and quarterly GDP, each in its current and previous base year; RBI's home page rates box; and two editions
of RBI's Handbook (2025-26 and 2024-25) for the policy rates and month-end yields tables, and the 2022-23, 2019-20
and 2016-17 editions' lists and yields tables (rows 9 to 11 years only) for the longer 10-year history. The rules, the
splice of base years and editions, the whole fetch over a stand-in client, and both endpoints. Run: .venv/bin/python -m tests.test_economy"""
import json
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import economy as e, server, sources

with patch.dict("os.environ", {"DEMO_ORIGINS": "https://friend.example"}):
    from backend import demo_server

FIX = Path(__file__).parent / "fixtures" / "economy"
TODAY = date(2026, 12, 3)
RATES = "https://www.rbi.org.in/Scripts/PublicationsView.aspx?id=23865"
YIELDS = "https://www.rbi.org.in/Scripts/PublicationsView.aspx?id=24003"
OLDER = {"2023": 21986, "2020": 19912, "2017": 17962}  # the year an edition came out: its yields table's page


def fix(name):
    return (FIX / name).read_bytes()


def mospi(key, base):
    return e.mospi_points(key, fix(f"mospi_{key}_{base}.json"))


def local_mode(test):
    """The local app: sites may be read and caches sit under the library, whatever an imported hosted server set."""
    for p in (patch.object(sources, "SITE_API", True), patch.object(server, "CACHE_HOME", None)):
        p.start()
        test.addCleanup(p.stop)


class FakeSites:
    """sources.Client's get() over the fixtures; `refuse` lists URLs the site refuses (a part of one is enough)."""

    def __init__(self, refuse=()):
        self.refuse, self.urls = tuple(refuse), []
        self.pages = {e.RBI_HOME: "rbi_home.html", e.HANDBOOK: "rbi_handbook.html", RATES: "rbi_rates_2026.html", YIELDS: "rbi_yields_2026.html"}
        for key, (_, queries) in e.MOSPI_SERIES.items():
            for base, q in queries:
                self.pages[e.MOSPI + q] = f"mospi_{key}_{base}.json"

        for y, n in OLDER.items():
            self.pages[(e.HANDBOOK, y)] = f"rbi_handbook_{y}.html"
            self.pages[f"{e.RBI}/Scripts/PublicationsView.aspx?id={n}"] = f"rbi_yields_{y}.html"

    def get(self, url, *a, check=None, form=None, **k):
        self.urls.append(url)
        assert sources.allowed(url, e.HOSTS), url
        if any(r in url for r in self.refuse):
            raise sources.Offline("MoSPI and RBI didn’t answer in time. Try again in a minute.")
        if form:  # the handbook's year list posts its form; a year it can't show gives the latest edition, as RBI's page does
            assert form["__VIEWSTATE"] and "UsrFontCntr$btn" in form, form
            url = (url, form["hdnYear"]) if (url, form["hdnYear"]) in self.pages else url
        data = fix(self.pages[url])
        if check is not None and not check(data):
            raise sources.Offline("MoSPI and RBI sent a page instead of data (it may be blocking automated requests). Try again in a minute.")
        return data, 60.0


class MoSPI(unittest.TestCase):
    def test_cpi_prints_its_change(self):
        new, old = mospi("cpi", "2024"), mospi("cpi", "2012")
        self.assertEqual(new[date(2026, 10, 31)], 6.09)
        self.assertNotIn(date(2025, 12, 31), new, "the 2024 base's first year has no change from a year before")
        self.assertEqual(old[date(2025, 12, 31)], 1.33)

    def test_wpi_change_worked_out_from_the_index(self):
        """WPI prints only the index: Oct 2026 113.3 against Oct 2025 on the same base."""
        rows = {(r["year"], r["month"]): float(r["index_value"]) for r in json.loads(fix("mospi_wpi_2022-23.json"))["data"]}
        want = round((rows[(2026, "October")] / rows[(2025, "October")] - 1) * 100, 2)
        self.assertEqual(mospi("wpi", "2022-23")[date(2026, 10, 31)], want)
        self.assertNotIn(date(2023, 4, 30), mospi("wpi", "2022-23"), "no year before on this base")

    def test_iip_and_gdp(self):
        self.assertEqual(mospi("iip", "2022-23")[date(2026, 10, 31)], 13.2)
        gdp = mospi("gdp", "2022-23")
        self.assertEqual(gdp[date(2026, 9, 30)], 7.9, "Q2 of 2026-27 ends in September 2026, at constant prices")
        self.assertEqual(gdp[date(2026, 6, 30)], 7.8)
        self.assertIn(date(2024, 3, 31), gdp, "Q4 of 2023-24 ends in March 2024")

    def test_no_data_and_not_mospi(self):
        self.assertEqual(e.mospi_points("cpi", b'{"data":[],"msg":"No Data Found","statusCode":true}'), {})
        with self.assertRaises(ValueError):
            e.mospi_points("cpi", b"<html>busy</html>")

    def test_splice_newest_base_wins(self):
        pts, bases = e.splice([("2022-23", mospi("iip", "2022-23")), ("2011-12", mospi("iip", "2011-12"))])
        self.assertEqual([b["base"] for b in bases], ["2011-12", "2022-23"])
        self.assertEqual((bases[1]["from"], bases[0]["to"]), ("2023-04-30", "2023-03-31"), "the new base from its first month")
        self.assertEqual(len({p["date"] for p in pts}), len(pts))
        self.assertEqual(pts, sorted(pts, key=lambda p: p["date"]))

    def test_quarter_label(self):
        self.assertEqual(e._label("2026-09-30", "quarterly"), "Jul–Sep 2026 (Q2 FY27)")
        self.assertEqual(e._label("2026-03-31", "quarterly"), "Jan–Mar 2026 (Q4 FY26)")
        self.assertEqual(e._label("2026-10-31", "monthly"), "Oct 2026")


class RBI(unittest.TestCase):
    def test_home_rates(self):
        r = e.home_rates(fix("rbi_home.html"))
        self.assertEqual(r["repo"], 5.5)
        self.assertEqual(r["gsec"], {"bond": "6.94% GS 2036", "yield": 7.284, "date": "2026-12-01"},
                         "the bond closest to ten years after the 'as on' date; the old date in an HTML comment is ignored")
        self.assertIsNone(e.home_rates("<p>Policy Repo Rate : 6.00%</p><p>7.10% GS 2029 : 6.5% # as on May 2, 2026</p>")["gsec"],
                          "no bond near ten years: no 10-year yield")

    def test_handbook_tables_by_title(self):
        self.assertEqual(e.handbook_tables(fix("rbi_handbook.html")), {"edition": "2025-26", "rates": RATES, "yields": YIELDS})

    def test_repo_changes_two_editions(self):
        """2025-26 prints it as Table 40, 2024-25 as Table 43; the repo column is found by its heading."""
        new, old = e.repo_changes(fix("rbi_rates_2026.html")), e.repo_changes(fix("rbi_rates_2025.html"))
        self.assertEqual(new[-3:], [(date(2025, 4, 9), 6.0), (date(2025, 6, 6), 5.5), (date(2025, 12, 5), 5.25)])
        self.assertEqual(old[-1], (date(2025, 2, 7), 6.25))
        self.assertEqual(dict(new)[date(2020, 5, 22)], 4.0)
        both = set(dict(new)) & set(dict(old))
        self.assertGreater(len(both), 40)
        self.assertTrue(all(dict(new)[d] == dict(old)[d] for d in both), "the two editions agree")
        self.assertEqual(e._title(fix("rbi_rates_2026.html")), "Table 40: Major Monetary Policy Rates and Reserve Requirements")

    def test_ten_year_two_editions(self):
        new, old = e.ten_year(fix("rbi_yields_2026.html")), e.ten_year(fix("rbi_yields_2025.html"))
        self.assertEqual((new[0], new[-1]), ({"date": "2023-04-30", "value": 7.1776}, {"date": "2026-06-30", "value": 6.7362}))
        self.assertEqual(old[0], {"date": "2022-04-30", "value": 7.1769})
        a, b = {p["date"]: p["value"] for p in new}, {p["date"]: p["value"] for p in old}
        for d in a.keys() & b.keys():  # a later edition may revise the fourth decimal
            self.assertAlmostEqual(a[d], b[d], delta=0.005, msg=d)
        self.assertGreater(len(a.keys() & b.keys()), 20)
        self.assertNotEqual(e.ten_year(fix("rbi_yields_2026.html"), "9")[-1]["value"], new[-1]["value"], "row 10, not 9")

    def test_older_editions(self):
        """2022-23, 2019-20 and 2016-17 print the table as 180, 179 and 187 ("Month-End" in the oldest), the edition
        with or without "the" and a comma; each holds three years and the next year's first four months."""
        for y, n in OLDER.items():
            t = e.handbook_tables(fix(f"rbi_handbook_{y}.html"))
            self.assertEqual(t["edition"], f"{int(y) - 1}-{y[2:]}")
            self.assertEqual(t["yields"], f"{e.RBI}/Scripts/PublicationsView.aspx?id={n}")
            pts = e.ten_year(fix(f"rbi_yields_{y}.html"))
            self.assertEqual((pts[0]["date"], pts[-1]["date"], len(pts)), (f"{int(y) - 3}-04-30", f"{y}-07-31", 40))
        self.assertEqual(e.ten_year(fix("rbi_yields_2017.html"))[0]["value"], 8.8902)

    def test_year_form(self):
        f = e.year_form(fix("rbi_handbook.html"), 2023)
        self.assertEqual(f["hdnYear"], "2023")
        self.assertEqual(f["UsrFontCntr$btn"], "")
        self.assertTrue(f["__VIEWSTATE"].startswith("/wEP") and f["__EVENTVALIDATION"])
        self.assertIsNone(e.year_form("<p>no form</p>", 2023))

    def test_month_ends(self):
        pts = e.month_ends([(date(2025, 6, 6), 5.5), (date(2025, 12, 5), 5.25)], date(2026, 1, 15))
        self.assertEqual([p["value"] for p in pts], [5.5] * 6 + [5.25], "June to November, then December")
        self.assertEqual(pts[0]["date"], "2025-06-30")


class Fetch(unittest.TestCase):
    def test_everything(self):
        c = FakeSites()
        r = e.fetch(c, TODAY)
        self.assertEqual(r["problems"], [])
        s = {x["key"]: x for x in r["series"]}
        self.assertEqual(list(s), ["cpi", "wpi", "iip", "gdp", "repo", "gsec10"])
        self.assertEqual(s["cpi"]["latest"], {"date": "2026-10-31", "value": 6.09, "period": "Oct 2026"})
        self.assertEqual(s["cpi"]["link"], "https://esankhyiki.mospi.gov.in/macroindicators?product=cpi")
        self.assertEqual(s["gdp"]["latest"]["period"], "Jul–Sep 2026 (Q2 FY27)")
        self.assertEqual(s["gsec10"]["latest"]["value"], 7.284)
        self.assertIn("6.94% GS 2036", s["gsec10"]["cite"])
        self.assertIsNone(s["gsec10"]["link"], "RBI asks for permission before deep links: cited, not linked")
        repo = s["repo"]
        self.assertEqual(repo["latest"]["value"], 5.5)
        self.assertNotIn("since", repo["latest"], "changed after the handbook: the day isn't known")
        self.assertEqual(repo["points"][-1], {"date": "2026-12-03", "value": 5.5}, "today's rate ends the line")
        self.assertEqual(repo["points"][-2]["value"], 5.25)
        self.assertIn("2025-26, Table 40", repo["cite"])
        for x in r["series"]:
            self.assertTrue(x["points"] and x["points"][0]["date"] >= "2016", x["key"])
            self.assertTrue(x["meaning"] and x["name"] and x["source"] in ("MoSPI", "RBI"))
        self.assertEqual(len(c.urls), 18, "eight MoSPI calls, four RBI pages, three older editions' lists and tables")
        g = s["gsec10"]["points"]
        self.assertEqual((g[0]["date"], g[-1]["date"]), ("2016-12-31", "2026-12-01"), "ten years back from today's yield")
        months = [p["date"][:7] for p in g[:-1]]
        self.assertEqual(len(months), len(set(months)), "no month twice where editions overlap")
        self.assertEqual(len(months), 115, "every month from Dec 2016 to Jun 2026")
        self.assertEqual(next(p for p in g if p["date"] == "2023-07-31")["value"], 7.1984)
        self.assertIn("2022-23, 2019-20, 2016-17 editions", s["gsec10"]["cite"])

    def test_older_editions_fail_softly(self):
        r = e.fetch(FakeSites(refuse=[f"{e.RBI}/Scripts/PublicationsView.aspx?id=19912"]), TODAY)
        g = {x["key"]: x for x in r["series"]}["gsec10"]["points"]
        self.assertEqual(g[0]["date"], "2020-04-30", "the 2022-23 edition read; the 2019-20 one refused")
        self.assertEqual(r["problems"], ["RBI's older Handbook editions couldn't all be read just now, so the 10-year yield goes back only to Apr 2020."])

    def test_a_stale_form_shows_the_latest_edition(self):
        """When RBI's page ignores the posted year it shows the latest edition: that is not taken as an older one."""
        c = FakeSites()
        for y in OLDER:
            del c.pages[(e.HANDBOOK, y)]
        r = e.fetch(c, TODAY)
        g = {x["key"]: x for x in r["series"]}["gsec10"]
        self.assertEqual(g["points"][0]["date"], "2023-04-30")
        self.assertEqual(len(r["problems"]), 1)

    def test_a_refused_site_leaves_the_other(self):
        r = e.fetch(FakeSites(refuse=["api.mospi.gov.in"]), TODAY)
        self.assertEqual([x["key"] for x in r["series"]], ["repo", "gsec10"])
        self.assertTrue(any("didn’t answer" in p for p in r["problems"]))
        r = e.fetch(FakeSites(refuse=["rbi.org.in"]), TODAY)
        self.assertEqual([x["key"] for x in r["series"]], ["cpi", "wpi", "iip", "gdp"])
        self.assertIn("RBI's repo rate couldn't be read just now.", r["problems"])

    def test_only_the_handbook_when_the_home_page_fails(self):
        r = e.fetch(FakeSites(refuse=[e.RBI_HOME]), TODAY)
        s = {x["key"]: x for x in r["series"]}
        self.assertEqual(s["repo"]["latest"]["since"], "2025-12-05")
        self.assertEqual(s["gsec10"]["latest"], {"date": "2026-06-30", "value": 6.7362, "period": "30 Jun 2026"})

    def test_hosts_are_published_not_exchange_interfaces(self):
        for url in [e.RBI_HOME, e.HANDBOOK, RATES, e.MOSPI + e.MOSPI_SERIES["cpi"][1][0][1]]:
            self.assertTrue(sources.allowed(url, e.HOSTS))
            self.assertFalse(sources.site_api(url))


class Endpoints(unittest.TestCase):
    def setUp(self):
        local_mode(self)
        server._clients.clear()
        self.addCleanup(server._clients.clear)

    def test_local(self):
        with patch.object(server, "economy_client", return_value=FakeSites()):
            r = TestClient(server.app).get("/api/economy")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["series"]), 6)

    def test_hosted(self):
        with patch.object(server, "economy_client", return_value=FakeSites()):
            r = TestClient(demo_server.app).get("/api/economy")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["series"]), 6)


if __name__ == "__main__":
    unittest.main()
