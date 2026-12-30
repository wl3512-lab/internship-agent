#!/usr/bin/env python3
"""The user's ATS résumé: a plain one-column Word file, read as structure.

When the profile names one ("resume_ats": /path/to/resume.docx), applications
are tailored from it and printed in the same plain layout, instead of the
designed layout in "resume_design". The Word file stays the only source: an
edit made there is in the next application.

The file's own shape is what makes it safe to read: section headings, a tab
between a title and its dates, one line under it for the organisation, and real
list bullets. Anything that doesn't fit that shape is an error, never dropped.
"""
import html
import os
import re
import zipfile
from xml.etree import ElementTree

import config

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SECTIONS = {"education": "education", "experience": "experience", "projects": "projects",
            "selected projects": "projects", "skills": "skills", "skills & tools": "skills"}

CSS = """
@page { size: letter; margin: 0.6in; }
* { box-sizing: border-box; }
body { font: 10.5pt/1.18 Arial, Helvetica, sans-serif; color: #000; margin: 0; }
p, h1, h2, h3, ul { margin: 0; padding: 0; }
h1 { font-size: 20pt; margin-bottom: 2pt; }
.role { font-weight: 700; }
h2 { font-size: 12.5pt; border-bottom: 0.75pt solid #444; padding-bottom: 1.5pt; margin: 10pt 0 4pt; }
.entry { margin-bottom: 6pt; page-break-inside: avoid; }
.row { display: flex; justify-content: space-between; gap: 10pt; }
h3 { font-size: 10.5pt; }
.org { font-style: italic; }
ul { list-style: disc; padding-left: 15pt; }
"""


def path(profile=None):
    """The profile's ATS file, or None when it names none. Naming one that is gone is an
    error: falling back would send the layout the user asked not to send."""
    profile = profile if profile is not None else config.load_profile()
    p = profile.get("resume_ats")
    if p and not os.path.isfile(os.path.expanduser(p)):
        raise ValueError("the ATS résumé isn't at %s any more" % p)
    return os.path.expanduser(p) if p else None


def _paragraphs(docx):
    """[(text, is_bullet)]; tabs inside a line are kept, they separate the dates."""
    with zipfile.ZipFile(docx) as z:
        root = ElementTree.fromstring(z.read("word/document.xml"))
    for p in root.iter(W + "p"):
        text = "".join("\t" if n.tag == W + "tab" else (n.text or "")
                       for r in p.iter(W + "r") for n in r if n.tag in (W + "t", W + "tab"))
        if text.strip():
            yield text.strip(), p.find("%spPr/%snumPr" % (W, W)) is not None


def parse(docx):
    out = {"name": "", "tagline": "", "contact": "", "contact_lines": [], "summary": "", "education": [],
           "experience": [], "projects": [], "skills": {}}
    section, header = None, []
    for text, bullet in _paragraphs(docx):
        name = SECTIONS.get(text.lower())
        if name:
            section = name
        elif section is None:
            header.append(text)
        elif section == "education":
            out["education"].append(re.sub(r"\t+", "\t", text))
        elif section == "skills":
            group, sep, items = text.partition(":")
            if not sep:
                raise ValueError("a skills line with no group: %r" % text)
            out["skills"][group.strip()] = [i.strip() for i in re.split(r",(?![^()]*\))", items) if i.strip()]
        elif "\t" in text and not bullet:
            title, dates = re.split(r"\t+", text, maxsplit=1)
            out[section].append({"title": title.strip(), "dates": dates.strip(), "org": "", "body": [], "tools": ""})
        elif not out[section]:
            raise ValueError("a line under %s before any dated heading: %r" % (section, text))
        elif bullet:
            out[section][-1]["body"].append(text)
        elif not out[section][-1]["org"] and not out[section][-1]["body"]:
            out[section][-1]["org"] = text
        else:
            raise ValueError("can't place this line: %r" % text)
    for need in ("education", "experience", "projects", "skills"):
        if not out[need]:
            raise ValueError("no %s section in %s" % (need, docx))
    out["name"], out["contact_lines"] = header[0], header[2:]
    out["tagline"] = " \u00b7 ".join(f.strip() for f in header[1].split("|"))
    out["contact"] = " \u00b7 ".join(x.strip() for line in header[2:] for x in line.split("|"))
    return out


def _row(title, dates):
    return '<div class="row"><h3>%s</h3><span>%s</span></div>' % (html.escape(title), html.escape(dates))


def render(plan):
    r, esc = plan["resume"], html.escape
    role = " | ".join(f.strip() for f in plan["tagline"]["text"].split("\u00b7"))
    L = ['<!doctype html><html lang="en"><head><meta charset="utf-8"><title>%s, Resume</title><style>%s</style></head><body>'
         % (esc(r["name"]), CSS), "<h1>%s</h1>" % esc(r["name"]), '<p class="role">%s</p>' % esc(role)]
    L += ["<p>%s</p>" % esc(c) for c in r["contact_lines"]]
    L.append("<h2>Education</h2>")
    for line in r["education"]:
        L.append(_row(*line.split("\t", 1)) if "\t" in line else "<p>%s</p>" % esc(line))
    for label, rows in (("Experience", plan["experience"]), ("Projects", plan["projects"])):
        L.append("<h2>%s</h2>" % label)
        for row in rows:
            e = row["entry"]
            L.append('<div class="entry">' + _row(e["title"], e["dates"]))
            if e["org"]:
                L.append('<p class="org">%s</p>' % esc(e["org"]))
            L.append("<ul>%s</ul></div>" % "".join("<li>%s</li>" % esc(b) for b in e["body"]))
    L.append("<h2>Skills</h2>")
    L += ["<p><b>%s:</b> %s</p>" % (esc(g), esc(", ".join(d["items"]))) for g, d in plan["skills"].items()]
    return "\n".join(L + ["</body></html>"])
