"""Tests for partner classes (Runroom Academy first). Run: python3 -m unittest discover tests

Fixtures in fixtures/partner-runroom/ are Runroom's public Ti.to feeds as saved on
2 December 2026: the list feed and the event feeds of its two upcoming classes.
"""

import contextlib
import datetime as dt
import io
import json
import os
import re
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import build  # noqa: E402
import verify  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "partner-runroom")
SAMPLE = os.path.join(ROOT, "docs", "sample-workshops.json")
ACCOUNT = "sense-respond-learning-by-runroom-academy"
FEED = f"https://checkout.tito.io/{ACCOUNT}"
STRATEGY = "certificado-en-lean-product-strategy"
DISCOVERY = "certificado-en-lean-product-discovery"
DEC_2 = dt.date(2026, 12, 2)

with open(os.path.join(ROOT, "partners.json"), encoding="utf-8") as _fh:
    RUNROOM = json.load(_fh)[0]


def fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as fh:
        return json.load(fh)


def feed_get(list_body=None, events=None, fail_list=False, fail_events=(), calls=None):
    """Stand-in for build.get serving Runroom's feeds. Bodies are dicts (JSON-encoded here) or
    strings (sent as-is, e.g. broken JSON)."""
    list_body = fixture("list.json") if list_body is None else list_body
    events = events or {}

    def get(url, headers=None, timeout=30):
        if calls is not None:
            calls.append(url)
        assert url.startswith(FEED), url
        rest = url[len(FEED):]
        if rest == ".json":
            if fail_list:
                raise urllib.error.URLError("connection refused")
            body = list_body
        else:
            slug = rest.lstrip("/")[:-len(".json")]
            if slug in fail_events:
                raise urllib.error.HTTPError(url, 500, "Server Error", {}, None)
            body = events[slug] if slug in events else fixture(f"event-{slug}.json")
        return body if isinstance(body, str) else json.dumps(body)
    return get


def upcoming_item(title="Certificado en X", slug="certificado-en-x", time="June 1st–3rd, 2027",
                  **kw):
    item = {"title": title, "url": f"https://ti.to/{ACCOUNT}/{slug}", "time": time,
            "location": "Barcelona, España", "banner_url": None,
            "translations": {"en": {"time": time, "title": title}}}
    item.update(kw)
    return item


def list_with(*items):
    return {"events": {"past": [], "unscheduled": [], "upcoming": list(items)}}


def release(price, display_state="available", state="on_sale", **kw):
    r = {"title": "t", "price": price, "state": state, "display_state": display_state}
    r.update(kw)
    return r


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

class PartnerConfig(unittest.TestCase):
    def write(self, data):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(data, tmp)
        tmp.close()
        self.addCleanup(os.unlink, tmp.name)
        return tmp.name

    def test_repo_config_loads(self):
        partners = build.load_partners(os.path.join(ROOT, "partners.json"))
        self.assertEqual([p["id"] for p in partners], ["runroom"])
        self.assertEqual(partners[0]["tito_account"], ACCOUNT)

    def test_missing_file_means_no_partners(self):
        self.assertEqual(build.load_partners("/nonexistent/partners.json"), [])

    def test_account_handle_checked(self):
        for bad in ("runroom/../x", "run room", "runroom?x=1", "runroom.json", ""):
            with self.assertRaises(ValueError, msg=bad):
                build.load_partners(self.write([dict(RUNROOM, tito_account=bad)]))

    def test_other_checks(self):
        bad_configs = [
            {"not": "a list"},
            [dict(RUNROOM), dict(RUNROOM)],                      # duplicate id
            [dict(RUNROOM, id="Run Room")],                      # id charset
            [dict(RUNROOM, url="javascript:alert(1)")],          # url scheme
            [{k: v for k, v in RUNROOM.items() if k != "name"}],  # missing key
        ]
        for data in bad_configs:
            with self.assertRaises(ValueError, msg=data):
                build.load_partners(self.write(data))


# --------------------------------------------------------------------------
# Date labels
# --------------------------------------------------------------------------

