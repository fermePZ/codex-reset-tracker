"""One bounded poll, suitable for GitHub Actions. Default mode is read-only."""
import argparse
import json
import os
import socket
import ssl
import sys
import time
from datetime import UTC, datetime
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPRedirectHandler, Request, urlopen
from xml.etree.ElementTree import ParseError

from announcements import read_feed
from latest import update_latest, translation_due
from storage import BranchStore, FileStore
from tracker import Rejected, Uncertain, deliver, empty_state, ingest

RSS = "https://nitter.mizuki.st/thsottiaux/with_replies/rss"
LIMIT = 4 * 1024 * 1024
KEYBOARD = {
    "keyboard": [[{"text": "⏳ До сброса лимитов"}, {"text": "📢 Последнее объявление"}]],
    "is_persistent": True,
    "resize_keyboard": True,
    "one_time_keyboard": False,
}


def fetch():
    for attempt in range(3):
        try:
            with urlopen(Request(RSS, headers={"User-Agent": "CodexResetTracker/1.0"}), timeout=15) as response:
                data = response.read(LIMIT + 1)
            if len(data) > LIMIT:
                raise ValueError
            return read_feed(data)
        except (OSError, HTTPException, ParseError, ValueError, LookupError):
            print(f"Ошибка RSS ({attempt+1}/3)")
            if attempt < 2:
                time.sleep(2 ** (attempt + 1))
    return None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def telegram():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        raise ValueError("Telegram configuration missing")
    opener = build_opener(NoRedirect)

    def send(text):
        data = urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "true",
                          "reply_markup": json.dumps(KEYBOARD)}).encode()
        request = Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
        for attempt in range(3):
            try:
                with opener.open(request, timeout=15) as response:
                    result = json.load(response)
                if result.get("ok") is not True:
                    raise Rejected()
                return
            except HTTPError as err:
                print("Telegram error HTTP", err.code)
                if err.code != 429 or attempt == 2:
                    if 500 <= err.code < 600:
                        raise Uncertain() from None
                    raise Rejected() from None
                try:
                    delay = int(json.load(err)["parameters"]["retry_after"])
                except (KeyError, TypeError, ValueError, OSError):
                    delay = 5
                if delay > 30:
                    raise Rejected() from None
                time.sleep(max(1, delay))
            except URLError as err:
                print("Telegram error at connection:", type(err.reason).__name__)
                if isinstance(err.reason, (socket.gaierror, ConnectionRefusedError, ssl.SSLCertVerificationError)):
                    if attempt == 2:
                        raise Rejected() from None
                    time.sleep(2 ** (attempt + 1))
                    continue
                raise Uncertain() from None
            except (OSError, ValueError, HTTPException, AttributeError) as err:
                print("Telegram error during response:", type(err).__name__)
                raise Uncertain() from None

    return send


def run(mode, store, clock=lambda: datetime.now(UTC)):
    if mode == "test":
        telegram()("✅ Тест Codex Reset Tracker. Доставка в Telegram работает.")
        print("Telegram OK (test)")
        return True
    preview = mode == "preview"
    state = empty_state() if preview else store.load()
    send = print if preview else telegram()
    save = (lambda _: None) if preview else store.save
    posts = fetch()
    now = clock()
    print(f"Публикаций автора — {len(posts or [])}")
    ingest(state, posts, now)
    if not preview:
        update_latest(state, posts, now)
    ok = deliver(state, now, send, save)
    if not preview and translation_due(state, now) and os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print("translate=true", file=output)
    if not ok:
        print("Ошибка доставки. Проверьте конфигурацию и состояние.")
    return ok and bool(posts)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", nargs="?", choices=("preview", "live", "test"), default="preview")
    parser.add_argument("--git-state", action="store_true")
    args = parser.parse_args()
    store = BranchStore() if args.git_state else FileStore("state.json")
    try:
        return 0 if run(args.mode, store) else 1
    except Exception as error:
        # HTTP exceptions may contain a bot URL, response body or chat ID.
        print("Запуск прерван. Тип ошибки —", type(error).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
