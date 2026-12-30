"""Programs, mentorships, competitions and clubs: the scout's second pass.

Nothing here touches the network. Pages are strings, the WordPress feed and
the club directory are stubbed, and the user is the made-up Sam Rivera.
"""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _fixture  # noqa: F401
import internships
import opportunities as opp

TODAY = dt.date(2026, 12, 1)
PROFILE = _fixture.PROFILE


def tmp_tracker(rows=None):
    path = os.path.join(tempfile.mkdtemp(), "tracker.json")
    internships.apply({"postings": rows or []}, path)
    return path


class KindTests(unittest.TestCase):
    def test_a_record_without_a_kind_is_an_internship(self):
        self.assertEqual(internships.kind_of({}), "internship")
        self.assertEqual(internships.kind_of({"kind": "something new"}), "internship")
        self.assertEqual(internships.kind_of({"kind": "club"}), "club")

    def test_ambassador_and_fellowship_titles_are_tagged(self):
        self.assertEqual(opp.title_kind("Figma Campus Leader"), "ambassador")
        self.assertEqual(opp.title_kind("Student Ambassador Program"), "ambassador")
        self.assertEqual(opp.title_kind("Product Design Fellow"), "mentorship")
        self.assertEqual(opp.title_kind("Design Fellowship 2027"), "mentorship")

    def test_full_time_jobs_that_share_the_words_are_not(self):
        # a real false positive from a live run: an education role, not a program
        self.assertIsNone(opp.title_kind("Developer Education Lead, Claude Platform"))
        self.assertIsNone(opp.title_kind("University Partnerships Lead"))
        self.assertIsNone(opp.title_kind("Manager, Campus Ambassador Program"))
        self.assertIsNone(opp.title_kind("Senior Fellow"))
        self.assertIsNone(opp.title_kind("Product Design Intern"))


class PageStateTests(unittest.TestCase):
    def state(self, text, **entry):
        return opp.page_state(text, entry, TODAY)

    def test_the_entrys_own_phrase_wins(self):
        st = self.state("Applications are now open for the 2027 cohort.",
                        open_if=["applications are now open"])
        self.assertEqual(st["state"], "open")
        self.assertIn("now open", st["evidence"])

    def test_a_closed_sentence_is_closed(self):
        self.assertEqual(self.state("Applications are currently closed. Sign up for news.")["state"], "closed")

    def test_a_dated_window_ahead_is_upcoming_not_open(self):
        # "are open February 8-28" contains "are open" and means "not yet"
        st = self.state("Submissions are open February 8 – 28, 2027. Build an app playground.")
        self.assertEqual(st["state"], "upcoming")
        self.assertEqual((st["opens"], st["deadline"]), (dt.date(2027, 2, 8), dt.date(2027, 2, 28)))

    def test_a_window_without_a_year_that_has_passed_is_said_as_usually(self):
        st = self.state("Applications open October 1 - 31.")
        self.assertEqual(st["state"], "closed")
        self.assertTrue(st["usually"])
        self.assertEqual(st["opens"], dt.date(2027, 10, 1))

    def test_a_deadline_ahead_is_open_and_one_behind_is_closed(self):
        st = self.state("Final entry deadline: 11 March 2027.")
        self.assertEqual((st["state"], st["deadline"]), ("open", dt.date(2027, 3, 11)))
        self.assertEqual(self.state("The deadline to apply was October 3, 2026.")["state"], "closed")

    def test_rolling_is_open_and_silence_is_unknown(self):
        self.assertEqual(self.state("Each month we award a grant.", rolling=True)["state"], "open")
        self.assertEqual(self.state("A program for students.")["state"], "unknown")

    def test_two_entries_on_one_page_read_it_their_own_way(self):
        page = "Applications are closed for this semester. Each month, we award a grant of $50."
        fund = self.state(page, closed_if=["applications are closed for this semester"])
        mini = self.state(page, rolling=True, open_if=["each month, we award a grant"])
        self.assertEqual((fund["state"], mini["state"]), ("closed", "open"))


class ListTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.bundled = os.path.join(d, "bundled.json")
        self.user = os.path.join(d, "user.json")
        with open(self.bundled, "w") as fh:
            json.dump({"programs": [
                {"id": "everyone", "name": "Open to all", "kind": "competition", "url": "https://a.example/"},
                {"id": "other-school", "name": "Elsewhere", "kind": "club", "school": "nyu",
                 "url": "https://b.example/"},
                {"id": "my-school", "name": "Here", "kind": "competition", "school": "northgate",
                 "url": "https://c.example/"},
                {"id": "dropped", "name": "Not for me", "kind": "ambassador", "url": "https://d.example/"},
            ]}, fh)
        with open(self.user, "w") as fh:
            json.dump([{"id": "dropped", "off": True},
                       {"id": "mine", "name": "Added by hand", "kind": "mentorship", "url": "https://e.example/"}], fh)

    def test_school_entries_only_for_that_school_and_the_users_own_edits_apply(self):
        ids = [e["id"] for e in opp.load_programs(PROFILE, self.bundled, self.user)]
        self.assertEqual(ids, ["everyone", "my-school", "mine"])

    def test_the_bundled_list_parses_and_every_url_is_https(self):
        rows = opp.load_programs({"school_aliases": ["nyu"]}, opp.BUNDLED, "/nonexistent")
        self.assertTrue(rows)
        for e in rows:
            self.assertTrue(e["url"].startswith("https://"), e["id"])
            self.assertIn(e["kind"], internships.KINDS, e["id"])
            self.assertTrue(e.get("verified"), e["id"])


class ClubTests(unittest.TestCase):
    ENTRY = {"id": "clubs", "name": "Club directory", "host": "engage.example.edu",
             "sub_schools": ["SPS"], "name_suffixes": [" - All-University"]}

    def club(self, name, desc, **org):
        row = {"Name": name, "Description": desc, "Summary": "", "WebsiteKey": "key1"}
        row.update(org)
        return opp.club_from_org(row, self.ENTRY, PROFILE, TODAY)

    def test_a_club_that_asks_for_a_graphic_designer_is_ready_with_a_pitch(self):
        c = self.club("Paper Moon Magazine - All-University",
                      "We're looking for graphic designers to make our posters and zine layouts.")
        self.assertEqual((c["kind"], c["status"], c["role"]), ("club", "ready", "Graphic designer"))
        self.assertEqual(c["company"], "Paper Moon Magazine")
        self.assertEqual(c["url"], "https://engage.example.edu/organization/key1")
        self.assertFalse(c["form"])
        self.assertIn("asks for", c["fit_reasons"])
        # the line the page already shows carries the pitch
        self.assertIn(c["pitch"], c["how_to_apply"])
        self.assertIn("event posters", c["pitch"])

    def test_a_club_that_only_mentions_a_design_team_waits_for_a_look(self):
        c = self.club("Robotics Club", "Our design team builds the robot chassis every spring.")
        self.assertEqual(c["status"], "new")
        self.assertIn("mentions", c["fit_reasons"])

    def test_a_design_community_is_said_to_be_one(self):
        c = self.club("Design Society", "A design community for aspiring designers across campus.")
        self.assertEqual(c["role"], "Member")
        self.assertIn("Not a call for designers", c["fit_reasons"])
        self.assertIn("I'd like to join", c["pitch"])

    def test_theatre_designers_are_not_a_seat(self):
        self.assertIsNone(self.club("Lamplighters", "Artists, educators, designers and performers who love theatre."))

    def test_graduate_and_inactive_clubs_are_skipped(self):
        self.assertIsNone(self.club("MBA Design Club", "We're looking for graphic designers."))
        self.assertIsNone(self.club("Old Club", "We're looking for graphic designers.", Status="Inactive"))

    def test_a_sub_school_club_says_to_check_who_can_join(self):
        c = self.club("SPS Media Committee", "We're seeking graphic designers for our socials.")
        self.assertIn("SPS students", c["eligibility_note"])

    def test_the_directory_is_capped_and_passed_clubs_free_their_place(self):
        orgs = [{"Name": "Club %02d" % i, "Description": "We're looking for graphic designers.",
                 "WebsiteKey": "c%02d" % i} for i in range(opp.CLUB_LIMIT + 3)]
        real = opp._engage_orgs
        opp._engage_orgs = lambda host, log: orgs
        try:
            known = {"engage:example:c00": "skipped"}
            rows, failed = opp.from_engage(self.ENTRY, PROFILE, known, TODAY, lambda *a: None)
        finally:
            opp._engage_orgs = real
        self.assertEqual(len(rows), opp.CLUB_LIMIT)
        self.assertNotIn("engage:example:c00", [r["id"] for r in rows])
        self.assertEqual(failed, [])