class DateLabels(unittest.TestCase):
    TABLE = [
        ("May 11th, 2027", "2027-05-11", "2027-05-11"),
        ("May 11th–13th, 2027", "2027-05-11", "2027-05-13"),
        ("May 30th–June 2nd, 2027", "2027-05-30", "2027-06-02"),
        ("December 30th, 2027–January 2nd, 2028", "2027-12-30", "2028-01-02"),
    ]

    def check(self, text, start, end):
        got = build.parse_tito_date_label(text)
        self.assertEqual(got, (dt.date.fromisoformat(start), dt.date.fromisoformat(end)), text)

    def test_table(self):
        for text, start, end in self.TABLE:
            self.check(text, start, end)

    def test_dashes_case_and_spaces(self):
        self.check("May 11th—13th, 2027", "2027-05-11", "2027-05-13")   # em dash
        self.check("May 11th-13th, 2027", "2027-05-11", "2027-05-13")   # hyphen
        self.check("  MAY  30th – june 2nd ,2027 ", "2027-05-30", "2027-06-02")
        self.check("december 30th, 2027 - January 2nd, 2028", "2027-12-30", "2028-01-02")

    def test_fixture_labels(self):
        upcoming = fixture("list.json")["events"]["upcoming"]
        self.assertEqual([build.parse_tito_date_label(e["translations"]["en"]["time"])
                          for e in upcoming],
                         [(dt.date(2027, 5, 11), dt.date(2027, 5, 13)),
                          (dt.date(2027, 5, 18), dt.date(2027, 5, 27))])

    def test_never_guesses(self):
        for text in (None, "", "TBA", "Coming soon", "May 2027", "11 May 2027",
                     "May 11th", "May 11th–13th", "Mayo 11, 2027", "May 32nd, 2027",
                     "February 30th, 2027", "May 13th–11th, 2027",
                     "May 11th, 2027 9:00am", "11/05/2027", "May 11th–13th, 2027, 2028",
                     "January 2nd, 2028–December 30th, 2027"):
            self.assertIsNone(build.parse_tito_date_label(text), text)

    def test_round_trip_with_format_range(self):
        base = dt.date(2026, 11, 20)
        n = 0
        for offset in range(0, 800, 7):
            start = base + dt.timedelta(days=offset)
            for length in (0, 1, 2, 9, 13, 20, 45, 400):
                end = start + dt.timedelta(days=length)
                label = build.format_range(start, end)
                self.assertEqual(build.parse_tito_date_label(label), (start, end), label)
                n += 1
        self.assertGreater(n, 900)


# --------------------------------------------------------------------------
# Prices
# --------------------------------------------------------------------------

class PartnerPricing(unittest.TestCase):
    def test_fixtures(self):
        # Early birds are on sale; the "Ticket estándar" releases are on_sale by `state` but
        # display_state "upcoming", so they don't count.
        strat = fixture(f"event-{STRATEGY}.json")["event"]["releases"]
        disc = fixture(f"event-{DISCOVERY}.json")["event"]["releases"]
        self.assertEqual(build.partner_pricing(strat), (325.0, False))
        self.assertEqual(build.partner_pricing(disc), (750.0, False))

    def test_cheapest_available_only(self):
        rels = [release("100.0", display_state="upcoming"), release("300.0"),
                release("200.0"), release("50.0", secret=True),
                release("10.0", display_state="sold_out", state="sold_out")]
        self.assertEqual(build.partner_pricing(rels), (200.0, False))

    def test_sold_out_when_every_release_says_so(self):
        rels = [release("100.0", display_state="sold_out", state="sold_out"),
                release("200.0", display_state="sold_out")]
        self.assertEqual(build.partner_pricing(rels), (None, True))

    def test_not_yet_on_sale_is_not_sold_out(self):
        rels = [release("100.0", display_state="upcoming"), release("200.0", display_state="ended")]
        self.assertEqual(build.partner_pricing(rels), (None, False))

    def test_state_used_when_display_state_missing(self):
        rels = [release("100.0", display_state=None), release("90.0", display_state=None,
                                                             state="off_sale")]
        self.assertEqual(build.partner_pricing(rels), (100.0, False))

    def test_no_releases(self):
        self.assertEqual(build.partner_pricing([]), (None, None))
        self.assertEqual(build.partner_pricing([release("x")]), (None, False))


# --------------------------------------------------------------------------
# Fetching one partner
# --------------------------------------------------------------------------

