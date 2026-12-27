"""State machine independent of the RSS, Git and Telegram transports."""
from datetime import datetime, timedelta

from announcements import announcements
from timing import DISPLAY

RECENT = timedelta(days=7)
FRESH = timedelta(hours=24)
LEAD = timedelta(minutes=15)
GRACE = timedelta(hours=3)
MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()


def empty_state():
    return {"version": 1, "started": None, "seen": {}, "events": {}}


def ingest(state, posts, now):
    if not posts:
        return
    if not state["started"]:
        state["started"] = now.isoformat()
    started = datetime.fromisoformat(state["started"])
    cutoff = now - RECENT
    state["seen"] = {k: v for k, v in state["seen"].items() if datetime.fromisoformat(v) >= cutoff}
    for post in posts:
        if post.id in state["seen"] or not cutoff <= post.published <= now:
            continue
        state["seen"][post.id] = post.published.isoformat()
        for reset in announcements(post):
            t = reset.timing
            future = t.at and t.at > now
            if not future and (post.published <= started or now - post.published > FRESH):
                continue
            if t.at and now - t.at > GRACE:
                continue
            key = f"{reset.plans}/{t.at.isoformat() if t.at else post.id}"
            state["events"].setdefault(key, {
                "post": post.id, "published": post.published.isoformat(),
                "plans": reset.plans, "kind": t.kind, "day": t.day, "done": reset.done,
                "at": t.at.isoformat() if t.at else None, "sent": [],
            })


def stage_for(event, now):
    sent = event["sent"]
    if not event["at"]:
        if now - datetime.fromisoformat(event["published"]) <= FRESH and "news" not in sent:
            return "news"
        return None
    delta = datetime.fromisoformat(event["at"]) - now
    if delta <= timedelta(0):
        return "due" if delta >= -GRACE and "due" not in sent else None
    if "news" not in sent:
        return "news"
    if delta <= LEAD and "soon" not in sent:
        return "soon"
    return None


def duration(delta):
    minutes = int(abs(delta.total_seconds()) // 60)
    if not minutes:
        return "меньше минуты"
    hours, minutes = divmod(minutes, 60)
    return " ".join(x for x in (f"{hours} ч" if hours else "", f"{minutes} мин" if minutes else "") if x)


def format_message(event, stage, now):
    title = {"news": "📢 Сброс лимитов Codex", "soon": "⏳ Напоминание о сбросе лимитов Codex",
             "due": "🔔 Наступило объявленное время для Codex"}[stage]
    lines = [title, f"Тариф — {event['plans']}"]
    if event["done"]:
        lines.append("По сообщению Tibo, сброс уже выполнен. Точное время не указано.")
    elif event["at"]:
        at = datetime.fromisoformat(event["at"]).astimezone(DISPLAY)
        prefix = {"deadline": "Крайний срок — не позднее", "approx": "Ориентировочно",
                  "exact": "Объявленное время —"}[event["kind"]]
        fmt = "%H:%M:%S" if at.second else "%H:%M"
        lines.append(f"{prefix} {at.day} {MONTHS[at.month-1]} {at.year}, {at:{fmt}} UTC+5")
        if stage == "due":
            if now - at >= timedelta(minutes=1):
                lines.append(f"С момента указанного времени прошло {duration(now-at)}.")
            lines.append("Фактический сброс пока не подтверждён. Проверьте лимиты.")
        else:
            lines.append(f"До указанного времени осталось {duration(at-now)}.")
    else:
        if event["day"]:
            lines.append(f"Дата у автора — {event['day']}.")
        lines.append("Время не указано или неоднозначно. Обратный отсчёт недоступен.")
    lines.append("https://x.com/thsottiaux/status/" + event["post"])
    return "\n".join(lines)


def deliver(state, now, send, save):
    """Checkpoint around each send. Ambiguous deliveries require manual review."""
    failed = False
    for key, event in list(state["events"].items()):
        stamp = datetime.fromisoformat(event["at"] or event["published"])
        if now - stamp > RECENT:
            del state["events"][key]
            continue
        stage = stage_for(event, now)
        if not stage:
            continue
        if stage == event.get("sending"):
            print("Неподтверждённая доставка. Проверьте Telegram и ветку tracker-state.")
            failed = True
            continue
        message = format_message(event, stage, now)
        event["sending"] = stage
        save(state)
        try:
            send(message)
        except Rejected:
            del event["sending"]
            failed = True
        except Uncertain:
            failed = True
        else:
            del event["sending"]
            event["sent"].append(stage)
            if stage == "news" and event["at"] and stamp - now <= LEAD:
                event["sent"].append("soon")  # combine the announcement and late reminder
            print(f"Обработано ({stage})")
        save(state)
    save(state)
    return not failed


class Rejected(Exception):
    """No message accepted by Telegram."""


class Uncertain(Exception):
    """Request may already have reached Telegram."""
