"""Manual Actions entry point. Never print credentials, Telegram objects or network exceptions."""
import hashlib
import hmac
import json
import os
import sys
from urllib.request import build_opener, Request

from bot import KEYBOARD, NoRedirect, telegram

HOOK = "https://codex-reset-status-fermepz.fermepz.workers.dev/telegram"
OPENER = build_opener(NoRedirect)


def post(url, payload, headers=None):
    request = Request(url, json.dumps(payload).encode(),
                      {"Content-Type": "application/json", **(headers or {})})
    with OPENER.open(request, timeout=16) as response:
        return json.load(response) if response.status != 204 else None


def configure(mode):
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    chat = str(int(os.environ["TELEGRAM_CHAT_ID"].strip()))
    if not token:
        raise ValueError
    secret = hmac.new(token.encode(), ("codex-status/v1/" + HOOK).encode(), "sha256").hexdigest()
    if mode == "verifier":
        # Public, one-way configuration value. It is not accepted as a webhook credential.
        print("VERIFIER=" + hashlib.sha256((secret + "\n" + chat).encode()).hexdigest())
        return
    if mode not in ("enable", "check", "keyboard"):
        raise ValueError

    def api(method, **params):
        result = post(f"https://api.telegram.org/bot{token}/{method}", params)
        if result.get("ok") is not True:
            raise RuntimeError
        return result["result"]

    def probe(text, chat_id):
        return post(HOOK, {"message": {"chat": {"id": chat_id}, "text": text}},
                    {"X-Telegram-Bot-Api-Secret-Token": secret})

    current = api("getWebhookInfo")["url"]
    if current and current != HOOK:
        raise RuntimeError("Existing unrelated webhook")
    if probe("/status", int(chat) + 1) is not None:
        raise RuntimeError("Unexpected chat accepted")
    for command in ["/status", KEYBOARD["keyboard"][0][0]["text"]]:
        response = probe(command, int(chat))
        if (not response or response["method"] != "sendMessage" or str(response["chat_id"]) != chat
                or response["reply_markup"] != KEYBOARD or not response["text"]
                or response["text"].startswith("Не удалось")):
            raise RuntimeError("Invalid status response")
    print("Probe OK: /status, persistent keyboard, chat filter, GitHub state")
    if mode == "enable":
        api("setWebhook", url=HOOK, secret_token=secret, allowed_updates=["message"],
            max_connections=3, drop_pending_updates=False)
        api("setMyCommands", scope={"type": "chat", "chat_id": int(chat)},
            commands=[{"command": "status", "description": "Сколько осталось до сброса лимитов Codex"}])
    info = api("getWebhookInfo")
    if info["url"] != HOOK:
        raise RuntimeError("Webhook not configured")
    print("Webhook OK. Pending updates:", int(info["pending_update_count"]))
    if mode == "keyboard" or (mode == "enable" and not current):
        telegram()("Кнопка «⏳ До сброса лимитов» подключена. Нажмите её или отправьте /status.")
        print("Keyboard sent")


if __name__ == "__main__":
    try:
        configure(sys.argv[1])
    except Exception as error:
        print("Setup failed:", type(error).__name__, getattr(error, "code", ""))
        sys.exit(1)