class FetchPartner(unittest.TestCase):
    def fetch(self, today=DEC_2, **kw):
        with mock.patch.object(build, "get", feed_get(**kw)), \
                contextlib.redirect_stdout(io.StringIO()):
            return build.fetch_partner(RUNROOM, today)

    def test_fixtures(self):
        calls = []
        events, alerts = self.fetch(calls=calls)
        self.assertEqual(alerts, [])
        self.assertEqual(calls, [f"{FEED}.json", f"{FEED}/{STRATEGY}.json",
                                 f"{FEED}/{DISCOVERY}.json"])
        self.assertEqual([e["slug"] for e in events], [STRATEGY, DISCOVERY])
        s = events[0]
        self.assertEqual(s["title"], "Certificado en Lean Product Strategy")
        self.assertEqual(s["url"], f"https://ti.to/{ACCOUNT}/{STRATEGY}")
        self.assertEqual((s["start"], s["end"]), ("2027-05-11", "2027-05-13"))
        self.assertEqual(s["date_label"], "May 11th–13th, 2027")
        self.assertEqual(s["location"], "Barcelona, España")
        self.assertEqual((s["price_from"], s["currency"], s["sold_out"]), (325.0, "EUR", False))
        self.assertEqual(events[1]["price_from"], 750.0)
        self.assertTrue(s["banner"].startswith("https://do3z7e6uuakno.cloudfront.net/"))
        self.assertEqual((s["partner"], s["partner_name"], s["language"]),
                         ("runroom", "Runroom Academy", "es"))
        self.assertIsNone(s["start_at"])
        self.assertIsNone(s["timezone"])
        # Same keys as our own events, plus the partner ones.
        own = {"title", "slug", "url", "start", "end", "date_label", "location", "banner",
               "price_from", "currency", "start_at", "end_at", "timezone", "sold_out", "region"}
        self.assertEqual(set(s) - own,
                         {"partner", "partner_name", "partner_url", "language", "language_label"})
        self.assertTrue(own <= set(s))

    def test_past_and_in_progress_dropped(self):
        events, _ = self.fetch(today=dt.date(2027, 5, 11))   # Strategy starts today
        self.assertEqual([e["slug"] for e in events], [DISCOVERY])
        events, _ = self.fetch(today=dt.date(2027, 5, 18))
        self.assertEqual(events, [])

    def test_only_upcoming_read(self):
        body = fixture("list.json")
        body["events"]["past"].append(upcoming_item(time="June 1st–3rd, 2027", slug="p"))
        body["events"]["unscheduled"].append(upcoming_item(slug="u"))
        events, _ = self.fetch(list_body=body)
        self.assertEqual([e["slug"] for e in events], [STRATEGY, DISCOVERY])

    def test_english_time_preferred(self):
        item = upcoming_item(time="11 al 13 de junio", slug="x")
        item["translations"]["en"]["time"] = "June 11th–13th, 2027"
        events, alerts = self.fetch(list_body=list_with(item), events={"x": {"event": {}}})
        self.assertEqual(events[0]["start"], "2027-06-11")
        self.assertEqual(alerts, [])
        del item["translations"]
        item["time"] = "June 11th–13th, 2027"
        events, _ = self.fetch(list_body=list_with(item), events={"x": {"event": {}}})
        self.assertEqual(events[0]["start"], "2027-06-11")

    def test_unreadable_date_skips_only_that_event(self):
        body = fixture("list.json")
        body["events"]["upcoming"][0]["translations"]["en"]["time"] = "Mayo 2027"
        body["events"]["upcoming"][0]["time"] = "Mayo 2027"
        events, alerts = self.fetch(list_body=body)
        self.assertEqual([e["slug"] for e in events], [DISCOVERY])
        self.assertEqual([a["kind"] for a in alerts], ["date_unreadable"])
        self.assertIn("Mayo 2027", alerts[0]["detail"])

    def test_event_feed_failure_lists_without_price(self):
        events, alerts = self.fetch(fail_events=(STRATEGY,))
        self.assertEqual([e["slug"] for e in events], [STRATEGY, DISCOVERY])
        self.assertEqual((events[0]["price_from"], events[0]["currency"], events[0]["sold_out"]),
                         (None, None, None))
        self.assertEqual(events[1]["price_from"], 750.0)
        self.assertEqual([a["kind"] for a in alerts], ["event_feed_failed"])

    def test_event_feed_bad_json(self):
        events, alerts = self.fetch(events={STRATEGY: "<html>nope"})
        self.assertIsNone(events[0]["price_from"])
        self.assertEqual([a["kind"] for a in alerts], ["event_feed_failed"])

    def test_missing_title_or_url_skipped(self):
        items = [upcoming_item(title="", slug="a"), upcoming_item(slug="b", url=None),
                 upcoming_item(slug="c", url="javascript:alert(1)"), "junk",
                 upcoming_item(slug="d")]
        events, alerts = self.fetch(list_body=list_with(*items), events={"d": {"event": {}}})
        self.assertEqual([e["slug"] for e in events], ["d"])
        self.assertEqual(alerts, [])

    def test_list_feed_failures_raise(self):
        for kw in ({"fail_list": True}, {"list_body": "not json"}, {"list_body": {}},
                   {"list_body": {"events": {"past": []}}},
                   {"list_body": {"events": {"upcoming": "x"}}}):
            with self.assertRaises((OSError, ValueError, KeyError, TypeError), msg=kw):
                self.fetch(**kw)


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

