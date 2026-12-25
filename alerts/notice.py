"""Turns GWP's hand-typed notices into a short, readable email."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from itertools import product

TBILISI = timezone(timedelta(hours=4))
MONTHS = "იან თებ მარ აპრ მაი ივნ ივლ აგვ სექ ოქტ ნოე დეკ".split()

CUT, DELAYED, RESTORED = "cut", "delayed", "restored"

_WHEN = r"(?:(\d{1,2})[/.](\d{1,2})(?:[/.](\d{4}))?\s+)?(\d{1,2}):(\d{2})"
_FROM = re.compile(rf"(?<![\d/.]){_WHEN}\s*-?\s*დან")
_UNTIL = re.compile(rf"(?<![\d/.]){_WHEN}\s*(?:-\s*)?(?:სა*თამდე|მდე)")


@dataclass
class Notice:
    kind: str
    start: datetime | None
    end: datetime | None
    reason: str


def _text(outage: dict) -> str:
    return outage.get("emailText") or outage.get("address") or ""


def _kind(text: str) -> str:
    if "აღდგენილია" in text:
        return RESTORED
    return DELAYED if "გადაიწია" in text else CUT


def _candidates(match: re.Match | None, now: datetime) -> list[datetime]:
    """GWP writes both month/day and day/month, so return every valid reading."""
    if not match:
        return []
    first, second, year, hour, minute = match.groups()
    extra_day = timedelta(days=int(hour) == 24)
    clock = {"hour": int(hour) % 24, "minute": int(minute)}
    try:
        if not first:
            today = now.replace(**clock, second=0, microsecond=0) + extra_day
            return [today if today >= now else today + timedelta(days=1)]
        years = [int(year)] if year else [now.year - 1, now.year, now.year + 1]
    except ValueError:
        return []
    found = []
    for y, (month, day) in product(years, {(first, second), (second, first)}):
        try:
            found.append(datetime(y, int(month), int(day), **clock, tzinfo=TBILISI) + extra_day)
        except ValueError:
            pass
    return found


def read(outage: dict, now: datetime) -> Notice:
    text = _text(outage)
    starts = _candidates(_FROM.search(text), now)
    ends = _candidates(_UNTIL.search(text), now)

    def distance(moment: datetime) -> timedelta:
        return abs(moment - now)

    pairs = [(s, e) for s, e in product(starts, ends) if timedelta(0) < e - s <= timedelta(days=5)]
    if pairs:
        start, end = min(pairs, key=lambda pair: distance(pair[0]))
    else:
        start = min(starts, key=distance, default=None)
        end = min(ends, key=distance, default=None)
        if start and end:
            start = None
    return Notice(_kind(text), start, end, _reason(text, outage.get("type") or ""))


def _reason(text: str, type_: str) -> str:
    # The type field is often wrong: some burst pipes are marked as planned work.
    if re.search(r"ელ\.?\s*ენერგი|ელექტროენერგი", text):
        return "ელექტროენერგიის გათიშვა"
    if "დაზიანებ" in text:
        return "ქსელის დაზიანება"
    return "გეგმიური სამუშაოები" if type_ == "გეგმიური" else ""


def fingerprint(outage: dict) -> str:
    """Changes when an outage's times or state change, not when wording does."""
    text = _text(outage)
    times = ["/".join(p or "" for p in m.groups()) for r in (_FROM, _UNTIL) for m in r.finditer(text)]
    return "|".join([_kind(text), *times])


def is_over(notice: Notice, now: datetime) -> bool:
    return notice.end is not None and notice.end < now


def _day(moment: datetime) -> str:
    return f"{moment.day} {MONTHS[moment.month - 1]}"


def _time(moment: datetime) -> str:
    return f"{_day(moment)}, {moment:%H:%M}"


def _range(start: datetime, end: datetime) -> str:
    return f"{_time(start)}–{end:%H:%M}" if start.date() == end.date() else f"{_time(start)} – {_time(end)}"


def _headline(notice: Notice) -> str:
    start, end = notice.start, notice.end
    if notice.kind == RESTORED:
        return f"წყალი აღდგება {_time(end)}-მდე" if end else "წყალი ეტაპობრივად აღდგება"
    if notice.kind == DELAYED:
        return f"აღდგენა გადაიდო, {_time(end)}-მდე" if end else "წყლის აღდგენა გადაიდო"
    if start and end:
        return f"წყალი არ იქნება {_range(start, end)}"
    if end:
        return f"წყალი არ იქნება {_time(end)}-მდე"
    if start:
        return f"წყალი არ იქნება {_time(start)}-დან"
    return "წყალი გათიშულია"


def _duration(notice: Notice) -> str:
    if notice.kind != CUT or not (notice.start and notice.end):
        return ""
    hours = round((notice.end - notice.start).total_seconds() / 3600, 1)
    return f"{hours:g} საათი"


def compose(outage: dict, notice: Notice, city: str, streets: list[str]) -> tuple[str, str]:
    place = ", ".join(streets) or (outage.get("district") or "").strip() or city
    headline = _headline(notice)

    facts = [("ხანგრძლივობა", _duration(notice)), ("მიზეზი", notice.reason)]
    if notice.kind == CUT and not notice.end:
        facts.insert(0, ("დასრულების დრო", "GWP-ს ჯერ არ მიუთითებია"))
    facts.append(("რაიონი", ", ".join(filter(None, [(outage.get("district") or "").strip(), city]))))

    lines = [place, headline, ""]
    lines += [f"{label}: {value}" for label, value in facts if value]
    official = "\n".join(filter(None, (" ".join(line.split()) for line in _text(outage).splitlines())))
    if official:
        lines += ["", "GWP-ის სრული ტექსტი:", official]
    lines += ["", "https://www.gwp.ge/ka/news/nonscheduled-works"]
    return f"{place}: {headline}", "\n".join(lines)
