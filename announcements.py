"""Keep title-based alert detection separate from the author's full RSS text."""
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit
from xml.etree import ElementTree

from timing import Timing, parse_time


@dataclass(frozen=True)
class Post:
    id: str
    published: datetime
    text: str
    original: str = ""


class AuthorText(HTMLParser):
    """Nitter appends quotes, cards and media after the author's paragraphs."""
    def __init__(self):
        super().__init__()
        self.parts = []
        self.stopped = False
        self.in_paragraph = False

    def handle_starttag(self, tag, attrs):
        if tag in {"blockquote", "hr", "footer", "script", "style", "figure", "aside"}:
            self.stopped = True
        elif tag == "p":
            self.in_paragraph = True
        elif tag == "br" and self.in_paragraph:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "p" and not self.stopped:
            self.parts.append("\n\n")
            self.in_paragraph = False

    def handle_data(self, data):
        if self.in_paragraph and not self.stopped:
            self.parts.append(data)


def original_text(item, title):
    body = item.findtext("{*}encoded") or item.findtext("description") or ""
    parser = AuthorText()
    try:
        parser.feed(re.sub(r"(<br\s*/?>)\r?\n", r"\1", body, flags=re.I))
        parser.close()
    except ValueError:
        return title
    text = "".join(parser.parts).strip()
    text = re.sub(r"^(?:R to @\w+|Pinned):\s*", "", text, flags=re.I)
    if not text or (title.startswith(" ".join(text.split())) and len(title) > len(text)):
        return title
    return text


@dataclass(frozen=True)
class Reset:
    plans: str
    timing: Timing
    done: bool


def read_feed(data):
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        raise ValueError("Unexpected XML declarations")
    root = ElementTree.fromstring(data)
    posts = {}
    for item in root.findall("./channel/item"):
        title = " ".join((item.findtext("title") or "").split())
        author = (item.findtext("{*}creator") or "").strip().lower().lstrip("@")
        if not title or (author and author != "thsottiaux") or re.match(r"^(RT|Reposted)\b", title, re.I):
            continue
        try:
            path = urlsplit(item.findtext("link") or "").path
            match = re.fullmatch(r"/thsottiaux/status/(\d{1,22})/?", path, re.I)
            published = parsedate_to_datetime(item.findtext("pubDate") or "")
            if not match or not published.tzinfo:
                continue
            title = re.sub(r"^(?:R to @\w+|Pinned):\s*", "", title, flags=re.I)
            posts[match[1]] = Post(match[1], published.astimezone(UTC), title, original_text(item, title))
        except (ValueError, TypeError, OverflowError):
            continue
    if not posts:
        raise ValueError("No valid items")
    return sorted(posts.values(), key=lambda p: p.published)


PLANS = ("Plus", "Pro", "Free", "Go", "Team", "Business", "Enterprise", "Edu", "Teachers")
PLAN = re.compile(r"\b(" + "|".join(PLANS) + r")\b", re.I)
RESET = re.compile(r"\b(?:resets?|resetting|refresh(?:ed|ing|es)?|replenish(?:ed|ing)?|refill(?:ed|ing)?)\b")
IGNORE = re.compile(
    r"\b(?:password|cache|device|factory|conversation|context window|timer|settings?|git|server|"
    r"browser|page|api key|counter|streak|billing cycle|daily reset time|every \d+ hours?|"
    r"how to|when (?:will|do|does|your|limits)|check when|see when|/status|wish|maybe|"
    r"no (?:more |another |codex |plus |pro |limit )*resets?|not (?:going to )?reset(?:ting)?|"
    r"won't|isn't|cancelled|canceled|rumor|if we|should we|can we|no plans to|not planning|"
    r"not (?:a |another )?reset|doesn't reset|don't reset|reset (?:button|command|indicator))\b")
DONE = re.compile(r"\b(?:landed|already|done|completed|finished|just reset|(?:have|has|we've) reset|"
                  r"limits (?:were|are now) reset|went live|rolled out|propagated)\b")
NEXT = re.compile(r"\b(?:another|next|tomorrow|tmrw|will|lands?|landing|scheduled|upcoming|coming)\b")


def plans_for(text):
    if re.search(r"\b(?:all (?:plans|tiers|users)|everyone|everybody|across the board)\b", text):
        return "все тарифы"
    found = {m[0].lower() for m in PLAN.finditer(text)
             if not (m[0] == "go" and re.match(r"\s+(?:live|out|to|ahead|back)", text[m.end():]))}
    return ", ".join(p for p in PLANS if p.lower() in found) or "не указан"


def announcements(post):
    text = re.sub(r"https?://\S+", "", post.text.lower().replace("’", "'")).strip()
    if not RESET.search(text) or IGNORE.search(text) or text.endswith("?"):
        return []
    if not re.search(r"\b(?:codex|limits?|quotas?|usage|credits?|tokens?|all (?:plans|tiers|users)|everyone|everybody)\b", text) and not PLAN.search(text):
        # Tibo also posts short standalone updates such as "Second reset landing tomorrow".
        if not re.search(r"\breset (?:is )?(?:lands?|landing|landed|by|at|in|today|tomorrow|coming|done)\b", text):
            return []
    if re.search(r"\b(?:chatgpt only|api only|image generation|images?|video|sora|deep research)\b", text) and "codex" not in text:
        return []
    parts = re.split(r"(?:[.;]\s+|,\s*|\s+(?:and|but|while)\s+)(?=(?:" +
                     "|".join(p.lower() for p in PLANS) + r")\b)", text)
    if len(parts) < 2 or not all(PLAN.search(p) and parse_time(p, post.published).at for p in parts):
        parts = [text]
    results = []
    for part in parts:
        completed = list(DONE.finditer(part))
        future = NEXT.search(part, completed[-1].end()) if completed else None
        focus = part[future.start():] if future else part
        timing = parse_time(focus, post.published)
        done = bool(completed and not future and not (timing.at and timing.at > post.published))
        results.append(Reset(plans_for(part), Timing() if done else timing, done))
    return results
