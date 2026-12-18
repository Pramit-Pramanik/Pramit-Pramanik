"""Render theme-aware SVGs from the account's public GitHub calendar."""
from argparse import ArgumentParser
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen
import re
import time

SOURCE = "https://github.com/users/Pramit-Pramanik/contributions"
MAX_BYTES = 2_000_000
LIGHT = ("#202832", "#576474", "#176634", "#d8e1e8", "#e5ebf0", "#a8dfb5", "#63c585", "#2b954e", "#136832")
DARK = ("#e6edf3", "#a8b4c0", "#7ee2a8", "#344554", "#263543", "#256341", "#318751", "#48b674", "#7ee2a8")


class CalendarParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cells = {}
        self.tips = {}
        self.reading = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "td" and "ContributionCalendar-day" in a.get("class", "").split() and a.get("data-date"):
            self.cells[a["id"]] = (date.fromisoformat(a["data-date"]), int(a["data-level"]))
        if tag == "tool-tip" and a.get("for", "").startswith("contribution-day-component-"):
            self.reading = a["for"]
            self.tips[self.reading] = ""

    def handle_endtag(self, tag):
        if tag == "tool-tip":
            self.reading = None

    def handle_data(self, text):
        if self.reading is not None:
            self.tips[self.reading] += text


def public_html():
    request = Request(SOURCE, headers={"User-Agent": "Pramit-Pramanik-profile-activity/1.0",
                                       "Cache-Control": "no-cache", "Accept-Language": "en"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=25) as response:
                content = response.read(MAX_BYTES + 1)
            if len(content) > MAX_BYTES:
                raise ValueError("Unexpectedly large calendar response")
            return content.decode("utf-8")
        except (OSError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))


def displayed_days(html, today):
    parser = CalendarParser()
    parser.feed(html)
    if not parser.cells:
        raise ValueError("No contribution cells; keeping the previous chart")
    end = max(day for day, _ in parser.cells.values())
    if not today - timedelta(days=1) <= end <= today + timedelta(days=1):
        raise ValueError(f"Calendar end date {end} is not current")
    months = [date((end.year * 12 + end.month - 12 + i) // 12,
                   (end.month - 12 + i) % 12 + 1, 1) for i in range(12)]
    start = months[0]
    days = {}
    for key, (day, level) in parser.cells.items():
        if not start <= day <= end:
            continue
        m = re.match(r"\s*(No|[0-9,]+) contributions? on ", parser.tips.get(key, ""))
        if not m or level not in range(5) or day in days:
            raise ValueError(f"Malformed or duplicate contribution cell for {day}")
        amount = 0 if m[1] == "No" else int(m[1].replace(",", ""))
        if (level == 0) != (amount == 0):
            raise ValueError(f"Contribution count disagrees with level for {day}")
        days[day] = (level, amount)
    if len(days) != (end - start).days + 1:
        raise ValueError("Calendar is incomplete; keeping the previous chart")
    return months, end, days


def render(months, end, days, narrow, dark):
    fg, muted, accent, rule, *levels = DARK if dark else LIGHT
    cols = 3 if narrow else 6
    width, height = (374, 465) if narrow else (756, 266)
    totals = Counter()
    for day, (level, amount) in days.items():
        totals[day.year, day.month] += amount
    total = sum(totals.values())
    active = sum(amount > 0 for _, amount in days.values())
    def label(x, y, value, size, color, weight=400, anchor="start"):
        return (f'<text x="{x}" y="{y}" font-family="Arial, Helvetica, sans-serif" '
                f'font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="{anchor}">'
                f'{escape(str(value))}</text>')
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">',
           '<title id="title">GitHub contribution activity</title>',
           f'<desc id="desc">{total} contributions across {active} active days, {months[0].isoformat()} through {end.isoformat()}.</desc>',
           label(8, 22, f"{total} contributions · {active} active days", 20, fg, 700),
           label(8, 44, f"{months[0]:%b %Y} to {end:%b %Y}  ·  Updated {end:%d %b %Y}", 13, muted)]
    for i, month in enumerate(months):
        x, y = 8 + 126 * (i % cols), 58 + 99 * (i // cols)
        count = totals[month.year, month.month]
        out.extend([label(x, y + 14, month.strftime("%b"), 17, fg, 700),
                    label(x + 99, y + 13, count, 13, accent if count else muted, 700 if count else 400, "end"),
                    f'<path d="M{x} {y+22}h99" stroke="{rule}"/>'])
        paths = [[] for _ in levels]
        for daynum in range(31):
            day = month + timedelta(days=daynum)
            if day.month != month.month or day not in days:
                break
            k = month.weekday() + daynum
            x1, y1 = x + 14 * (k % 7), y + 30 + 9.7 * (k // 7)
            level, amount = days[day]
            if amount:
                out.append(f'<rect x="{x1}" y="{y1:.1f}" width="10" height="7" rx="2" fill="{levels[level]}"><title>{day.isoformat()}: {amount}</title></rect>')
            else:
                paths[level].append(f'M{x1} {y1:.1f}h10v7h-10z')
        if paths[0]:
            out.append(f'<path d="{" ".join(paths[0])}" fill="{levels[0]}"/>')
    return "\n".join(out + ["</svg>", ""])


def main():
    cli = ArgumentParser()
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--fixture", type=Path, help="Verify against a saved GitHub response")
    cli.add_argument("--as-of", type=date.fromisoformat, help="Override the validation date for a saved response")
    args = cli.parse_args()
    today = args.as_of or datetime.now(timezone.utc).date()
    html = args.fixture.read_text(encoding="utf-8") if args.fixture else public_html()
    months, end, days = displayed_days(html, today)
    args.output.mkdir(parents=True, exist_ok=True)
    for narrow in (False, True):
        for dark in (False, True):
            name = "activity-" + ("small" if narrow else "wide") + ("-dark" if dark else "") + ".svg"
            (args.output / name).write_text(render(months, end, days, narrow, dark), encoding="utf-8")
    print(f"{len(days)} verified days through {end}. Updated all four graphics.")


if __name__ == "__main__":
    main()
