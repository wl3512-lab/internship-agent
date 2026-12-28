"""A résumé whose PDF text puts the skills label on the same line as its first group,
and whose date ranges give the year once ("Sep – Nov 2026")."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _fixture  # noqa: F401
import resume_model
import resume_tailor

TEXT = """Sam Rivera
Product Designer · Design + Code
Education
Northgate University, School of Design Expected May 2029
Experience
UX/UI Team Lead Sep – Nov 2026
Northgate Design Studio · Client: Harbor Health · Vancouver, BC
Audited 7 core screens with numbered findings, redesigned the landing view for new patients, and then unified
Home, Results, and Ask in one component system.
Presented weekly to the client.
Resident Visual Artist May – Aug 2026
The Lantern Room · Vancouver, BC
Performed live visuals every Friday.
Founder Jun 2024 – Present
Rivera Studio · Vancouver, BC
Ran a print studio.
Selected Projects
Tidepool · Habit Tracker App · Solo Designer Fall 2023 – Dec 2026
Designed calendar nudges that adapt from one-
tap declines.
Figma · React · Supabase · Usability Testing
Skills & Tools Design Figma, Adobe Creative Suite (Illustrator, Photoshop, After Effects), Blender,
interactive prototyping, design systems
Research User interviews, usability testing, design
critique
Technical Swift, Python, C++,
Arduino, Git
Languages English (Native), Mandarin (Native)
"""


class InlineLayoutTests(unittest.TestCase):
    def setUp(self):
        self.r = resume_model.parse(TEXT)

    def test_skills_on_the_label_line_are_skills_not_a_project_bullet(self):
        self.assertEqual(list(self.r["skills"]), ["Design", "Research", "Technical", "Languages"])
        self.assertEqual(self.r["projects"][0]["body"],
                         ["Designed calendar nudges that adapt from one-tap declines."])

    def test_a_skills_line_that_wraps_keeps_every_item_separate(self):
        self.assertEqual(self.r["skills"]["Technical"], ["Swift", "Python", "C++", "Arduino", "Git"])
        self.assertEqual(self.r["skills"]["Research"], ["User interviews", "usability testing", "design critique"])

    def test_a_bracketed_list_is_one_skill(self):
        self.assertEqual(self.r["skills"]["Design"],
                         ["Figma", "Adobe Creative Suite (Illustrator, Photoshop, After Effects)", "Blender",
                          "interactive prototyping", "design systems"])

    def test_a_range_with_one_year_leaves_no_month_in_the_title(self):
        got = [(e["title"], resume_tailor.pretty_dates(e["dates"])) for e in self.r["experience"]]
        self.assertEqual(got, [("UX/UI Team Lead", "Sep \u2013 Nov 2026"),
                               ("Resident Visual Artist", "May \u2013 Aug 2026"),
                               ("Founder", "Jun 2024 \u2013 Present")])

    def test_a_wrapped_bullet_may_continue_with_a_capital(self):
        self.assertEqual(len(self.r["experience"][0]["body"]), 2)
        self.assertIn("then unified Home, Results", self.r["experience"][0]["body"][0])

    def test_short_bullets_without_full_stops_stay_separate(self):
        text = TEXT.replace("Presented weekly to the client.", "Presented weekly to the client\nRan the critiques")
        self.assertEqual(self.r["experience"][0]["body"][1:], ["Presented weekly to the client."])
        self.assertEqual(resume_model.parse(text)["experience"][0]["body"][1:],
                         ["Presented weekly to the client", "Ran the critiques"])

    def test_check_passes_on_a_good_parse(self):
        self.assertEqual(resume_model.check(TEXT), [])

    def test_check_reports_a_skills_section_that_came_out_empty(self):
        text = TEXT.replace("Skills & Tools Design", "Skills & Tools Craft").split("Research User")[0]
        self.assertTrue(resume_model.check(text))


if __name__ == "__main__":
    unittest.main()