def partner_events():
    with mock.patch.object(build, "get", feed_get()), contextlib.redirect_stdout(io.StringIO()):
        return build.fetch_partner(RUNROOM, DEC_2)[0]


class PartnerRendering(unittest.TestCase):
    def setUp(self):
        self.events = partner_events()
        self.page = build.render_page(self.events, "x", "2026-12-02T11:00:00+00:00")

    def card(self, slug):
        return re.search(rf'<article class="ws" id="runroom-{slug}">.*?</article>',
                         self.page, re.S).group(0)

    def jsonld_events(self):
        graph = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>',
                                     self.page, re.S).group(1))["@graph"]
        return [n for n in graph if n["@type"] == "Event"]

    def test_partner_line(self):
        card = self.card(STRATEGY)
        self.assertIn(
            '<p class="ws-partner">In Spanish · Offered by '
            f'<a href="https://ti.to/{ACCOUNT}?source=workshops-page">Runroom Academy</a>, '
            'an S&amp;R Certified Training Partner</p>', card)
        # Under the title, before the date line.
        self.assertLess(card.index("ws-title"), card.index("ws-partner"))
        self.assertLess(card.index("ws-partner"), card.index("ws-when"))

    def test_card_facts(self):
        card = self.card(STRATEGY)
        self.assertNotIn("ws-time", card)
        self.assertIn('<time datetime="2027-05-11">May 11th</time>–'
                      '<time datetime="2027-05-13">13th, 2027</time>', card)
        self.assertIn('<p class="ws-where">Barcelona, España</p>', card)
        self.assertIn('<p class="ws-price">From €325</p>', card)
        self.assertIn('<p class="ws-price">From €750</p>', self.card(DISCOVERY))
        self.assertIn('<h2 class="ws-title" lang="es">', card)
        tagged = f"https://ti.to/{ACCOUNT}/{STRATEGY}?source=workshops-page"
        self.assertEqual(card.count(f'href="{tagged}"'), 3)  # banner, title, button
        self.assertIn(">Register<", card)

    def test_sold_out_partner_card(self):
        e = dict(self.events[0], sold_out=True, price_from=None)
        card = build.card_html(e, "a")
        self.assertIn('<p class="ws-price">Sold out</p>', card)
        self.assertIn(">See details<", card)

    def test_jsonld(self):
        ev = self.jsonld_events()[0]
        self.assertEqual(ev["organizer"], {"@type": "Organization", "name": "Runroom Academy",
                                           "url": f"https://ti.to/{ACCOUNT}"})
        self.assertEqual(ev["inLanguage"], "es")
        self.assertEqual(ev["description"],
                         "Taught in Spanish by Runroom Academy, a Sense & Respond Learning "
                         "Certified Training Partner. Curriculum by Sense & Respond Learning.")
        self.assertNotIn("sponsor", ev)
        self.assertEqual((ev["startDate"], ev["endDate"]), ("2027-05-11", "2027-05-13"))
        self.assertEqual(ev["offers"]["priceCurrency"], "EUR")
        self.assertEqual(ev["offers"]["price"], "325.00")
        self.assertEqual(ev["offers"]["availability"], "https://schema.org/InStock")
        self.assertEqual(ev["url"], f"https://ti.to/{ACCOUNT}/{STRATEGY}")
        self.assertEqual(ev["@id"], f"{build.SITE_URL}/#runroom-{STRATEGY}")
        self.assertEqual(ev["eventAttendanceMode"],
                         "https://schema.org/OfflineEventAttendanceMode")

    def test_own_events_keep_our_organizer(self):
        own = {"title": "LPS", "slug": "lps", "url": "https://ti.to/sense-respond-learning/lps",
               "start": "2027-01-05", "end": "2027-01-06", "date_label": "x", "location": None}
        ev = build.event_schema(own, "lps")
        self.assertEqual(ev["organizer"], {"@id": build.ORGANIZER["@id"]})
        self.assertNotIn("inLanguage", ev)

    def test_llms(self):
        text = build.render_llms(self.events, "x")
        self.assertIn(
            f"- [Certificado en Lean Product Strategy]({build.SITE_URL}/#runroom-{STRATEGY}): "
            "May 11th–13th, 2027. In Spanish, offered by Runroom Academy (S&R Certified "
            "Training Partner). Barcelona, España. From €325. "
            f"Register at https://ti.to/{ACCOUNT}/{STRATEGY}", text)

    def test_anchor_cannot_collide_with_ours(self):
        own = dict(self.events[0])
        for k in ("partner", "partner_name", "partner_url", "language", "language_label"):
            own.pop(k)
        self.assertEqual(build.assign_anchors([own, self.events[0]]),
                         [STRATEGY, f"runroom-{STRATEGY}"])

    def test_still_three_scripts(self):
        self.assertEqual(len(re.findall(r"<script\b", self.page)), 3)


