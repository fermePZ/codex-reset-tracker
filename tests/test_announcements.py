import unittest
from datetime import datetime
from email.utils import parsedate_to_datetime

from announcements import Post, announcements, read_feed
from timing import DISPLAY, parse_time

PUBLISHED = parsedate_to_datetime("Sun, 27 Dec 2026 01:21:52 GMT")
EXAMPLE = ("Plus reset got a bit stuck, but done now. Tomorrow there is another one "
           "to celebrate the holidays. Lands by 4pm PST.")


def detect(text):
    return announcements(Post("1", PUBLISHED, text))


class TimingTests(unittest.TestCase):
    def test_real_post(self):
        reset, = detect(EXAMPLE)
        self.assertEqual(reset.plans, "Plus")
        self.assertFalse(reset.done)
        self.assertEqual(reset.timing.kind, "deadline")
        self.assertEqual(reset.timing.at.astimezone(DISPLAY).isoformat(), "2026-12-28T05:00:00+05:00")

    def test_times(self):
        for text, expected, kind in [
            ("today at 6:20 pm PT", "2026-12-27T02:20Z", "exact"),
            ("tomorrow at 7pm PT (03:00 UTC)", "2026-12-28T03:00Z", "exact"),
            ("tomorrow by 4pm PST", "2026-12-28T00:00Z", "deadline"),
            ("today at 15:10 UTC", "2026-12-27T15:10Z", "exact"),
            ("tomorrow around 4pm PDT", "2026-12-27T23:00Z", "approx"),
            ("tomorrow 12am PT", "2026-12-27T08:00Z", "exact"),
            ("tomorrow at noon ET", "2026-12-27T17:00Z", "exact"),
            ("in 2 hours", "2026-12-27T03:21:52Z", "exact"),
            ("in about 1.5 hours", "2026-12-27T02:51:52Z", "approx"),
            ("in two hours and 15 minutes", "2026-12-27T03:36:52Z", "exact"),
            ("within 45 minutes", "2026-12-27T02:06:52Z", "deadline"),
            ("Dec 28th, 2026 at 16:00 UTC+05:30", "2026-12-28T10:30Z", "exact"),
            ("2026-12-28T14:00:00Z", "2026-12-28T14:00Z", "exact"),
            ("1 January at 4 pm GMT", "2027-01-01T16:00Z", "exact"),
            ("Monday 3pm EST", "2026-12-28T20:00Z", "exact"),
            ("by tomorrow at 9 a.m. PT", "2026-12-27T17:00Z", "deadline"),
            ("today 18:30 UTC-05:00", "2026-12-26T23:30Z", "exact"),
        ]:
            with self.subTest(text=text):
                t = parse_time(text, PUBLISHED)
                self.assertEqual(t.at, datetime.fromisoformat(expected))
                self.assertEqual(t.kind, kind)

    def test_dst(self):
        self.assertEqual(parse_time("July 4, 2027 at 4pm PT", PUBLISHED).at,
                         datetime.fromisoformat("2027-07-04T23:00Z"))
        for text in ["2027-03-14 at 2:30am PT", "Nov 7 2027 at 1:30am PT"]:
            self.assertIsNone(parse_time(text, PUBLISHED).at)

    def test_unknown(self):
        for text in ["tomorrow", "soon", "by 4", "4 PT", "by 25:00 UTC", "4pm IST", "4pm XYZ", "4pm to 5pm",
                     "between 4pm and 6pm", "2026-02-31 16:00", "3-5pm PT"]:
            with self.subTest(text=text):
                self.assertIsNone(parse_time(text, PUBLISHED).at)
        self.assertEqual(parse_time("tomorrow", PUBLISHED).day, "27.12.2026 PT")


class FilterTests(unittest.TestCase):
    def test_ignore(self):
        for text in ["How to reset your Codex password", "Codex limits increased for Plus",
                     "Reset my git branch", "When will Codex limits reset?",
                     "No reset for Plus tomorrow", "Refresh the Codex page", "No plans to reset Codex limits",
                     "Use /status to see when limits reset", "Codex limits reset every 5 hours",
                     "Image generation limits reset at 4pm", "Pro reset canceled"]:
            with self.subTest(text=text):
                self.assertFalse(detect(text))

    def test_plans(self):
        self.assertEqual(detect("Codex reset for Plus, Pro and Edu at 16:00 UTC")[0].plans, "Plus, Pro, Edu")
        self.assertEqual(detect("Reset for all plans in 2 hours")[0].plans, "все тарифы")
        self.assertEqual(detect("Second reset landing tomorrow by 4pm PST")[0].plans, "не указан")
        self.assertTrue(detect("We have reset Codex limits")[0].done)
        self.assertIsNone(detect("Pro reset coming soon")[0].timing.at)
        a, b = detect("Plus reset at 1pm PT and Pro at 4pm PT")
        self.assertEqual((a.plans, b.plans), ("Plus", "Pro"))
        self.assertNotEqual(a.timing.at, b.timing.at)

    def test_rss(self):
        item = ("<item><title>R to @pro: Plus reset tomorrow at 4pm</title>"
                "<pubDate>Sun, 27 Dec 2026 01:21:52 GMT</pubDate>"
                "<link>http://nitter.mizuki.st/thsottiaux/status/123#m</link>"
                "<dc:creator>@thsottiaux</dc:creator></item>")
        data = ('<rss xmlns:dc="urn:dc"><channel>' + item * 2 +
                item.replace("123", "124").replace("R to", "RT by") +
                item.replace("123", "125").replace("@thsottiaux", "@someone") +
                item.replace("123", "126").replace("2026", "invalid") +
                item.replace("/thsottiaux/", "/other/") + "</channel></rss>")
        post, = read_feed(data.encode())
        self.assertEqual(post.id, "123")
        self.assertEqual(announcements(post)[0].plans, "Plus")
        self.assertEqual(post.published, PUBLISHED)

    def test_empty_feed(self):
        with self.assertRaises(ValueError):
            read_feed(b"<rss/>")
