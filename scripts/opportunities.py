#!/usr/bin/env python3
"""Opportunities that are not internships: programs, mentorships, clubs, competitions.

Why this is its own file
------------------------
The job boards answer one question - "what is open at this company" - in one
shape. Everything here answers it differently: an ambassador program is a
single web page that says "applications are now open" for six weeks a year; a
competition is a page with a deadline in a table of key dates; a club is an
entry in a school directory that never "opens" at all. Folding these into
intern_scout.py would have buried the board logic under four kinds of special
case, so the scout calls `scan()` here and gets back postings in its own shape.

Every posting carries `kind`:

    internship   the job boards (the default, so older records need nothing)
    program      ambassador / campus-leader programs
    mentorship   mentorships, fellowships, residencies
    club         a student club that wants designers
    competition  competitions, awards, grants, open calls

Where they come from
--------------------
`data/programs.json` in this repo is a curated list. A person opened every
page in it and checked it is the program's own; nothing goes in from memory,
because a guessed URL is a 404 every morning or, worse, a lookalike site. The
user can add entries, or switch one off, in programs.json in their agent
folder. Each entry is read one of four ways (`detect`):

    page       fetch the page, decide open / closed / opens-on-a-date / unknown
    manual     the page needs a browser (or blocks scripts): listed "check by hand"
    engage     a Campus Labs Engage directory (engage.<school>.edu), for clubs
    wordpress  a WordPress opportunities board's public posts API

Only something that looks open becomes a posting. A program that opens in
February is listed in the run as "opens soon", not filed as a posting the user
can do nothing about yet; one the page says is closed is left alone.

What it does not do
-------------------
It never logs in and never reads anything behind authentication - the Engage
and WordPress endpoints used here are the ones the public pages themselves
call. And it submits nothing: it finds, the agent drafts, the user sends.
"""

import datetime as dt
import html as htmllib
import http.client
import json
import os
import re
import ssl
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
from internships import KINDS, kind_of  # noqa: F401  (re-exported for callers)

KIND_WORDS = {"internship": "Internship", "job": "Student job", "ambassador": "Ambassador",
              "mentorship": "Mentorship",
              "club": "Club", "competition": "Competition"}

HERE = os.path.dirname(os.path.abspath(__file__))
BUNDLED = os.path.join(os.path.dirname(HERE), "data", "programs.json")
USER_PROGRAMS = config.PROGRAMS

TIMEOUT = 20
UA = "internship-agent/0.1 (+https://github.com/wl3512-lab/internship-agent)"
# A program page can be a megabyte of inlined site builder; the words that
# matter are in the first few hundred kilobytes of text either way.
MAX_BYTES = 3 * 1024 * 1024


# ── job-board titles that are not internships but are worth keeping ─────
# "Ambassador" alone is a retail sales job ("Brand Ambassador, SoHo store"),
# so a program title has to say who it is for: campus, student, university.
# Narrow on purpose. "Education Lead" and "University Partnerships Lead" are
# full-time jobs, so a bare "lead" or "partner" is not enough: "lead" only
# counts after "campus", and the program words have to follow a student word.
PROGRAM_TITLE_RE = re.compile(
    r"\b(?:campus|student|university|college)\s+(?:ambassador|leader|rep|representative|"
    r"expert|champion|creator)s?\b|\bcampus leads?\b|\b(?:ambassador|campus) program\b", re.I)
# A fellowship at a company is usually an early-career program; "Fellow" on
# its own is as often a title for someone very senior, so it needs the word
# program/fellowship, or a design field in front of it.
MENTOR_TITLE_RE = re.compile(
    r"\b(?:mentorship|mentee|fellowship|fellows program|residency program|creative residency)\b|"
    r"\b(?:design|creative|ux|art|game|product design)\s+(?:fellow|resident)s?\b", re.I)
SENIOR_RE = re.compile(r"\b(?:senior|staff|principal|director|manager|head of|distinguished|"
                       r"postdoc\w*|ph\.?d)\b", re.I)


def title_kind(role):
    """'ambassador' or 'mentorship' for a job-board title that is one, else None."""
    role = role or ""
    if PROGRAM_TITLE_RE.search(role) and not SENIOR_RE.search(role):
        return "ambassador"
    if MENTOR_TITLE_RE.search(role) and not SENIOR_RE.search(role):
        return "mentorship"
    return None


# ── fetching ─────────────────────────────────────────────────────────────
def _ssl_context():
    # same reasoning as the scout: python.org's build has no CA bundle, so
    # prefer certifi, then the system roots, and never turn verification off
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        pass
    if os.path.exists("/etc/ssl/cert.pem"):
        return ssl.create_default_context(cafile="/etc/ssl/cert.pem")
    return ssl.create_default_context()


