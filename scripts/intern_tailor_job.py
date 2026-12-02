#!/usr/bin/env python3
"""The "Tailor résumé + cover letter" button, run in the background.

She fills the forms herself (2026-12-01); what she wants from a button is the
two documents for one posting:

  - the résumé, reordered for this role (resume_tailor.run - select and
    reorder only, never rewritten), and
  - the cover letter (intern_cover.write, which resume_tailor.run calls): a
    research pass on the company, its CEO and LinkedIn first, then a letter
    whose why-join paragraph ties where the company is going to one of her
    projects, preferably one that is not on the résumé.

POST /internships/tailor {id} queues it and returns at once. Progress lands on
the posting as `tailor: {state, step, message, at}` so the page can show it;
when it is done the two PDFs are added to the posting's materials. Nothing is
sent anywhere.

    python3 intern_tailor_job.py run <posting_id>
"""
import json
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import internships  # noqa: E402

ENV = dict(os.environ, PATH=os.environ.get("PATH", "") + ":/opt/homebrew/bin:/usr/local/bin:"
           + os.path.expanduser("~/.local/bin"))
TIMEOUT = 20 * 60          # research with web search can take ten minutes on its own

_queue = []
_qlock = threading.Lock()
_worker = None


def report(pid, **tailor):
    tailor["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    internships.apply({"postings": [{"id": pid, "tailor": tailor}]})


def _find(pid, data=None):
    data = data or internships.load()
    return next((p for p in data["postings"] if p.get("id") == pid), None)


def add_materials(pid, folder):
    """Put the PDFs (or the Markdown when a PDF was not made) on the posting,
    keeping whatever materials it already had."""
    p = _find(pid)
    if not p:
        return []
    # relative to the drafts folder: /internships/open only opens files inside it
    rel = os.path.relpath(os.path.realpath(folder), os.path.realpath(internships.DRAFTS))
    new = []
    for label, names in (("Tailored résumé", ("resume.pdf", "resume.html")),
                         ("Cover letter", ("cover-letter.pdf", "cover-letter.md"))):
        for n in names:
            if os.path.exists(os.path.join(folder, n)):
                new.append({"label": label, "note": os.path.join(rel, n), "url": ""})
                break
    keep = [m for m in (p.get("materials") or [])
            if m.get("label") not in {x["label"] for x in new}]
    mats = new + keep
    internships.apply({"postings": [{"id": pid, "materials": mats}]})
    return mats


def run(pid):
    import resume_tailor
    if not _find(pid):
        return {"error": "no such posting"}
    report(pid, state="running", step="Researching the company and its CEO, then writing")
    r = resume_tailor.run(pid)
    if r.get("error"):
        report(pid, state="error", message=r["error"][:160])
        return r
    add_materials(pid, r["folder"])
    note = []
    if str(r.get("pdf", "")).startswith("not made"):
        note.append("résumé PDF " + r["pdf"])
    if r.get("warning"):
        note.append(r["warning"])
    if not os.path.exists(os.path.join(r["folder"], "cover-letter.pdf")):
        note.append("the letter has a [CHECK] line to read before it can be a PDF")
    report(pid, state="done", step="", message="; ".join(note)[:200])
    return r


def start(body):
    """POST /internships/tailor {id}. Queues it and returns straight away."""
    global _worker
    pid = (body or {}).get("id") or ""
    if not _find(pid):
        return {"error": "no such posting"}
    with _qlock:
        if pid not in _queue:
            _queue.append(pid)
            report(pid, state="queued", step="Waiting its turn")
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_drain, daemon=True)
            _worker.start()
    return internships.load()


def _drain():
    while True:
        with _qlock:
            if not _queue:
                return
            pid = _queue[0]
        try:
            r = subprocess.run([sys.executable, os.path.abspath(__file__), "run", pid],
                               capture_output=True, text=True, timeout=TIMEOUT, env=ENV)
            if r.returncode != 0:
                report(pid, state="error", message=(r.stderr or "failed").strip().splitlines()[-1][:160])
        except subprocess.TimeoutExpired:
            report(pid, state="error", message="Took over twenty minutes - stopped.")
        finally:
            with _qlock:
                _queue.pop(0)


def main():
    if len(sys.argv) != 3 or sys.argv[1] != "run":
        print(__doc__)
        return 2
    r = run(sys.argv[2])
    print(json.dumps(r, indent=1, default=str))
    return 1 if r.get("error") else 0


if __name__ == "__main__":
    sys.exit(main())