# --------------------------------------------------------------------------
# main(): merging and failure rules
# --------------------------------------------------------------------------

class PartnerMain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "public")
        self.alerts_path = os.path.join(self.tmp.name, "alerts.json")
        self.day = DEC_2
        self.patches = [mock.patch.object(build, "OUT_DIR", self.out),
                        mock.patch.object(build, "TOKEN", ""),
                        mock.patch.object(build, "PARTNERS_FILE",
                                          os.path.join(ROOT, "partners.json")),
                        mock.patch.object(build, "ALERTS_PATH", self.alerts_path),
                        mock.patch.object(build, "today", lambda: self.day)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def run_main(self, *argv, **feed):
        out = io.StringIO()
        with mock.patch.object(build, "get", feed_get(**feed)), contextlib.redirect_stdout(out):
            code = build.main(list(argv) or ["--from-json", SAMPLE])
        return code, out.getvalue()

    def published(self):
        with open(os.path.join(self.out, "workshops.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def snapshot(self):
        files = {}
        for name in sorted(os.listdir(self.out)):
            with open(os.path.join(self.out, name), encoding="utf-8") as fh:
                files[name] = fh.read()
        return files

    def alerts(self):
        with open(self.alerts_path, encoding="utf-8") as fh:
            return json.load(fh)["alerts"]

    def partner_slugs(self):
        return [e["slug"] for e in self.published()["events"] if e.get("partner")]

    def test_merged_by_date_and_verified(self):
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        data = self.published()
        self.assertEqual(self.partner_slugs(), [STRATEGY, DISCOVERY])
        starts = [e["start"] for e in data["events"]]
        self.assertEqual(starts, sorted(starts))
        self.assertEqual(data["partners"], [{"id": "runroom", "name": "Runroom Academy",
                                             "source": "live", "failing_since": None,
                                             "count": 2}])
        self.assertEqual(data["template_version"], 8)
        self.assertEqual(self.alerts(), [])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(verify.main(["verify.py", self.out]), 0)

    def test_from_json_never_doubles_partner_events(self):
        self.run_main()
        code, _ = self.run_main("--from-json", os.path.join(self.out, "workshops.json"),
                                "--force")
        self.assertEqual(code, 0)
        self.assertEqual(self.partner_slugs(), [STRATEGY, DISCOVERY])

    def test_unchanged_partner_writes_nothing(self):
        self.run_main()
        before = self.snapshot()
        code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("Nothing written", out)
        self.assertEqual(self.snapshot(), before)

    def test_feed_failure_keeps_previous_then_stays_quiet_then_fails_after_7_days(self):
        self.run_main()
        # Day 1 of failure: keep Runroom's classes, record failing_since, write once.
        self.day = DEC_2 + dt.timedelta(days=1)
        code, out = self.run_main(fail_list=True)
        self.assertEqual(code, 0, out)
        self.assertIn("::warning::Runroom Academy feed: feed_failed", out)
        self.assertEqual(self.partner_slugs(), [STRATEGY, DISCOVERY])
        status = self.published()["partners"][0]
        self.assertEqual((status["source"], status["failing_since"]), ("previous", "2026-12-03"))
        self.assertEqual([a["kind"] for a in self.alerts()], ["feed_failed"])
        self.assertEqual(self.alerts()[0]["first_seen"], "2026-12-03")
        before = self.snapshot()

        # Days 2 to 7 past the first failure: same state, so no write.
        for d in (2, 5, 8):
            self.day = DEC_2 + dt.timedelta(days=d)
            code, out = self.run_main(fail_list=True)
            self.assertEqual(code, 0, out)
            self.assertIn("Nothing written", out)
            self.assertEqual(self.snapshot(), before)

        # More than 7 days: the build fails and the page stays as it was.
        self.day = DEC_2 + dt.timedelta(days=9)
        code, out = self.run_main(fail_list=True)
        self.assertEqual(code, 1)
        self.assertIn("::error::Runroom Academy feed: stale", out)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual([a["kind"] for a in self.alerts()], ["stale"])

        # Recovery: live again, written, alerts clear.
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.published()["partners"][0]["source"], "live")
        self.assertIsNone(self.published()["partners"][0]["failing_since"])
        self.assertEqual(self.alerts(), [])

    def test_steady_feed_then_one_bad_day_does_not_fail(self):
        # The data hasn't changed for weeks, so workshops.json is old. One bad day is day 1.
        self.run_main()
        self.day = DEC_2 + dt.timedelta(days=40)
        code, out = self.run_main(fail_list=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.published()["partners"][0]["failing_since"], "2027-01-11")

    def test_previous_events_rechecked_against_today(self):
        self.run_main()
        self.day = dt.date(2027, 5, 11)      # Strategy starts today
        code, _ = self.run_main(fail_list=True)
        self.assertEqual(code, 0)
        self.assertEqual(self.partner_slugs(), [DISCOVERY])

    def test_zero_events_accepted_with_alert(self):
        self.run_main()
        code, out = self.run_main(list_body=list_with())
        self.assertEqual(code, 0, out)
        self.assertEqual(self.partner_slugs(), [])
        self.assertEqual([a["kind"] for a in self.alerts()], ["zero_events"])
        # Next day, nothing upcoming before either: no alert.
        code, _ = self.run_main(list_body=list_with())
        self.assertEqual(self.alerts(), [])

    def test_event_problems_alert_but_build(self):
        body = fixture("list.json")
        body["events"]["upcoming"][1]["translations"]["en"]["time"] = "TBA"
        code, out = self.run_main(list_body=body, fail_events=(STRATEGY,))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.partner_slugs(), [STRATEGY])
        self.assertEqual(sorted(a["kind"] for a in self.alerts()),
                         ["date_unreadable", "event_feed_failed"])

    def test_partner_failure_never_blocks_our_events(self):
        code, out = self.run_main(fail_list=True)   # no previous build at all
        self.assertEqual(code, 0, out)
        self.assertEqual(self.partner_slugs(), [])
        self.assertEqual(self.published()["count"], 15)

    def test_our_empty_list_guard_not_masked_by_partners(self):
        self.run_main()
        before = self.snapshot()
        out = io.StringIO()
        with mock.patch.object(build, "get", feed_get()), \
                mock.patch.object(build, "fetch_from_timeline", return_value=[]), \
                contextlib.redirect_stdout(out):
            code = build.main([])
        self.assertEqual(code, 1)
        self.assertIn("fetched 0 event(s) but the last good build had 15", out.getvalue())
        self.assertEqual(self.snapshot(), before)

    def test_bad_partner_config_fails(self):
        bad = os.path.join(self.tmp.name, "bad.json")
        with open(bad, "w", encoding="utf-8") as fh:
            json.dump([dict(RUNROOM, tito_account="x/y")], fh)
        with mock.patch.object(build, "PARTNERS_FILE", bad):
            code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("bad partner config", out)
        self.assertFalse(os.path.exists(self.out))


if __name__ == "__main__":
    unittest.main()
