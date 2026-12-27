import io
import json
import socket
import subprocess
import tempfile
import unittest
from contextlib import chdir, redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs

import bot
from announcements import Post
from storage import BranchStore, FileStore, decode
from tracker import Rejected, Uncertain, deliver, empty_state, ingest

NOW = datetime.fromisoformat("2026-12-27T10:00:00Z")
MIN = timedelta(minutes=1)
POST = Post("123", NOW - 60 * MIN, "Plus reset coming in 2 hours")
DUE = NOW + 60 * MIN


class StateTests(unittest.TestCase):
    def setUp(self):
        self.state = empty_state()
        self.sent = []
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = FileStore(Path(self.temp.name) / "state.json")

    def poll(self, now, posts=()):
        ingest(self.state, posts, now)
        with redirect_stdout(io.StringIO()):
            self.assertTrue(deliver(self.state, now, self.sent.append, self.store.save))
        self.state = self.store.load()

    def test_baseline(self):
        self.poll(NOW, [POST, POST, Post("2", NOW, "Pro reset soon"),
                        Post("3", NOW, "Plus reset done now"),
                        Post("4", NOW - timedelta(days=8), "Pro reset in 10 days"),
                        Post("5", NOW - 3 * MIN, "Codex reset in 1 minute")])
        self.assertEqual(len(self.sent), 1)
        self.assertIn("16:00 UTC+5", self.sent[0])
        self.assertIn("осталось 1 ч", self.sent[0])
        self.assertIn("https://x.com/thsottiaux/status/123", self.sent[0])
        self.poll(NOW + MIN, [POST, Post("6", NOW - MIN, "Plus reset at 11:00 UTC")])
        self.assertEqual(len(self.sent), 1)

    def test_late_delivery_once_even_without_rss(self):
        self.poll(NOW, [POST])
        for offset in (-16, -11, -2, 8, 10):
            self.poll(DUE + offset * MIN)
        self.assertEqual(len(self.sent), 3)
        self.assertIn("11 мин", self.sent[1])
        self.assertIn("8 мин", self.sent[2])
        self.assertIn("не подтверждён", self.sent[2])

    def test_cross_both_thresholds(self):
        self.poll(NOW, [POST])
        self.poll(DUE + MIN)
        self.assertEqual(len(self.sent), 2)
        self.assertIn("Наступило", self.sent[-1])

    def test_exact_boundaries(self):
        self.poll(NOW, [POST])
        self.poll(DUE - 15 * MIN)
        self.poll(DUE)
        self.poll(DUE)
        self.assertEqual(len(self.sent), 3)
        self.assertIn("осталось 15 мин", self.sent[1])

    def test_late_discovery_and_expiry(self):
        self.poll(DUE - MIN, [POST])
        self.poll(DUE - MIN)
        self.poll(DUE + timedelta(hours=4))
        self.assertEqual(len(self.sent), 1)

    def test_new_unknown_and_done(self):
        self.poll(NOW, [POST])
        self.poll(NOW + MIN, [Post("7", NOW + MIN, "Pro reset soon"),
                              Post("8", NOW + MIN, "We have reset all Codex limits")])
        self.assertIn("не указано", self.sent[1])
        self.assertNotIn("UTC+5", self.sent[1])
        self.assertIn("уже выполнен", self.sent[2])

    def test_failure_after_checkpoint(self):
        ingest(self.state, [POST], NOW)
        for error in [Rejected, Uncertain]:
            with self.assertRaises(RuntimeError):
                def checked(message):
                    saved = self.store.load()
                    self.assertIn("sending", next(iter(saved["events"].values())))
                    raise RuntimeError
                deliver(self.state, NOW, checked, self.store.save)
            with redirect_stdout(io.StringIO()):
                self.assertFalse(deliver(self.store.load(), NOW, self.sent.append, self.store.save))
            self.assertFalse(self.sent)
            self.state = empty_state()
            ingest(self.state, [POST], NOW)
            self.assertFalse(deliver(self.state, NOW, lambda _: self.raise_error(error), self.store.save))
            event = next(iter(self.store.load()["events"].values()))
            self.assertEqual("sending" in event, error == Uncertain)
            self.state = empty_state()
            ingest(self.state, [POST], NOW)

    @staticmethod
    def raise_error(error):
        raise error()

    def test_git_state_round_trip(self):
        with chdir(self.temp.name):
            def git(*args):
                return subprocess.check_output(["git", *args], stderr=subprocess.PIPE)
            git("init", "--bare", "remote.git")
            git("init", "client")
            with chdir("client"):
                git("remote", "add", "origin", str(Path("../remote.git").resolve()))
                store = BranchStore()
                state = store.load()
                ingest(state, [POST], NOW)
                store.save(state)
                original = store.head
                store.save(state)
                self.assertEqual(store.head, original)
                fresh = BranchStore()
                self.assertEqual(fresh.load(), state)
                with redirect_stdout(io.StringIO()):
                    deliver(state, NOW, self.sent.append, fresh.save)
                self.assertEqual(BranchStore().load(), state)
                self.assertEqual(git("ls-tree", "--name-only", fresh.head).strip(), b"state.json")

    def test_bad_state(self):
        with self.assertRaises(ValueError):
            decode('{"version": 999}')

    @patch("bot.fetch", return_value=None)
    @patch("bot.telegram")
    def test_rss_failure(self, telegram, fetch):
        self.poll(NOW, [POST])
        with redirect_stdout(io.StringIO()):
            self.assertFalse(bot.run("live", self.store, lambda: DUE))
        telegram.return_value.assert_called_once()
        self.assertIn("Наступило", telegram.return_value.call_args.args[0])


