import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _fixture  # noqa: F401
import internships
import intern_tailor_job as job


class TailorJobTests(unittest.TestCase):
    def setUp(self):
        self.data = {"postings": [{"id": "p1", "company": "Later", "role": "Design Intern",
                                   "materials": [{"label": "Portfolio note", "note": "x/portfolio-note.md", "url": ""}]}],
                     "asks": [], "runs": [], "notes": []}
        self.writes = []

        def apply(body, path=None):
            self.writes.append(body)
            for row in body.get("postings", []):
                p = next(x for x in self.data["postings"] if x["id"] == row["id"])
                p.update(row)
            return self.data
        self.patches = [mock.patch.object(internships, "load", lambda *a, **k: self.data),
                        mock.patch.object(internships, "apply", apply)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_unknown_posting_is_refused(self):
        self.assertEqual(job.start({"id": "nope"}), {"error": "no such posting"})

    def test_materials_get_the_pdfs_and_keep_the_rest(self):
        folder = os.path.join(internships.DRAFTS, "later-design-intern")
        os.makedirs(folder, exist_ok=True)
        for n in ("resume.pdf", "cover-letter.md"):
            open(os.path.join(folder, n), "w").close()
        mats = job.add_materials("p1", folder)
        self.assertEqual([m["label"] for m in mats], ["Tailored résumé", "Cover letter", "Portfolio note"])
        self.assertEqual(mats[0]["note"], "later-design-intern/resume.pdf")
        self.assertEqual(mats[1]["note"], "later-design-intern/cover-letter.md")

    def test_run_reports_done_with_the_letter_check_note(self):
        folder = os.path.join(internships.DRAFTS, "later-design-intern-2")
        os.makedirs(folder, exist_ok=True)
        open(os.path.join(folder, "resume.pdf"), "w").close()
        fake = mock.Mock(run=lambda pid: {"folder": folder, "pdf": "resume.pdf"})
        with mock.patch.dict(sys.modules, {"resume_tailor": fake}):
            job.run("p1")
        t = self.data["postings"][0]["tailor"]
        self.assertEqual(t["state"], "done")
        self.assertIn("[CHECK]", t["message"])


if __name__ == "__main__":
    unittest.main()