class PitchTests(unittest.TestCase):
    def test_built_only_from_the_profile(self):
        p = opp.club_pitch(PROFILE, ["graphics"], TODAY)
        self.assertTrue(p.startswith("I'm Sam, a second-year Interaction Design student at Northgate University."))
        self.assertIn("I'd like to help with your graphics", p)
        self.assertIn("Portfolio: https://samrivera.example", p)
        # tools come from the résumé, never assumed
        for tool in opp._tools(PROFILE):
            self.assertIn(tool.lower(), (PROFILE.get("resume_text", "") + PROFILE.get("cv_text", "")).lower())

    def test_their_own_words_win(self):
        p = opp.club_pitch(dict(PROFILE, pitch="Hi! I make {need} and would love to help."), ["posters"], TODAY)
        self.assertEqual(p, "Hi! I make posters and would love to help.")


class WordPressTests(unittest.TestCase):
    ENTRY = {"id": "board", "name": "Example board", "org": "Example School", "feed": "https://board.example/wp-json/wp/v2/posts"}

    def post(self, pid, days_ago, title, body=""):
        return {"id": pid, "date": (TODAY - dt.timedelta(days=days_ago)).isoformat() + "T10:00:00",
                "link": "https://board.example/%d" % pid,
                "title": {"rendered": title}, "content": {"rendered": "<p>%s</p>" % body}}

    def test_keeps_live_calls_and_drops_stale_past_and_graduate_ones(self):
        posts = [
            self.post(1, 3, "Call: Design Residency at Harbor Arts (through Dec 20)", "Open to students."),
            self.post(2, 90, "Call: Old poster competition", "Deadline: January 10, 2027."),
            self.post(3, 10, "Competition: Poster contest", "Deadline: November 20, 2026."),
            self.post(4, 5, "MFA thesis showcase call", "Deadline: January 10, 2027."),
            self.post(5, 30, "Opportunity: something vague", "No date here."),
        ]
        real = opp.fetch_json
        opp.fetch_json = lambda url: posts
        try:
            rows, failed = opp.from_wordpress(self.ENTRY, PROFILE, lambda t, b: [("design", 2)] if "Design" in t else [],
                                              TODAY, lambda *a: None)
        finally:
            opp.fetch_json = real
        self.assertEqual([r["id"] for r in rows], ["wp:board:1"])
        r = rows[0]
        self.assertEqual((r["kind"], r["deadline"], r["company"], r["fit"]),
                         ("mentorship", "2026-12-20", "Harbor Arts", 4))