SSL_CTX = _ssl_context()
FETCH_ERRORS = (OSError, http.client.HTTPException, ValueError)


def fetch_bytes(url, accept="text/html"):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=SSL_CTX) as resp:
        return resp.read(MAX_BYTES)


def fetch_json(url):
    return json.loads(fetch_bytes(url, "application/json").decode("utf-8", "replace"))


def visible_text(raw):
    """The words a person sees: scripts and styles out, tags out, entities in.

    Order matters. Tags come out before entities are unescaped, or an escaped
    "&lt;li&gt;" in a page's text turns back into a tag and vanishes.
    """
    s = raw if isinstance(raw, str) else raw.decode("utf-8", "replace")
    s = re.sub(r"(?is)<(script|style|noscript|svg|template)\b[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?s)<!--.*?-->", " ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = htmllib.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


# ── dates ────────────────────────────────────────────────────────────────
MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8,
          "sep": 9, "oct": 10, "nov": 11, "dec": 12}


def _mon(group):
    return (r"(?P<%s>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|"
            r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?" % group)


ORD = r"(?:st|nd|rd|th)?"
DASH = r"\s*(?:-|–|—|to|through|until|thru)\s*"
# "February 8–28, 2027", "October 1st - 31st", "Jan 4 – Feb 8, 2027"
WINDOW_RE = re.compile(
    _mon("m1") + r"\s+(?P<d1>\d{1,2})" + ORD + r"(?:,?\s+(?P<y1>20\d\d))?" + DASH +
    r"(?:" + _mon("m2") + r"\s+)?(?P<d2>\d{1,2})" + ORD + r"(?!\d)(?:,?\s+(?P<y2>20\d\d))?", re.I)
# the words that make a date range the application window rather than, say,
# the dates of the mentorship itself
WINDOW_CUE_RE = re.compile(r"(?:application|applications|apply|submission|submissions|entries|"
                           r"entry|registration|nominations?)\b[^.]{0,40}$|\b(?:open|period)\b\W*$", re.I)
DATE_MDY = _mon("m") + r"\s+(?P<d>\d{1,2})" + ORD + r"(?!\d)(?:,?\s+(?P<y>20\d\d))?"
DATE_DMY = r"(?P<d>\d{1,2})" + ORD + r"\s+(?:of\s+)?" + _mon("m") + r"(?:,?\s+(?P<y>20\d\d))?"
DATE_NUM = r"(?P<mo>\d{1,2})/(?P<d>\d{1,2})(?:/(?P<y>(?:20)?\d\d))?(?!\d)"
DATE_RES = [re.compile(p, re.I) for p in (DATE_MDY, DATE_DMY, DATE_NUM)]
DEADLINE_CUE_RE = re.compile(
    r"\b(?:deadline|due|closes?|closing|close on|apply by|submit by|apply before|no later than|"
    r"(?:applications?|submissions?|entries)\s+(?:close|are due|due))\b", re.I)
LOOSE_CUE_RE = re.compile(r"\b(?:through|thru|until|by|before)\b", re.I)


def _make(y, m, d):
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


def _year_for(m, d, ref):
    """A year for a date written without one: the first on or after a week before ref.

    "Apply by 11/10" in a post from November 6 means this November, not next.
    """
    for y in (ref.year, ref.year + 1):
        day = _make(y, m, d)
        if day and day >= ref - dt.timedelta(days=7):
            return day
    return None


def _date_from(match, ref):
    g = match.groupdict()
    if g.get("mo"):
        m = int(g["mo"])
    else:
        m = MONTHS.get((g.get("m") or "")[:3].lower())
    try:
        d = int(g["d"])
    except (TypeError, ValueError):
        return None
    if not m or not 1 <= m <= 12:
        return None
    y = g.get("y")
    if y:
        y = int(y)
        y = y + 2000 if y < 100 else y
        return _make(y, m, d)
    return _year_for(m, d, ref)


def deadline_in(text, ref, with_cue=False, loose=False):
    """The first date that follows a deadline word, or None.

    with_cue=True returns (date, the cue's match) so the caller can quote the
    sentence the date came from.
    """
    cues = LOOSE_CUE_RE if loose else DEADLINE_CUE_RE
    for cue in cues.finditer(text or ""):
        tail = text[cue.end():cue.end() + (14 if loose else 70)]
        best = None
        for rx in DATE_RES:
            m = rx.search(tail)
            if m and (best is None or m.start() < best[0]):
                day = _date_from(m, ref)
                if day:
                    best = (m.start(), day)
        if best:
            return (best[1], cue) if with_cue else best[1]
    return (None, None) if with_cue else None


def window_in(text, today):
    """(start, end, yearless, match) for an application window, or None.

    A window with no year ("APPLICATION PERIOD October 1st - 31st") is a
    window that repeats every year; it is read against this year, and the
    caller says "usually" when it talks about the next one.
    """
    for m in WINDOW_RE.finditer(text or ""):
        before = text[max(0, m.start() - 60):m.start()]
        if not WINDOW_CUE_RE.search(before):
            continue
        g = m.groupdict()
        m1 = MONTHS[g["m1"][:3].lower()]
        m2 = MONTHS[g["m2"][:3].lower()] if g.get("m2") else m1
        d1, d2 = int(g["d1"]), int(g["d2"])
        y2 = int(g["y2"]) if g.get("y2") else (int(g["y1"]) if g.get("y1") else None)
        yearless = y2 is None
        if yearless:
            y2 = today.year
        y1 = int(g["y1"]) if g.get("y1") else (y2 - 1 if m1 > m2 else y2)
        start, end = _make(y1, m1, d1), _make(y2, m2, d2)
        if start and end and start <= end:
            return start, end, yearless, m
    return None


# ── is it open? ──────────────────────────────────────────────────────────
OPEN_RE = re.compile(r"\b(?:applications?|submissions?|entries|nominations)\s+(?:are|is)\s+(?:now\s+)?open\b"
                     r"|\bnow accepting (?:applications|submissions|entries)\b", re.I)
CLOSED_RE = re.compile(
    r"\b(?:applications?|submissions?|entries|registration)\s+(?:are|is|have)?\s*(?:now\s+|currently\s+)?closed\b"
    r"|\bnot\s+(?:currently\s+)?accepting\s+(?:new\s+)?(?:applications|submissions|entries)\b"
    r"|\bapplications?\s+(?:have\s+)?closed\b", re.I)


def _sentence(text, m):
    """The sentence a match sits in, for 'From the page: ...'."""
    a = max(text.rfind(". ", 0, m.start()), text.rfind("! ", 0, m.start()), 0)
    b = text.find(". ", m.end())
    b = len(text) if b < 0 else b + 1
    s = text[a:b].lstrip(". !").strip()
    return s if len(s) <= 200 else text[max(0, m.start() - 60):m.end() + 100].strip() + "…"


def _phrases(entry, key):
    out = []
    for p in entry.get(key) or []:
        try:
            out.append(re.compile(p, re.I))
        except re.error:
            continue
    return out


def page_state(text, entry=None, today=None):
    """Decide from a page's words whether a program is open.

    Returns {"state": open|closed|upcoming|unknown, "deadline", "opens",
    "usually", "evidence"}. The order is the order of trust:

      1. the entry's own phrases (a person wrote them for this page)
      2. a generic "applications are closed"
      3. an application window with dates - "Submissions are open February
         8-28" is a sentence that contains "are open" and means "not yet",
         which is why dates outrank the generic open phrase
      4. a generic "applications are now open"
      5. a deadline still ahead; a deadline behind with nothing else
      6. a rolling program is open
    """
    entry = entry or {}
    today = today or dt.date.today()
    text = text or ""
    out = {"state": "unknown", "deadline": None, "opens": None, "usually": False, "evidence": ""}
    due, due_cue = deadline_in(text, today, with_cue=True)
    win = window_in(text, today)

    def opened(m, deadline=None):
        out.update(state="open", evidence=_sentence(text, m) if m else "")
        if deadline and deadline >= today:
            out["deadline"] = deadline
        return out

    def closed(m):
        out.update(state="closed", evidence=_sentence(text, m) if m else "")
        return out

    mine_open = [m for m in (rx.search(text) for rx in _phrases(entry, "open_if")) if m]
    mine_closed = [m for m in (rx.search(text) for rx in _phrases(entry, "closed_if")) if m]
    if mine_open:
        return opened(mine_open[0], due)
    if mine_closed:
        return closed(mine_closed[0])
    m = CLOSED_RE.search(text)
    if m and not entry.get("rolling"):
        return closed(m)
    if win:
        start, end, yearless, wm = win
        ev = _sentence(text, wm)
        if today < start:
            out.update(state="upcoming", opens=start, deadline=end, evidence=ev)
        elif today <= end:
            out.update(state="open", deadline=end, evidence=ev)
        else:
            out.update(state="closed", evidence=ev)
            if yearless:
                # the same window next year; said as "usually", because a
                # page with no year on it is a guess about next year
                out.update(opens=_make(start.year + 1, start.month, start.day), usually=True)
        return out
    m = OPEN_RE.search(text)
    if m:
        return opened(m, due)
    if due:
        if due >= today:
            return opened(due_cue, due)
        return closed(due_cue)
    if entry.get("rolling"):
        out["state"] = "open"
        return out
    return out


# ── the curated list ─────────────────────────────────────────────────────
def _read_list(path):
    try:
        with open(path) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    rows = data.get("programs") if isinstance(data, dict) else data
    return [r for r in (rows or []) if isinstance(r, dict) and r.get("id")]


def load_programs(profile=None, bundled=BUNDLED, user=USER_PROGRAMS):
    """The bundled list, with the user's additions and switch-offs, for their school.

    An entry with "school" only applies when the user's school_aliases name
    it: an NYU club directory means nothing to someone at another school.
    """
    profile = profile if profile is not None else config.load_profile()
    merged = {}
    order = []
    for row in _read_list(bundled) + _read_list(user):
        if row["id"] not in merged:
            order.append(row["id"])
            merged[row["id"]] = {}
        merged[row["id"]].update(row)
    schools = set(a.strip().lower() for a in (profile.get("school_aliases") or []) if isinstance(a, str))
    out = []
    for rid in order:
        row = merged[rid]
        if row.get("off"):
            continue
        if row.get("school") and str(row["school"]).lower() not in schools:
            continue
        out.append(row)
    return out


def academic_year(day):
    """'2026-27' for any date from August 2026 to July 2027."""
    y = day.year if day.month >= 8 else day.year - 1
    return "%d-%02d" % (y, (y + 1) % 100)


def _iso(day):
    return day.isoformat() if day else ""


def now_iso():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def program_posting(entry, st, today):
    """A program that looks open, as a tracker posting.

    The id carries the cycle, so next year's call is a fresh posting rather
    than last year's skipped one coming back to life.
    """
    cycle = "rolling" if entry.get("rolling") else academic_year(st.get("deadline") or today)
    url = entry.get("url") or ""
    apply_url = entry.get("apply_url") or url
    form = bool(entry.get("form"))
    return {
        "id": "prog:%s:%s" % (entry["id"], cycle),
        "kind": entry.get("kind") if entry.get("kind") in KINDS else "ambassador",
        "role": entry.get("name") or entry["id"],
        "company": entry.get("org") or "",
        "url": url if url.startswith("https://") else "",
        "apply_url": apply_url if apply_url.startswith("https://") else "",
        "location": entry.get("where") or "",
        "location_group": entry.get("group") or "remote_global",
        "fit": int(entry.get("fit") or 3),
        "fit_reasons": entry.get("why") or "",
        "eligibility_note": entry.get("eligibility") or "",
        "deadline": _iso(st.get("deadline")),
        "form": form,
        "how_to_apply": ("Apply on the program's own page. The agent drafts answers to its form; "
                         "you read them and send it." if form else "Details on the program's page."),
        "evidence": st.get("evidence") or "",
        "page_state": st.get("state"),
        "checked_at": now_iso(),
        "from": "programs list",
        "found_at": now_iso(),
        "status": "new",
    }


# ── a WordPress opportunities board ──────────────────────────────────────
GRAD_SCHOOL_RE = re.compile(r"\b(?:ph\.?d|m\.?f\.?a|master'?s|\bma\b|mba|doctoral|tenure|professor|"
                            r"faculty|lecturer|postdoc\w*)\b", re.I)
WP_PREFIX_RE = re.compile(r"^\s*(?:call|job|intern|grant|competition|fellowship|residency|opportunity)\s*:\s*", re.I)
WP_MENTOR_RE = re.compile(r"\b(?:fellow|fellowship|residency|resident|mentor\w*|cohort|incubator|accelerator)\b", re.I)
WP_ONLY_GRAD_RE = re.compile(r"\b(?:ITP (?:students?|alum\w*|community)|graduate students? only|"
                             r"current graduate students?)\b", re.I)
WP_MAX_AGE = 60      # days; a call without a deadline older than this is stale
WP_NO_DUE_AGE = 21


def from_wordpress(entry, profile, matcher, today, log):
    """Calls, competitions and fellowships off a WordPress board's posts API."""
    feed = entry.get("feed")
    if not feed:
        return [], ["%s (no feed)" % entry.get("name")]
    q = {"per_page": 50, "_fields": "id,date,link,title,content,categories"}
    if entry.get("categories"):
        q["categories"] = ",".join(str(c) for c in entry["categories"])
    posts = fetch_json(feed + ("&" if "?" in feed else "?") + urllib.parse.urlencode(q))
    out = []
    kept = 0
    for post in posts if isinstance(posts, list) else []:
        try:
            posted = dt.date.fromisoformat(str(post.get("date"))[:10])
        except ValueError:
            continue
        if (today - posted).days > WP_MAX_AGE:
            continue
        title = visible_text((post.get("title") or {}).get("rendered") or "")
        body = visible_text((post.get("content") or {}).get("rendered") or "")[:5000]
        if GRAD_SCHOOL_RE.search(title):
            continue
        # "(through Nov 30)" in a title is a deadline; in a body "through May"
        # is as often the length of a residency, so the loose reading is
        # for titles only
        due = deadline_in(title, posted, loose=True) or deadline_in(title + ". " + body, posted)
        if due and due < today:
            continue
        if not due and (today - posted).days > WP_NO_DUE_AGE:
            continue
        hits = matcher(title, body) if matcher else []
        # The board is already a creative-tech board, so the interest words
        # are a bonus rather than a gate - but a call with neither a field
        # match nor a deadline ahead is too vague to put in front of anyone.
        if not hits and not due:
            continue
        role = WP_PREFIX_RE.sub("", title).strip()
        company = ""
        # "... at Harbor Arts (through Dec 20)": the date in brackets is not
        # part of the name
        m = re.search(r"\s+at\s+(?:the\s+)?([A-Z][^,()]{2,60})$", re.sub(r"\s*\([^()]*\)\s*$", "", role))
        if m:
            company = m.group(1).strip()
        kind = "mentorship" if WP_MENTOR_RE.search(title) else "competition"
        link = post.get("link") or ""
        strong = any(w == 2 for _, w in hits)
        note = ""
        if WP_ONLY_GRAD_RE.search(body) and not re.search(r"\bIMA\b|undergrad", body):
            note = "Posted for ITP graduate students or alumni. Check that undergraduates can apply."
        out.append({
            "id": "wp:%s:%s" % (entry["id"], post.get("id")),
            "kind": kind,
            "role": role[:140],
            "company": company or entry.get("org") or "",
            "url": link if link.startswith("https://") else "",
            "apply_url": link if link.startswith("https://") else "",
            "location": "",
            "location_group": "unknown",
            "fit": 4 if strong else 3 if hits else 2,
            "fit_reasons": "%s on the %s, posted %s." % (
                "A fellowship or residency" if kind == "mentorship" else "A call",
                entry.get("name") or "board", posted.strftime("%b %-d")),
            "eligibility_note": note,
            "deadline": _iso(due),
            "form": True,
            "how_to_apply": "The post says how to apply. The agent drafts what it asks for; you send it.",
            "fields": [f for f, _ in hits],
            "from": entry.get("name") or "board",
            "found_at": now_iso(),
            "status": "new",
        })
        kept += 1
    log("  %-22s %3d recent calls, %2d fit" % ((entry.get("name") or "board")[:22],
                                                len(posts) if isinstance(posts, list) else 0, kept))
    return out, []


# ── clubs, from a Campus Labs Engage directory ──────────────────────────
# What a club's own page says it needs. The label is what the row says the
# seat is; the phrase is how the reason sentence says it; the need is how the
# pitch offers it. Strong seats are design roles; soft ones are design-adjacent
# work a designer is often roped into.
SEATS = [
    ("Graphic designer", "graphic designers", "graphics", True,
     r"\bgraphic design(?:er|ers)?\b|\bgraphic artists?\b"),
    ("Designer", "a design team", "design work", True,
     r"\bdesign (?:team|committee|chair|director|lead|department)s?\b"),
    # Bare "designers" is in every theatre club ("artists, educators,
    # designers") and means set and costume. It counts only next to a
    # sentence that is actually asking - see WANT_RE.
    ("Designer", "designers", "design work", False, r"(?<!graphic )\bdesigners\b"),
    ("Creative team", "a creative team", "creative work", True,
     r"\bcreative (?:team|director|directors|committee|lead|department)s?\b"),
    ("Art director", "an art director", "art direction", True, r"\bart director\b"),
    # people, not content: a literary magazine that publishes "illustrations"
    # is asking for submissions, not for an illustrator on staff
    ("Illustrator", "illustrators", "illustrations", True, r"\billustrators?\b"),
    ("Layout designer", "layout design", "layouts", True, r"\blayouts?\b|\btypesetting\b|\bindesign\b"),
    ("Brand designer", "branding", "branding", True,
     r"\bbranding\b|\bbrand identity\b|\blogo design\b|\bmerch(?:andise)? design\b"),
    ("Social media designer", "a social media team", "social posts", False,
     r"\bsocial media (?:team|committee|chair|manager|coordinator|director|lead)s?\b"
     r"|\bcontent creat(?:or|ors|ion)\b"),
    ("Motion / 3D designer", "motion or 3D work", "motion and 3D pieces", False,
     r"\bmotion graphics\b|\banimat(?:or|ors)\b|\b3d (?:model\w*|design|art)\b|\baugmented reality\b"),
]
SEATS = [(a, b, c, d, re.compile(e, re.I)) for a, b, c, d, e in SEATS]
WANT_RE = re.compile(
    r"\b(?:looking for|seeking|we(?:'re| are) recruiting|recruit(?:ing|s)\b|we need|hiring|"
    r"open (?:positions?|roles?)|positions? (?:available|open)|now accepting|apply (?:to|for|now|here)|"
    r"applications? (?:are |is )?open|join (?:our|the) (?:design|creative|media|art|social|graphics|"
    r"marketing|publicity|e-?board|team|staff)|interested in joining|get involved|"
    r"all (?:you have to do|are welcome)|anyone (?:is welcome|can join))", re.I)
# A club that exists for designers - not a call for one, but a place a
# designer finds the people who are. Said as exactly that on the row.
COMMUNITY_RE = re.compile(r"\b(?:design community|community of (?:\w+ )?designers|aspiring designers|"
                          r"students interested in design|human-centered design)\b", re.I)
POSTER_RE = re.compile(r"\b(?:posters?|flyers?|event graphics)\b", re.I)
DESIGN_CLUB_RE = re.compile(r"\b(?:design|designers?|ux|ui|creative|art|arts|animation|games?|magazine|zine|"
                            r"illustrat\w*|fashion|visual)\b", re.I)
GRAD_CLUB_RE = re.compile(r"\b(?:graduate|grad student|master'?s|mba|ph\.?d|doctoral|postdoc\w*|law|medical|"
                          r"dental|grossman|nursing)\b", re.I)
CLUB_LIMIT = 12


def class_year(profile, today=None):
    """'second-year' for a student graduating in May 2029, in December 2026."""
    today = today or dt.date.today()
    try:
        grad = int(str(profile.get("grad_year") or "")[:4])
    except ValueError:
        return ""
    spring = today.year + (1 if today.month >= 8 else 0)
    year = 4 - (grad - spring)
    return {1: "first-year", 2: "second-year", 3: "third-year", 4: "fourth-year"}.get(year, "")


# Tools a club would recognise, looked for in the user's own résumé and CV -
# so the pitch never claims a tool they have not written down themselves.
DESIGN_TOOLS = ["Figma", "Adobe Creative Suite", "Photoshop", "Illustrator", "InDesign", "After Effects",
                "Premiere Pro", "Lightroom", "Procreate", "Blender", "Cinema 4D", "Spline", "TouchDesigner",
                "Unity", "Unreal", "Canva", "Lens Studio", "Effect House"]


def _tools(profile):
    blob = " ".join(str(profile.get(k) or "") for k in ("resume_text", "cv_text"))
    found = []
    for t in DESIGN_TOOLS:
        m = re.search(r"(?<!\w)%s(?!\w)" % re.escape(t), blob)
        if m:
            found.append((m.start(), t))
    return [t for _, t in sorted(found)][:3]


def _joined(xs):
    xs = [x for x in xs if x]
    if not xs:
        return ""
    if len(xs) == 1:
        return xs[0]
    return ", ".join(xs[:-1]) + " and " + xs[-1]


def club_pitch(profile, needs=None, today=None, join=False):
    """One short message a student could send a club, built only from their own profile.

    profile["pitch"] overrides it: their own words beat a template, and
    "{need}" in it is replaced with what this club asks for.
    """
    needs = [n for n in (needs or []) if n][:2] or ["design work"]
    own = profile.get("pitch")
    if isinstance(own, str) and own.strip():
        return own.strip().replace("{need}", _joined(needs))
    first = profile.get("preferred_first_name") or (profile.get("name") or "").split(" ")[0]
    degree = str(profile.get("degree") or "")
    program = degree.split(",", 1)[1].strip() if "," in degree else degree.strip()
    aliases = [a for a in (profile.get("school_aliases") or []) if isinstance(a, str) and a.strip()]
    school = aliases[0].upper() if aliases and len(aliases[0]) <= 5 else (profile.get("school") or "")
    year = class_year(profile, today)
    who = " ".join(x for x in (year, program, "student") if x)
    me = "I'm %s, a %s%s." % (first, who, " at %s" % school if school else "") if first else ""
    tools = _tools(profile)
    want = "I'd like to join" if join else "I'd like to help with your %s" % _joined(needs)
    can = ("I design in %s, and %s." % (_joined(tools), want) if tools else "%s." % want)
    link = (profile.get("links") or {}).get("portfolio") or ""
    return " ".join(x for x in (me, can, ("Portfolio: %s" % link) if link else "") if x)


def _engage_orgs(host, log):
    """Every public organisation in the directory, 100 at a time."""
    out, skip, total = [], 0, None
    while total is None or skip < min(total, 3000):
        q = urllib.parse.urlencode({"top": 100, "skip": skip, "query": "", "orderBy[0]": "UpperName asc"})
        page = fetch_json("https://%s/api/discovery/search/organizations?%s" % (host, q))
        rows = page.get("value") or []
        total = page.get("@odata.count") or 0
        if not rows:
            break
        out.extend(rows)
        skip += len(rows)
    return out


def club_from_org(org, entry, profile, today):
    """A club posting from one directory entry, or None if it has no seat for a designer."""
    name = org.get("Name") or ""
    if (org.get("Status") or "Active") != "Active" or (org.get("Visibility") or "Public") != "Public":
        return None
    if GRAD_CLUB_RE.search(name):
        return None
    desc = visible_text((org.get("Description") or "") + " " + (org.get("Summary") or ""))
    want = WANT_RE.search(desc)
    seats = [x for x in SEATS if x[4].search(desc) and (x[3] or want)]
    strong = [x for x in seats if x[3]]
    community = bool(COMMUNITY_RE.search(desc))
    designy = bool(DESIGN_CLUB_RE.search(name)) or any(
        c in (org.get("CategoryNames") or []) for c in ("Media & Publication", "Performance & Arts"))
    if not seats and not community:
        return None
    asks = bool(want and seats)
    fit = min(5, 2 + (1 if strong else 0) + (1 if asks else 0) + (1 if designy or community else 0))
    needs = []
    for x in seats:
        if x[2] not in needs:
            needs.append(x[2])
    if seats and POSTER_RE.search(desc):
        needs.insert(0, "event posters")
    phrases = []
    for x in seats:
        if x[1] not in phrases:
            phrases.append(x[1])
    # a design community that lists the kinds of design it covers is still
    # a community, not a club with a seat to fill
    join = community and not asks
    if asks:
        why = "Their page asks for %s." % _joined(phrases[:3])
    elif join:
        why = "A club for people into design. Not a call for designers, but a place to meet them."
    else:
        why = "Their page mentions %s." % _joined(phrases[:3])
    note = ""
    prefixes = entry.get("sub_schools") or []
    mine = str(profile.get("school") or "").lower()
    for pre in prefixes:
        if re.match(r"%s\b" % re.escape(pre), name) and pre.lower() not in mine:
            note = "Looks like it's for %s students. Check that students from other schools can join." % pre
            break
    # "Plague - All-University" is the directory's way of saying open to every
    # school; the row only needs the club's name
    shown = name
    for suffix in entry.get("name_suffixes") or []:
        if shown.endswith(suffix):
            shown = shown[:-len(suffix)].strip()
    key = org.get("WebsiteKey") or str(org.get("Id") or "")
    url = "https://%s/organization/%s" % (entry["host"], key)
    pitch = club_pitch(profile, needs, today, join=join)
    return {
        "id": "engage:%s:%s" % (entry["host"].split(".")[1] if entry["host"].count(".") >= 2 else entry["host"], key),
        "kind": "club",
        "role": "Member" if join else (strong or seats)[0][0],
        "company": shown,
        "url": url,
        "apply_url": url,
        "location": "On campus",
        "location_group": "campus",
        "fit": fit,
        "fit_reasons": why,
        "eligibility_note": note,
        "pitch": pitch,
        "summary": (visible_text(org.get("Summary") or "") or desc)[:240],
        # The pitch is also spelled out here, because how_to_apply is the line
        # every version of the planner page already shows; `pitch` on its own
        # is for a page that offers a Copy button.
        "how_to_apply": "Press Join on their page, or write to the officers. A first line you could send: "
                        "\u201c%s\u201d" % pitch,
        "form": False,
        "from": entry.get("name") or "club directory",
        "found_at": now_iso(),
        # A club needs nothing written beyond the pitch, so one whose page
        # actually asks is ready the day it is found. One that only mentions
        # design waits in Every posting for the user to look at.
        "status": "ready" if asks else "new",
    }


def from_engage(entry, profile, known, today, log):
    """Clubs that want designers, best first, at most CLUB_LIMIT of them.

    The ones the user already passed on do not use up the limit, so passing
    on a club lets the next one through instead of starving the list.
    """
    host = entry.get("host")
    if not host:
        return [], ["%s (no host)" % entry.get("name")]
    orgs = _engage_orgs(host, log)
    clubs = [c for c in (club_from_org(o, entry, profile, today) for o in orgs) if c]
    clubs.sort(key=lambda c: (c["status"] != "ready", -c["fit"], c["company"].lower()))
    decided = {"skipped", "closed", "rejected", "submitted", "interview", "offer"}
    keep, room = [], CLUB_LIMIT
    for c in clubs:
        if known.get(c["id"]) in decided:
            continue
        if room <= 0:
            break
        keep.append(c)
        room -= 1
    log("  %-22s %3d clubs, %2d want a designer" % ((entry.get("name") or host)[:22], len(orgs), len(clubs)))
    return keep, []


# ── the whole pass ───────────────────────────────────────────────────────
def scan(profile, known=None, log=print, matcher=None, today=None, programs=None, fetch_page=None):
    """Read every source on the list.

    known: {posting id: status} for what the tracker already has.
    matcher(title, body) -> [(field, weight)], the scout's interest matcher.

    Returns {"postings": [...], "patches": [...], "failed": [...],
             "by_hand": [...], "upcoming": [...], "closed": [...]}.
    patches are partial rows for postings already in the tracker whose page
    now says closed - recorded on them rather than deleting anything.
    """
    today = today or dt.date.today()
    known = known or {}
    programs = programs if programs is not None else load_programs(profile)
    fetch_page = fetch_page or (lambda u: visible_text(fetch_bytes(u)))
    res = {"postings": [], "patches": [], "failed": [], "by_hand": [], "upcoming": [], "closed": []}
    pages = {}
    for entry in programs:
        how = (entry.get("detect") or "page").lower()
        label = "%s %s" % (entry.get("org") or "", entry.get("name") or entry["id"])
        label = label.strip()
        try:
            if how == "manual":
                res["by_hand"].append({"company": label, "url": entry.get("url") or "",
                                       "note": entry.get("eligibility") or "", "kind": entry.get("kind")})
                log("  %-22s check by hand: %s" % (label[:22], entry.get("url") or ""))
                continue
            if how == "engage":
                rows, bad = from_engage(entry, profile, known, today, log)
                res["postings"].extend(rows)
                res["failed"].extend(bad)
                continue
            if how == "wordpress":
                rows, bad = from_wordpress(entry, profile, matcher, today, log)
                res["postings"].extend(rows)
                res["failed"].extend(bad)
                continue
            url = entry.get("url") or ""
            if url not in pages:
                pages[url] = fetch_page(url)
            st = page_state(pages[url], entry, today)
        except FETCH_ERRORS as exc:
            # one dead page must never sink the run, and must say which one
            res["failed"].append("%s (%s)" % (label, getattr(exc, "code", None) or type(exc).__name__))
            log("  %-22s unreachable: %s" % (label[:22], exc))
            continue

        state = st["state"]
        prefix = "prog:%s:" % entry["id"]
        if state == "open":
            res["postings"].append(program_posting(entry, st, today))
            log("  %-22s open%s" % (label[:22], ", due %s" % st["deadline"] if st.get("deadline") else ""))
            continue
        # not open: anything of ours from this program that is still in play
        # gets the page's word recorded on it, so the planner can fold it away
        for pid, status in known.items():
            if pid.startswith(prefix) and status in ("new", "needs_info", "ready"):
                res["patches"].append({"id": pid, "page_state": state, "checked_at": now_iso(),
                                       "evidence": st.get("evidence") or ""})
        if state == "upcoming" or (state == "closed" and st.get("opens")):
            res["upcoming"].append({"id": entry.get("id"), "name": entry.get("name"), "org": entry.get("org"),
                                    "kind": entry.get("kind"), "url": entry.get("url"),
                                    "opens": _iso(st.get("opens")), "deadline": _iso(st.get("deadline")),
                                    "usually": bool(st.get("usually"))})
            log("  %-22s %s, opens %s%s" % (label[:22], state, ("usually " if st.get("usually") else ""),
                                             _iso(st.get("opens"))))
        elif state == "closed":
            res["closed"].append({"name": entry.get("name"), "org": entry.get("org"), "url": entry.get("url")})
            log("  %-22s closed" % label[:22])
        else:
            res["by_hand"].append({"company": label, "url": entry.get("url") or "",
                                   "note": "Couldn't tell from the page whether it's open.",
                                   "kind": entry.get("kind")})
            log("  %-22s can't tell - check by hand" % label[:22])
    return res