@patch("bot.os", new=type("Env", (), {"environ": {"TELEGRAM_BOT_TOKEN": "fake-secret", "TELEGRAM_CHAT_ID": "12345"}}))
class NetworkTests(unittest.TestCase):
    @patch("bot.build_opener")
    def test_telegram_payload(self, opener):
        request = opener.return_value.open
        request.return_value = io.BytesIO(b'{"ok":true,"result":{"message_id":1}}')
        bot.telegram()("Сброс Plus")
        payload = parse_qs(request.call_args.args[0].data.decode())
        self.assertEqual(payload["chat_id"], ["12345"])
        self.assertEqual(payload["text"], ["Сброс Plus"])
        keyboard = json.loads(payload["reply_markup"][0])
        self.assertTrue(keyboard["is_persistent"])
        self.assertFalse(keyboard["one_time_keyboard"])
        self.assertEqual(keyboard["keyboard"][0][0]["text"], "⏳ До сброса лимитов")
        self.assertEqual(keyboard["keyboard"][0][1]["text"], "📢 Последнее объявление")

    @patch("bot.time.sleep")
    @patch("bot.build_opener")
    def test_telegram_throttling(self, opener, sleep):
        err = HTTPError("url", 429, "", {}, io.BytesIO(b'{"parameters":{"retry_after":2}}'))
        opener.return_value.open.side_effect = [err, io.BytesIO(b'{"ok":true}')]
        log = io.StringIO()
        with redirect_stdout(log):
            bot.telegram()("Тест")
        self.assertIn("HTTP 429", log.getvalue())
        sleep.assert_called_once_with(2)

    @patch("sys.argv", ["bot.py", "test"])
    @patch("bot.build_opener")
    def test_no_secrets_in_log(self, opener):
        opener.return_value.open.side_effect = URLError("fake-secret 12345")
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            self.assertEqual(bot.main(), 1)
        self.assertNotIn("fake-secret", log.getvalue())
        self.assertNotIn("12345", log.getvalue())

    @patch("bot.time.sleep")
    @patch("bot.build_opener")
    def test_connection_retry(self, opener, sleep):
        open_url = opener.return_value.open
        open_url.side_effect = [URLError(socket.gaierror()), URLError(ConnectionRefusedError()),
                                io.BytesIO(b'{"ok":true}')]
        with redirect_stdout(io.StringIO()):
            bot.telegram()("Тест")
        self.assertEqual(open_url.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    @patch("bot.time.sleep")
    @patch("bot.urlopen")
    def test_rss_retries(self, urlopen, sleep):
        urlopen.side_effect = [TimeoutError(), io.BytesIO(b"<bad"), io.BytesIO(b"<rss/>")]
        with redirect_stdout(io.StringIO()):
            self.assertIsNone(bot.fetch())
        self.assertEqual(urlopen.call_count, 3)

    @patch("bot.fetch", return_value=[POST])
    @patch("bot.telegram")
    def test_preview_no_send_or_state(self, telegram, fetch):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertTrue(bot.run("preview", None, lambda: NOW))
        self.assertIn("Plus", out.getvalue())
        telegram.assert_not_called()