class ScanTests(unittest.TestCase):
    PROGRAMS = [
        {"id": "open-one", "name": "Open One", "org": "Acme", "kind": "ambassador", "detect": "page",
         "url": "https://acme.example/ambassadors", "open_if": ["applications are now open"], "fit": 4,
         "group": "campus", "why": "Run events.", "eligibility": "Students.", "form": True},
        {"id": "shut", "name": "Shut", "org": "Beta", "kind": "mentorship", "detect": "page",
         "url": "https://beta.example/mentors", "form": True},
        {"id": "soon", "name": "Soon", "org": "Gamma", "kind": "competition", "detect": "page",
         "url": "https://gamma.example/challenge", "form": True},
        {"id": "by-eye", "name": "By Eye", "org": "Delta", "kind": "ambassador", "detect": "manual",
         "url": "https://delta.example/"},
        {"id": "gone", "name": "Gone", "org": "Epsilon", "kind": "competition", "detect": "page",
         "url": "https://epsilon.example/"},
    ]
    PAGES = {
        "https://acme.example/ambassadors": "Applications are now open. Apply by January 15, 2027.",
        "https://beta.example/mentors": "Applications are closed. Thank you to everyone who applied.",
        "https://gamma.example/challenge": "Submissions are open February 8 - 28, 2027.",
    }

    def fetch(self, url):
        if url not in self.PAGES:
            raise OSError("unreachable")
        return self.PAGES[url]

    def test_one_pass_sorts_every_entry_into_its_place(self):
        known = {"prog:shut:2026-27": "new", "prog:shut:2025-26": "skipped"}
        res = opp.scan(PROFILE, known, lambda *a: None, today=TODAY, programs=self.PROGRAMS, fetch_page=self.fetch)
        (p,) = res["postings"]
        self.assertEqual((p["id"], p["kind"], p["status"], p["deadline"]),
                         ("prog:open-one:2026-27", "ambassador", "new", "2027-01-15"))
        self.assertEqual(p["page_state"], "open")
        # the closed page is recorded on the open posting, never on a decided one
        self.assertEqual([x["id"] for x in res["patches"]], ["prog:shut:2026-27"])
        self.assertEqual(res["patches"][0]["page_state"], "closed")
        self.assertEqual([u["id"] for u in res["upcoming"]], ["soon"])
        self.assertEqual(res["upcoming"][0]["opens"], "2027-02-08")
        self.assertEqual([h["url"] for h in res["by_hand"]], ["https://delta.example/"])
        self.assertEqual(len(res["failed"]), 1)
        self.assertIn("Gone", res["failed"][0])


class ScoutIntegrationTests(unittest.TestCase):
    """The scout files the second pass the way it files board postings."""

    def setUp(self):
        import intern_scout
        self.scout = intern_scout
        self.real = opp.scan

    def tearDown(self):
        opp.scan = self.real

    def canned(self, *a, **k):
        return {"postings": [
                    {"id": "prog:acme:2026-27", "kind": "ambassador", "role": "Ambassadors", "company": "Acme",
                     "status": "new", "found_at": "2026-12-01T00:00:00+00:00", "fit": 4},
                    {"id": "engage:example:paper", "kind": "club", "role": "Graphic designer",
                     "company": "Paper", "status": "ready", "pitch": "Hi.", "fit": 5}],
                "patches": [{"id": "prog:beta:2026-27", "page_state": "closed", "evidence": "Closed."}],
                "failed": [], "by_hand": [{"company": "Delta By Eye", "url": "https://delta.example/", "note": ""}],
                "upcoming": [{"id": "soon", "name": "Soon", "org": "Gamma", "opens": "2027-02-08"}], "closed": []}

    def test_new_kinds_are_written_and_her_verdicts_survive(self):
        path = tmp_tracker([
            {"id": "engage:example:paper", "kind": "club", "status": "skipped", "found_at": "2026-11-01"},
            {"id": "prog:beta:2026-27", "kind": "mentorship", "status": "new"},
        ])
        opp.scan = self.canned
        self.scout.run(path=path, log=lambda *a: None)
        data = internships.load(path)
        by = {p["id"]: p for p in data["postings"]}
        self.assertEqual(by["prog:acme:2026-27"]["kind"], "ambassador")
        # passed on before: the rerun refreshes facts, not the verdict
        self.assertEqual(by["engage:example:paper"]["status"], "skipped")
        self.assertEqual(by["engage:example:paper"]["found_at"], "2026-11-01")
        self.assertEqual(by["prog:beta:2026-27"]["page_state"], "closed")
        run = data["runs"][0]
        self.assertEqual(run["upcoming"][0]["id"], "soon")
        self.assertIn("Delta By Eye", [h["company"] for h in run["check_by_hand"]])
        self.assertIn("1 club", run["summary"])

    def test_a_broken_second_pass_costs_only_itself(self):
        def boom(*a, **k):
            raise RuntimeError("bug in a new source")
        opp.scan = boom
        path = tmp_tracker()
        res = self.scout.run(path=path, log=lambda *a: None)
        self.assertIn("programs (RuntimeError)", res["failed"])
        self.assertEqual(len(internships.load(path)["runs"]), 1)

    def test_board_rows_keep_their_kind_only_when_it_is_not_internship(self):
        raw = {"src_id": "gh:1", "role": "Student Ambassador", "company": "Acme", "body": "Host events.",
               "location": "Remote", "url": "https://acme.example/1", "kind": "ambassador"}
        p = self.scout.to_posting(raw, {"design"}, set(), "2029")
        self.assertEqual(p["kind"], "ambassador")
        raw = dict(raw, src_id="gh:2", role="Product Design Intern", body="Design in Figma.", kind="internship")
        p = self.scout.to_posting(raw, {"design"}, set(), "2029")
        self.assertNotIn("kind", p)


