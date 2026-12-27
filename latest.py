"""Maintain the latest announcement independently of reminder delivery and the seen set."""
import re
from datetime import datetime, timedelta

from announcements import Post, announcements

CHANGE = re.compile(
    r"\b(?:delay(?:ed|ing|s)?|postpon\w*|reschedul\w*|push(?:ed)? back|pushing back|"
    r"mov(?:ed|ing)|slipp(?:ed|ing)|stuck|running late|taking longer|"
    r"won't (?:land|happen)|behind schedule|rolled out|finished|complete[ds]?|"
    r"went through|going out|done|landed|extended|held up|on hold)\b", re.I)
OTHER = re.compile(
    r"\b(?:password|device|factory|cache|browser|git|api key|settings?|context window|"
    r"image generation|sora|server|billing cycle|streak|timer|reset button|how to)\b|/status", re.I)


def relevant(post):
    text = " ".join((post.original or post.text).split())
    if announcements(Post(post.id, post.published, text)):
        return True
    # Delays can contain negation ("won't land on time") and no replacement time.
    # This additional rule must never schedule a reset or generate a notification.
    return (not text.endswith("?") and not OTHER.search(text)
            and bool(re.search(r"\b(?:resets?|resetting)\b", text, re.I) and CHANGE.search(text)))


def update_latest(state, posts, now):
    current = state.get("latest")
    best = max((p for p in posts or () if p.published <= now and relevant(p)),
               key=lambda p: (p.published, int(p.id)), default=None)
    if not best:
        return
    original = best.original or best.text
    if current:
        old = datetime.fromisoformat(current["published"]), int(current["post"])
        if (best.published, int(best.id)) < old:
            return
        if best.id == current["post"] and (original == current["original"] or
                current["original"].startswith(original.rstrip("…."))):
            return
    state["latest"] = {"post": best.id, "published": best.published.isoformat(),
                       "original": original, "translation": None}


def translation_due(state, now):
    item = state.get("latest")
    if not item or item.get("translation"):
        return False
    last = item.get("attempted")
    return not last or now - datetime.fromisoformat(last) >= timedelta(hours=1)
