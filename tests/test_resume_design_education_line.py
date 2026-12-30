"""The education line can carry the GPA beside the date: both belong on the right."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _fixture  # noqa: F401
import resume_design


def render(line):
    plan = {"resume": {"name": "Sam Rivera", "education": [line]}, "tagline": {"text": ""},
            "experience": [], "projects": [], "skills": {}}
    return resume_design.render(plan, lambda d: d, "<head></head>")


class EducationLineTests(unittest.TestCase):
    def test_gpa_sits_with_the_date(self):
        out = render("Northgate University Major GPA 3.80 \u00b7 Expected May 2029")
        self.assertIn('<h3 class="entry-title">Northgate University</h3>', out)
        self.assertIn('<span class="date">Major GPA 3.80 \u00b7 Expected May 2029</span>', out)

    def test_a_line_with_only_a_date_is_unchanged(self):
        out = render("Northgate University Expected May 2029")
        self.assertIn('<h3 class="entry-title">Northgate University</h3>', out)
        self.assertIn('<span class="date">Expected May 2029</span>', out)


if __name__ == "__main__":
    unittest.main()
