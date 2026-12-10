"""Shared helpers for the HoopsMatic Leagues build and the daily source fetch."""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import unicodedata

SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


def norm_name(name: str) -> str:
    """Match key for a person's name: no accents, lowercase, no dots/apostrophes,
    hyphens as spaces, no Jr./II-style suffix."""
    s = unicodedata.normalize("NFKD", str(name or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = s.replace("’", "").replace("'", "").replace(".", " ").replace("-", " ").replace(",", " ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    words = [w for w in s.split() if w not in SUFFIXES]
    return " ".join(words)


def slugify(text: str) -> str:
    s = unicodedata.normalize("NFKD", str(text or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = s.replace("'", "").replace("’", "").replace(".", "")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "x"


def birth_from_ages(ages: str, today: str) -> str | None:
    """'31-126' on build date 'today' -> ISO birth date: the last birthday was
    126 days ago and he turned 31 on it."""
    m = re.fullmatch(r"(\d+)-(\d+)", str(ages or ""))
    if not m:
        return None
    years, days = int(m.group(1)), int(m.group(2))
    last_bday = dt.date.fromisoformat(today) - dt.timedelta(days=days)
    try:
        return last_bday.replace(year=last_bday.year - years).isoformat()
    except ValueError:  # Feb 29
        return last_bday.replace(year=last_bday.year - years, day=28).isoformat()


def parse_us_date(s: str) -> str | None:
    """'10/4/1963' or '1963-10-04' -> ISO."""
    s = str(s or "").strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        try:
            return dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2))).isoformat()
        except ValueError:
            return None
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return m.group(0)
    return None


def days_apart(a: str | None, b: str | None) -> int | None:
    if not a or not b:
        return None
    return abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days)


def esc(v) -> str:
    """Escape any value for HTML text or a double-quoted attribute."""
    return html.escape("" if v is None else str(v), quote=True)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj, pretty=False) -> bool:
    """Write only when the content changes. Returns True when written."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    if pretty:
        text = json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    else:
        text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return False
    except OSError:
        pass
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return True
