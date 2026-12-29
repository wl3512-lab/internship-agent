"""An ATS résumé kept as a Word file: applications are tailored from it, in its plain layout."""
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _fixture  # noqa: F401
import config
import internships
import resume_ats
import resume_tailor

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def para(text, bullet=False):
    runs = "<w:r><w:tab/></w:r>".join(
        '<w:r><w:t xml:space="preserve">%s</w:t></w:r>' % t.replace("&", "&amp;") for t in text.split("\t"))
    return "<w:p>%s%s</w:p>" % ("<w:pPr><w:numPr/></w:pPr>" if bullet else "", runs)


def docx(folder):
    rows = [
        ("Sam Rivera",), ("UX Designer | Product Designer | Design + Code",),
        ("Vancouver, BC | (555) 010-0000 | sam@northgate.example",), ("samrivera.example",),
        ("Education",), ("Northgate University\tExpected May 2029",), ("BFA, Interaction Design. Major GPA: 3.80",),
        ("Experience",), ("Design Lead\tSep 2026 – Nov 2026",), ("Northgate Studio, Vancouver, BC",),
        ("Led a three-designer team.", True), ("Built 40 Figma components.", True),
        ("Projects",), ("Tidepool, Habit App (web)\t2025 – 2026",), ("Solo Designer & Developer",),
        ("Interviewed 8 students.", True),
        ("Lantern, Light Piece\tSpring 2026",), ("Solo Designer",), ("Built a room-scale light piece in Python.", True),
        ("Skills",), ("Design: Figma, prototyping",), ("Technical: JavaScript, React, Python",),
    ]
    path = os.path.join(folder, "ats.docx")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", "<w:document %s><w:body>%s</w:body></w:document>"
                   % (W, "".join(para(*r) for r in rows)))
    return path


class AtsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = docx(self.tmp.name)
        self.r = resume_ats.parse(self.path)

    def test_structure_is_read(self):
        r = self.r
        self.assertEqual(r["name"], "Sam Rivera")
        self.assertEqual(r["contact_lines"], ["Vancouver, BC | (555) 010-0000 | sam@northgate.example", "samrivera.example"])
        job = r["experience"][0]
        self.assertEqual((job["title"], job["dates"], job["org"]),
                         ("Design Lead", "Sep 2026 – Nov 2026", "Northgate Studio, Vancouver, BC"))
        self.assertEqual(job["body"], ["Led a three-designer team.", "Built 40 Figma components."])
        self.assertEqual([p["title"] for p in r["projects"]], ["Tidepool, Habit App (web)", "Lantern, Light Piece"])
        self.assertEqual(r["skills"]["Technical"], ["JavaScript", "React", "Python"])

    def test_an_unknown_layout_is_refused(self):
        bad = os.path.join(self.tmp.name, "bad.docx")
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("word/document.xml", "<w:document %s><w:body>%s</w:body></w:document>" % (W, para("Hello")))
        with self.assertRaises(ValueError):
            resume_ats.parse(bad)

    def test_only_used_when_the_profile_names_the_file(self):
        self.assertIsNone(resume_ats.path({}))
        self.assertEqual(resume_ats.path({"resume_ats": self.path}), self.path)
        with self.assertRaises(ValueError):   # a moved file must not quietly fall back to another layout
            resume_ats.path({"resume_ats": self.path + ".gone"})

    def _plan(self, requirements):
        profile = dict(config.load_profile(), resume_ats=self.path, resume_design="/nope.html")
        old = config.load_profile
        config.load_profile = lambda *a, **k: profile
        self.addCleanup(setattr, config, "load_profile", old)
        tracker = os.path.join(self.tmp.name, "tracker.json")
        with open(tracker, "w") as fh:
            import json
            json.dump({"postings": [{"id": "x:1", "company": "Acme", "role": "Product Design Intern",
                                     "requirements": requirements}], "asks": [], "notes": [], "runs": []}, fh)
        plan, err = resume_tailor.build("x:1", tracker)
        self.assertIsNone(err)
        return plan

    def test_tailoring_reorders_the_ats_text_and_renders_it_plain(self):
        plan = self._plan("Experience with Python and prototyping.")
        self.assertEqual(plan["skills"]["Technical"]["items"][0], "Python")
        self.assertEqual(plan["projects"][0]["entry"]["title"], "Lantern, Light Piece")
        page = resume_tailor.render_html(plan)
        self.assertIn("Arial", page)
        self.assertNotIn("fonts.googleapis", page)
        self.assertIn("Sep 2026 – Nov 2026", page)
        self.assertIn("Solo Designer &amp; Developer", page)
        self.assertIn("Expected May 2029", page)
        self.assertEqual(page.count("<li>"), 4)
        self.assertIn("samrivera.example", page)

    def test_a_posting_that_names_nothing_keeps_every_project_that_fits(self):
        import unittest.mock as mock
        real = resume_ats.parse(self.path)
        real["projects"].append(dict(real["projects"][0], title="Third, Game (web)"))
        with mock.patch.object(resume_ats, "parse", return_value=real):
            plan = self._plan("")
        self.assertEqual(len(plan["projects"]), 3)
        self.assertEqual(plan["cut"], [])


if __name__ == "__main__":
    unittest.main()
