import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import status_banner as s  # noqa: E402


def ts(body: str) -> str:
    return f"/** header */\n\nexport const banner = {{\n{body}\n}};\n\nexport const maintenance = {{\n\tenabled: true,\n}};\n"


ON = """\t/** Set to true to display the status banner. */
\tenabled: true,
\t/** 'info' (dark green) | 'warning' (gold) | 'error' (red) */
\ttype: 'info' as 'info' | 'warning' | 'error',
\tmessage: 'In beta: things may change.',
\t/** Optional link after the message; set to null for none. */
\tlink: { label: 'Send us feedback', href: 'mailto:geo@example.org' } as { label: string; href: string } | null,"""


class ReadBanner(unittest.TestCase):
    def test_reads_the_real_file(self):
        # status.ts as it is in the repo must parse, whatever it says
        s.read_banner(s.STATUS_TS.read_text())

    def test_reads_fields(self):
        self.assertEqual(s.read_banner(ts(ON)), {
            "type": "info",
            "message": "In beta: things may change.",
            "link": {"label": "Send us feedback", "href": "mailto:geo@example.org"},
        })

    def test_off(self):
        self.assertIsNone(s.read_banner(ts(ON.replace("enabled: true", "enabled: false"))))

    def test_comments_ignored(self):
        body = ON.replace("enabled: true,", "// enabled: true,\n\tenabled: false,")
        self.assertIsNone(s.read_banner(ts(body)))

    def test_no_link(self):
        body = ON.replace("link: { label: 'Send us feedback', href: 'mailto:geo@example.org' }", "link: null")
        self.assertIsNone(s.read_banner(ts(body))["link"])

    def test_double_quotes_escapes_and_wrapped_message(self):
        body = ON.replace("message: 'In beta: things may change.'",
                          "message:\n\t\t\"We're \\\"down\\\" today\"")
        self.assertEqual(s.read_banner(ts(body))["message"], 'We\'re "down" today')

    def test_bad_type(self):
        with self.assertRaises(s.StatusError):
            s.read_banner(ts(ON.replace("type: 'info'", "type: 'loud'")))

    def test_missing_banner(self):
        with self.assertRaises(s.StatusError):
            s.read_banner("export const maintenance = {\n};\n")

    def test_maintenance_not_read(self):
        # maintenance.enabled after the banner mustn't be taken for banner.enabled
        body = ON.replace("\tenabled: true,\n", "")
        with self.assertRaises(s.StatusError):
            s.read_banner(ts(body))


class Render(unittest.TestCase):
    def test_off_is_empty(self):
        self.assertEqual(s.render(None), "")

    def test_escapes(self):
        out = s.render({"type": "warning", "message": "a <b> & c",
                        "link": {"label": "x\"y", "href": "https://e.org/?a=1&b=2"}})
        self.assertIn("a &lt;b&gt; &amp; c", out)
        self.assertIn('href="https://e.org/?a=1&amp;b=2"', out)
        self.assertIn("x&quot;y", out)
        self.assertIn("gq-status--warning", out)
        self.assertIn('aria-label="Service notice"', out)

    def test_styled_without_the_stylesheet(self):
        out = s.render({"type": "info", "message": "m", "link": None})
        self.assertIn('width="16" height="16"', out)
        self.assertIn("background-color:#00231b", out)

    def test_no_link(self):
        out = s.render({"type": "info", "message": "m", "link": None})
        self.assertNotIn("<a ", out)


if __name__ == "__main__":
    unittest.main()
