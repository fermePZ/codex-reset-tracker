"""English announcement times. All instants returned to the scheduler are UTC."""
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")
DISPLAY = timezone(timedelta(hours=5))
REGIONS = {"pt": PACIFIC, "et": ZoneInfo("America/New_York"),
           "mt": ZoneInfo("America/Denver"), "ct": ZoneInfo("America/Chicago")}
OFFSETS = dict(pst=-8, pdt=-7, mst=-7, mdt=-6, cst=-6, cdt=-5, est=-5, edt=-4,
               utc=0, gmt=0, z=0, cet=1, cest=2, bst=1, jst=9)
ZONE = r"(?:utc|gmt)\s*[+-]\d{1,2}(?::?\d{2})?|[+-]\d{2}:?\d{2}|" + "|".join(
    [*OFFSETS, *REGIONS])
CLOCK = re.compile(
    r"(?<![\d:])(?:(?P<word>noon|midnight)|(?P<h>\d{1,2})(?::(?P<m>\d{2})(?::(?P<s>\d{2}))?)?"
    r"\s*(?P<ampm>[ap]\.?m\.?)?)(?:\s*(?P<zone>" + ZONE + r"))?(?!\w)", re.I)
NUM = dict(a=1, an=1, one=1, two=2, three=3, four=4, five=5, six=6, seven=7,
           eight=8, nine=9, ten=10, eleven=11, twelve=12, half=0.5)
REL = re.compile(r"\b(?:in|within)(?: the next)?\s*(?:~|about |roughly |approximately |around )?"
                 r"(\d+(?:\.\d+)?|" + "|".join(NUM) +
                 r")\s*(?:an? )?(hours?|hrs?|h|minutes?|mins?|m|days?|d)\b"
                 r"(?:\s*(?:and )?(\d+)\s*(?:minutes?|mins?|m)\b)?", re.I)
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
MONTH = r"(?:" + "|".join(MONTHS) + r")[a-z]*"
DAY = re.compile(
    r"\b(today|tonight|tomorrow|tmrw|yesterday|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b"
    r"|\b(\d{4})-(\d\d)-(\d\d)(?=t|\b)"
    rf"|\b(?:({MONTH})\s+(\d{{1,2}})|(\d{{1,2}})\s+({MONTH}))(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?", re.I)
APPROX = re.compile(r"~|\b(?:about|around|roughly|approx(?:imately)?|ish|expect(?:ed)?|aiming|targeting|hopefully)\b")
DEADLINE = re.compile(r"\b(?:by|before|within|no later than|at the latest)\b")


@dataclass(frozen=True)
class Timing:
    kind: str = "unknown"
    at: datetime | None = None
    day: str = ""


def zone_for(label):
    label = re.sub(r"\s+", "", label or "pt").lower()
    if label in REGIONS:
        return REGIONS[label]
    if label in OFFSETS:
        return timezone(timedelta(hours=OFFSETS[label]))
    m = re.fullmatch(r"(?:utc|gmt)?([+-])(\d{1,2})(?::?(\d{2}))?", label)
    sign, hours, mins = m.groups()
    if int(mins or 0) > 59 or int(hours) > 14:
        raise ValueError
    return timezone((1 if sign == "+" else -1) * timedelta(hours=int(hours), minutes=int(mins or 0)))


def read_day(match, base):
    if not match:
        return base
    name, y, mo, d, month1, d1, d2, month2, year = match.groups()
    if name:
        shifts = dict(today=0, tonight=0, tomorrow=1, tmrw=1, yesterday=-1)
        if name in shifts:
            return base + timedelta(days=shifts[name])
        weekday = "mon tue wed thu fri sat sun".split().index(name[:3])
        return base + timedelta(days=(weekday - base.weekday()) % 7)
    if y:
        return date(int(y), int(mo), int(d))
    month = MONTHS.index((month1 or month2)[:3]) + 1
    return date(int(year or (base.year + (base.month == 12 and month == 1))), month, int(d1 or d2))


def parse_time(text, published):
    try:
        text = re.sub(r"\bPacific(?: time)?\b", "PT", text, flags=re.I)
        text = re.sub(r"\bEastern(?: time)?\b", "ET", text, flags=re.I)
        text = re.sub(r"\((pt|pst|pdt|utc|gmt|et|est|edt)\)", r"\1", text, flags=re.I)
        if re.search(r"\b\d{1,2}/\d{1,2}\b|\b(?:next week|next month)\b", text, re.I):
            return Timing()
        return _parse(text.lower(), published, text)
    except (ValueError, OverflowError):
        return Timing()


def _parse(text, published, original):
    rel = REL.search(text)
    if rel:
        amount, unit, minutes = rel.groups()
        n = NUM[amount] if amount in NUM else float(amount)
        seconds = n * {"d": 86400, "h": 3600, "m": 60}[unit[0]] + int(minutes or 0) * 60
        when = published.astimezone(UTC) + timedelta(seconds=seconds)
        context = text[max(0, rel.start()-30):rel.end()]
    else:
        clocks = [m for m in CLOCK.finditer(text)
                  if m["word"] or m["m"] or m["ampm"] or m["zone"]]
        # A second time in parentheses is usually a conversion of the first.
        if len(clocks) > 1 and text[clocks[-2].end():clocks[-1].start()].strip() == "(":
            clocks.pop()
        clock = clocks[-1] if clocks else None
        dates = list(DAY.finditer(text))
        match = dates[-1] if dates else None
        if clock and len(dates) > 1:
            before = [d for d in dates if d.start() < clock.start()]
            match = before[-1] if before else dates[0]
        tz = zone_for(clock["zone"] if clock else None)
        base = published.astimezone(tz).date()
        day = read_day(match, base)
        if not clock:
            return Timing(day=day.strftime("%d.%m.%Y PT") if match else "")
        if not clock["zone"]:
            suffix = original[clock.end():].lstrip(" (")
            if re.match(r"[A-Z]{2,5}\b", suffix) or re.match(r"(?:ist|aest|aedt|kst|hkt|msk|bst)\b", suffix.lower()):
                return Timing()
        if re.search(r"\bbetween\b|\bfrom\s+\d.*\bto\b|\d\s*[-–]\s*\d", text.replace(match[0], "") if match else text):
            return Timing()
        if len(clocks) > 1 and re.fullmatch(r"\s*(?:to|or|[-–])\s*", text[clocks[-2].end():clock.start()]):
            return Timing()
        hour = int(clock["h"] or (12 if clock["word"] == "noon" else 0))
        if clock["ampm"]:
            if not 1 <= hour <= 12:
                return Timing()
            hour = hour % 12 + 12 * clock["ampm"].startswith("p")
        elif not clock["word"] and not clock["m"] and 1 <= hour <= 12:
            return Timing()  # "4 PT" has no AM/PM
        local = datetime.combine(day, time(hour, int(clock["m"] or 0), int(clock["s"] or 0)), tz)
        if local.utcoffset() != local.replace(fold=1).utcoffset():
            return Timing()  # DST gap or duplicated local time
        when = local.astimezone(UTC)
        context = text[max(0, clock.start()-55):clock.end()+16]
    kind = "deadline" if DEADLINE.search(context) else "approx" if APPROX.search(context) else "exact"
    return Timing(kind, when)
