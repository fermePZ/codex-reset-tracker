import hashlib
import io
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import bot
from announcements import Post, read_feed
from latest import relevant, translation_due, update_latest
from storage import FileStore
from tracker import empty_state
from translate import download_model, translate, update_translation

NOW = datetime.fromisoformat("2026-12-27T10:00:00Z")
OLD = NOW - timedelta(days=14)
TEXT = ("Plus reset got a bit stuck, but done now. Tomorrow there is another one "
        "to celebrate the holidays. Lands by 4pm PST.")


class LatestTests(unittest.TestCase):
    @patch("translate.urlopen")
    def test_model_integrity_and_fallback(self, open_url):
        data = b"model" * 250000
        with tempfile.TemporaryDirectory() as temp, patch("translate.MODEL_HASH", hashlib.sha256(data).hexdigest()):
            target = Path(temp) / "model.zip"
            open_url.side_effect = [io.BytesIO(b"short"), io.BytesIO(data)]
            download_model(target)
            self.assertEqual(target.read_bytes(), data)
            open_url.side_effect = [TimeoutError, io.BytesIO(data[:-1])]
            with self.assertRaises(ValueError):
                download_model(target)

    def test_long_reply_and_no_quoted_content(self):
        data = b"""<rss><channel><item>
            <title>R to @someone: New timing...</title>
            <description><![CDATA[<p>New timing for the Pro reset.<br>
Tomorrow at 4pm &amp; not today.</p><hr/><blockquote><p>Old reset</p></blockquote>]]></description>
            <pubDate>Sun, 27 Dec 2026 01:21:52 GMT</pubDate>
            <link>https://nitter.mizuki.st/thsottiaux/status/123#m</link>
            </item></channel></rss>"""
        post, = read_feed(data)
        self.assertEqual(post.original, "New timing for the Pro reset.\nTomorrow at 4pm & not today.")
        self.assertTrue(relevant(post))

    def test_relevance(self):
        for text in ["Pro reset tomorrow.", "Codex limits reset in 3 hours.", "Reset landed.",
                     "We're moving the reset to tomorrow.", "The reset has been postponed.",
                     "Reset is running late.", "Reset won't land today. It's delayed until tomorrow.",
                     "The reset was pushed back.", "We have reset Codex limits."]:
            with self.subTest(text=text):
                self.assertTrue(relevant(Post("1", NOW, text)))
        for text in ["Codex limits have increased.", "The password reset is delayed.",
                     "Is the reset delayed?", "Press /status to see when limits reset.",
                     "Server reset postponed."]:
            with self.subTest(text=text):
                self.assertFalse(relevant(Post("2", NOW, text)))

    def test_published_order_not_feed_order_or_event_date(self):
        state = empty_state()
        state["seen"]["1"] = OLD.isoformat()
        update_latest(state, [Post("1", OLD, "Reset landed."),
                              Post("99", OLD - timedelta(days=1), "Plus reset tomorrow."),
                              Post("3", NOW, "Thanks everyone!"),
                              Post("4", NOW + timedelta(hours=1), "Reset landed.")], NOW)
        self.assertEqual(state["latest"]["post"], "1")
        self.assertEqual(state["events"], {})
        state["latest"]["translation"] = "Лимиты сброшены."
        for feed in [None, [], [Post("20", OLD - timedelta(days=1), "Reset landed.")],
                     [Post("1", OLD, "Reset landed.")]]:
            update_latest(state, feed, NOW)
            self.assertEqual(state["latest"]["translation"], "Лимиты сброшены.")
        update_latest(state, [Post("7", NOW, "Reset is delayed.")], NOW)
        self.assertEqual(state["latest"]["post"], "7")
        self.assertIsNone(state["latest"]["translation"])

    def test_persist_and_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            store = FileStore(Path(directory) / "state.json")
            state = empty_state()
            update_latest(state, [Post("1", NOW, TEXT)], NOW)
            store.save(state)
            failing = Mock(side_effect=TimeoutError)
            with patch("builtins.print"):
                update_translation(store, NOW, failing)
            self.assertEqual(store.load()["latest"]["original"], TEXT)
            self.assertFalse(translation_due(store.load(), NOW + timedelta(minutes=59)))
            update_translation(store, NOW + timedelta(hours=1))
            self.assertIn("не позднее 16:00", store.load()["latest"]["translation"])
            update_translation(store, NOW + timedelta(days=2), failing)
            failing.assert_called_once()

    def test_all_sentences_and_no_partial_translation(self):
        convert = Mock(side_effect=["Сброс отложен.", "Завтра в 16:00 PT."])
        self.assertEqual(translate("Reset delayed.\nTomorrow at 4pm PT.", lambda _: convert),
                         "Сброс отложен.\nЗавтра в 16:00 PT.")
        with self.assertRaises(ValueError):
            translate("Plus reset tomorrow at 4pm PT.", lambda _: lambda s: "Сброс завтра.")

    @patch("bot.fetch", return_value=[Post("5", OLD, TEXT)])
    @patch("bot.telegram")
    def test_old_announcement_available_without_sending_alert(self, telegram, fetch):
        with tempfile.TemporaryDirectory() as directory:
            store = FileStore(Path(directory) / "state.json")
            self.assertTrue(bot.run("live", store, lambda: NOW))
            self.assertEqual(store.load()["latest"]["original"], TEXT)
            telegram.return_value.assert_not_called()