class DownstreamTests(unittest.TestCase):
    def test_the_queue_leaves_out_clubs_and_closed_programs(self):
        import intern_agent
        data = {"postings": [
            {"id": "a", "status": "new", "kind": "ambassador", "fit": 4},
            {"id": "b", "status": "new", "kind": "club", "fit": 5},
            {"id": "c", "status": "new", "kind": "mentorship", "fit": 4, "page_state": "closed"},
            {"id": "d", "status": "new", "fit": 3},
        ], "asks": [], "notes": [], "runs": []}
        rows = intern_agent.cmd_queue(data)
        self.assertEqual([(r["id"], r["kind"]) for r in rows], [("a", "ambassador"), ("d", "internship")])

    def test_the_brief_asks_for_answers_not_a_resume_for_a_program(self):
        import intern_tailor
        path = tmp_tracker([{"id": "prog:acme:2026-27", "kind": "ambassador", "role": "Ambassadors",
                             "company": "Acme", "status": "new", "url": "https://acme.example/"},
                            {"id": "engage:x:y", "kind": "club", "role": "Member", "company": "Paper",
                             "status": "new"}])
        b = intern_tailor.brief("prog:acme:2026-27", path)
        self.assertIn("answers.md", b)
        self.assertNotIn("resume-notes.md", b)
        self.assertIn("Never", b)
        self.assertIn("Nothing to write", intern_tailor.brief("engage:x:y", path))

    def test_the_form_filler_turns_a_club_away_at_once(self):
        import intern_fill
        import intern_apply
        path = internships.PATH
        internships.apply({"postings": [{"id": "engage:x:fill", "kind": "club", "status": "ready",
                                         "pitch": "I'm Sam and I make posters."}]}, path)
        real = intern_apply.build_plan
        intern_apply.build_plan = lambda pid: self.fail("should not read a form for a club")
        try:
            res = intern_fill.run("engage:x:fill")
        finally:
            intern_apply.build_plan = real
        self.assertIn("I'm Sam and I make posters.", res["error"])
        p = [x for x in internships.load(path)["postings"] if x["id"] == "engage:x:fill"][0]
        self.assertEqual(p["fill"]["state"], "error")

    def test_the_report_has_a_section_for_the_other_kinds(self):
        import intern_report
        data = internships.empty()
        data["postings"] = [{"id": "prog:acme:2026-27", "kind": "ambassador", "role": "Ambassadors",
                             "company": "Acme", "status": "new", "deadline": "2027-01-15",
                             "fit_reasons": "Run events."}]
        data["runs"] = [{"id": "r1", "ran_at": "2026-12-01T12:00:00+00:00", "summary": "ok",
                         "upcoming": [{"name": "Mentorship", "org": "Studio", "opens": "2027-10-01", "usually": True}],
                         "check_by_hand": [{"company": "Delta", "url": "https://delta.example/"}]}]
        text = intern_report.build(data)
        self.assertIn("## Programs, clubs and competitions (1 open)", text)
        self.assertIn("Ambassadors — Acme", text)
        self.assertIn("usually opens in October", text)
        self.assertIn("[Delta](https://delta.example/)", text)


if __name__ == "__main__":
    unittest.main()
