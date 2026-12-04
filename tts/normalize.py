#!/usr/bin/env python3
"""Text normalization for Newsy TTS: turn a written news script into speakable text.

Follows broadcast-writing conventions (AP/NPR/BBC): symbols spelled out ("dollars",
"percent"), numbers written the way an anchor says them, no dotted abbreviations
(a stray "." makes Kokoro insert a sentence pause in the middle of "p.m."), ranges
as "to", times as "seven p m", and so on.

normalize(text) returns text that may contain phoneme markers: PH_OPEN + ipa + PH_CLOSE.
Those are consumed by synthesize.py (split_phoneme_segments) and never reach espeak.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from num2words import num2words

PH_OPEN = "\ue000"
PH_CLOSE = "\ue001"
LEXICON_PATH = Path(__file__).with_name("lexicon.json")

# ---------------------------------------------------------------- letters / IPA
LETTER_IPA = {
    "A": "ˈeɪ", "B": "bˈiː", "C": "sˈiː", "D": "dˈiː", "E": "ˈiː", "F": "ˈɛf",
    "G": "dʒˈiː", "H": "ˈeɪtʃ", "I": "ˈaɪ", "J": "dʒˈeɪ", "K": "kˈeɪ", "L": "ˈɛl",
    "M": "ˈɛm", "N": "ˈɛn", "O": "ˈoʊ", "P": "pˈiː", "Q": "kjˈuː", "R": "ˈɑːɹ",
    "S": "ˈɛs", "T": "tˈiː", "U": "jˈuː", "V": "vˈiː", "W": "dˈʌbəljˌuː",
    "X": "ˈɛks", "Y": "wˈaɪ", "Z": "zˈiː",
}
PM_IPA = "pˌiːˈɛm"
AM_IPA = "ˌeɪˈɛm"


def ph(ipa: str) -> str:
    return f"{PH_OPEN}{ipa}{PH_CLOSE}"


def spell_letters(token: str) -> str:
    """Letter names run together smoothly: secondary stress on all but the last."""
    letters = [c for c in token.upper() if c in LETTER_IPA]
    out = []
    for i, c in enumerate(letters):
        s = LETTER_IPA[c]
        if i < len(letters) - 1:
            s = s.replace("ˈ", "ˌ")
        out.append(s)
    return ph("".join(out))


# ---------------------------------------------------------------- lexicon
_LEX: dict | None = None


def load_lexicon() -> dict:
    global _LEX
    if _LEX is None:
        try:
            raw = json.loads(LEXICON_PATH.read_text(encoding="utf-8"))
        except Exception:
            raw = {}
        _LEX = {
            "phonemes": {k: v for k, v in raw.get("phonemes", {}).items() if not k.startswith("_")},
            "respell": {k: v for k, v in raw.get("respell", {}).items() if not k.startswith("_")},
            "acronym_words": {w.upper() for w in raw.get("acronym_words", [])},
            "acronym_letters": {w.upper() for w in raw.get("acronym_letters", [])},
        }
    return _LEX


# ---------------------------------------------------------------- number words
def _clean_words(s: str) -> str:
    s = s.replace(",", "").replace(" and ", " ")
    return re.sub(r"\s+", " ", s).strip()


def int_words(n: int) -> str:
    if n < 0:
        return "minus " + int_words(-n)
    return _clean_words(num2words(n, lang="en"))


def digits_words(s: str) -> str:
    names = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
    return " ".join(names[int(c)] for c in s if c.isdigit())


def num_words(s: str) -> str:
    """'2,315.40' -> 'two thousand three hundred fifteen point four zero'."""
    s = s.replace(",", "")
    neg = s.startswith("-")
    s = s.lstrip("+-")
    if "." in s:
        whole, frac = s.split(".", 1)
        w = int_words(int(whole or "0")) + " point " + digits_words(frac)
    else:
        w = int_words(int(s))
    return ("minus " if neg else "") + w


def ordinal_words(n: int) -> str:
    return _clean_words(num2words(n, lang="en", to="ordinal"))


def year_words(n: int) -> str:
    if n % 1000 == 0:
        return int_words(n)
    if 2000 <= n <= 2009:
        return "two thousand " + int_words(n - 2000)
    return _clean_words(num2words(n, lang="en", to="year"))


def hour_words(h: int) -> str:
    return int_words(h)


def minute_words(m: int) -> str:
    if m == 0:
        return ""
    if m < 10:
        return "oh " + int_words(m)
    return int_words(m)


# ---------------------------------------------------------------- tables
MONTHS = {
    "jan": "January", "feb": "February", "mar": "March", "apr": "April", "may": "May",
    "jun": "June", "jul": "July", "aug": "August", "sep": "September", "sept": "September",
    "oct": "October", "nov": "November", "dec": "December",
    "january": "January", "february": "February", "march": "March", "april": "April",
    "june": "June", "july": "July", "august": "August", "september": "September",
    "october": "October", "november": "November", "december": "December",
}
MONTH_NUM = {n: i + 1 for i, n in enumerate(
    ["January", "February", "March", "April", "May", "June", "July", "August",
     "September", "October", "November", "December"])}
MONTH_RE = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"

DAYS = {"mon": "Monday", "tue": "Tuesday", "tues": "Tuesday", "wed": "Wednesday",
        "thu": "Thursday", "thur": "Thursday", "thurs": "Thursday", "fri": "Friday",
        "sat": "Saturday", "sun": "Sunday"}

TIME_ZONES = {
    "AKST": "Alaska Standard Time", "AKDT": "Alaska Daylight Time",
    "HST": "Hawaii Standard Time", "PST": "Pacific Standard Time", "PDT": "Pacific Daylight Time",
    "MST": "Mountain Standard Time", "MDT": "Mountain Daylight Time",
    "CST": "Central Standard Time", "CDT": "Central Daylight Time",
    "EST": "Eastern Standard Time", "EDT": "Eastern Daylight Time",
    "AST": "Atlantic Standard Time", "ADT": "Atlantic Daylight Time",
    "GMT": "Greenwich Mean Time", "BST": "British Summer Time", "CET": "Central European Time",
    "ET": "Eastern time", "PT": "Pacific time", "CT": "Central time", "MT": "Mountain time",
    "AKT": "Alaska time",
}
ZONE_RE = r"(?:AKST|AKDT|AKT|HST|PST|PDT|MST|MDT|CST|CDT|EST|EDT|AST|ADT|GMT|BST|CET|ET|PT|CT|MT)"

TITLES = {
    "Dr": "Doctor", "Mr": "Mister", "Mrs": "Missus", "Ms": "Miz", "Jr": "Junior", "Sr": "Senior",
    "Prof": "Professor", "Sen": "Senator", "Rep": "Representative", "Gov": "Governor",
    "Lt": "Lieutenant", "Gen": "General", "Col": "Colonel", "Capt": "Captain", "Sgt": "Sergeant",
    "Cmdr": "Commander", "Adm": "Admiral", "Rev": "Reverend", "Pres": "President",
    "Supt": "Superintendent", "Asst": "Assistant", "Dept": "Department", "Univ": "University",
    "Corp": "Corporation", "Inc": "Incorporated", "Ltd": "Limited", "Co": "Company",
    "Mt": "Mount", "Ft": "Fort", "Ave": "Avenue", "Blvd": "Boulevard", "Rd": "Road",
    "Hwy": "Highway", "Ln": "Lane", "Pkwy": "Parkway", "Bros": "Brothers", "Assn": "Association",
    "vs": "versus", "Vs": "versus", "approx": "approximately", "Approx": "approximately",
    "est": "estimated", "govt": "government", "Govt": "Government", "Fla": "Florida",
    "Calif": "California", "Tenn": "Tennessee", "Mass": "Massachusetts",
}
TITLE_RE = re.compile(r"\b(" + "|".join(sorted(TITLES, key=len, reverse=True)) + r")\.")

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts",
    "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota",
    "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island",
    "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming", "DC": "D C",
}

UNITS = {
    "mph": ("mile per hour", "miles per hour"), "kph": ("kilometer per hour", "kilometers per hour"),
    "km/h": ("kilometer per hour", "kilometers per hour"), "km": ("kilometer", "kilometers"),
    "mi": ("mile", "miles"), "kg": ("kilogram", "kilograms"), "lb": ("pound", "pounds"),
    "lbs": ("pound", "pounds"), "oz": ("ounce", "ounces"), "ft": ("foot", "feet"),
    "mm": ("millimeter", "millimeters"), "cm": ("centimeter", "centimeters"),
    "GB": ("gigabyte", "gigabytes"), "MB": ("megabyte", "megabytes"), "TB": ("terabyte", "terabytes"),
    "KB": ("kilobyte", "kilobytes"), "GHz": ("gigahertz", "gigahertz"), "MHz": ("megahertz", "megahertz"),
    "kWh": ("kilowatt hour", "kilowatt hours"), "MW": ("megawatt", "megawatts"),
    "GW": ("gigawatt", "gigawatts"), "kW": ("kilowatt", "kilowatts"), "bbl": ("barrel", "barrels"),
    "psi": ("p s i", "p s i"), "mpg": ("miles per gallon", "miles per gallon"),
    "hp": ("horsepower", "horsepower"), "sq ft": ("square foot", "square feet"),
    "g": ("gram", "grams"), "ml": ("milliliter", "milliliters"), "mg": ("milligram", "milligrams"),
}
UNIT_RE = re.compile(
    r"(?<![\w.])(-?\d[\d,]*(?:\.\d+)?)\s?(" + "|".join(re.escape(u) for u in sorted(UNITS, key=len, reverse=True)) + r")\b(?!\.\w)"
)

SCALES = {"k": "thousand", "m": "million", "mm": "million", "b": "billion", "bn": "billion",
          "t": "trillion", "tn": "trillion", "thousand": "thousand", "million": "million",
          "billion": "billion", "trillion": "trillion"}
CURRENCY = {"$": ("dollar", "dollars", "cent", "cents"), "£": ("pound", "pounds", "penny", "pence"),
            "€": ("euro", "euros", "cent", "cents"), "¥": ("yen", "yen", "sen", "sen")}

ROMAN_PREFIX = {
    # name -> style: "the" (the second), "card" (cardinal)
    "world war": "card", "super bowl": "card", "henry": "the", "louis": "the", "george": "the",
    "elizabeth": "the", "pope": "the", "king": "the", "queen": "the", "charles": "the",
    "richard": "the", "edward": "the", "william": "the", "james": "the", "john paul": "the",
    "apollo": "card", "rocky": "card", "chapter": "card", "act": "card", "part": "card",
    "volume": "card", "title": "card", "phase": "card", "stage": "card", "class": "card",
    "type": "card", "section": "card", "article": "card", "amendment": "card", "round": "card",
    "wrestlemania": "card", "tier": "card", "level": "card", "group": "card", "category": "card", "unit": "card", "zone": "card", "region": "card", "district": "card", "ward": "card", "tranche": "card", "series": "card", "grade": "card", "division": "card", "step": "card", "rule": "card", "exhibit": "card", "final fantasy": "card", "game": "card", "season": "card",
}
SENTENCE_STARTERS = {"The", "A", "An", "In", "On", "At", "It", "He", "She", "They", "We", "But",
                     "And", "Meanwhile", "Here", "There", "This", "That", "Turning", "Separately",
                     "Earlier", "Later", "For", "As", "After", "Before", "When", "While", "Some",
                     "Many", "Most", "No", "Now", "Next", "Today", "Tonight", "Tomorrow", "According",
                     "Officials", "Police", "That's", "It's", "He's", "She's", "There's", "Our", "Your",
                     "His", "Her", "Their", "If", "So", "Then", "Still", "Also", "However", "Overall"}


def roman_to_int(s: str) -> int | None:
    vals = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    if not s or any(c not in vals for c in s):
        return None
    total = 0
    prev = 0
    for c in reversed(s):
        v = vals[c]
        if v < prev:
            total -= v
        else:
            total += v
            prev = v
    # validate by round trip
    def to_roman(n: int) -> str:
        out = ""
        for val, sym in [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
                         (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]:
            while n >= val:
                out += sym
                n -= val
        return out
    return total if to_roman(total) == s else None


# ---------------------------------------------------------------- helpers
def _needs_period(rest: str) -> bool:
    """After an abbreviation ending in '.', decide whether that dot is also a sentence end."""
    rest_stripped = rest.lstrip(" \t")
    if rest_stripped == "" or rest_stripped.startswith("\n") or rest.startswith("\n"):
        return True
    m = re.match(r"[\"'\u201c(]*([A-Za-z][A-Za-z']*)", rest_stripped)
    if m and rest.startswith((" ", "\t")) and m.group(1) in SENTENCE_STARTERS:
        return True
    return False


def _sub(pattern, repl, text, flags=0):
    return re.sub(pattern, repl, text, flags=flags)


# ---------------------------------------------------------------- stages
def stage_unicode(t: str) -> str:
    t = unicodedata.normalize("NFKC", t)
    t = t.replace("\u2018", "'").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    t = t.replace("\u00a0", " ").replace("\u200b", "").replace("\ufeff", "")
    t = t.replace("\u2212", "-")  # minus sign
    fr = {"½": "1/2", "¼": "1/4", "¾": "3/4", "⅓": "1/3", "⅔": "2/3"}
    for k, v in fr.items():
        t = t.replace(k, " " + v)
    # strip emoji / pictographs / bullets
    t = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F•●▪■►▶◆★☆✓✔]", " ", t)
    t = re.sub(r"https?://\S+|www\.\S+", " ", t)
    t = re.sub(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b", " ", t)  # emails
    return t


def _time_out(h: int, m: int, ampm: str, zone: str | None, trail_period: bool) -> str:
    if m == 0 and h == 12:
        words = "noon" if ampm == "p" else "midnight"
        out = words
    else:
        out = hour_words(h)
        mw = minute_words(m)
        if mw:
            out += " " + mw
        out += " " + ph(PM_IPA if ampm == "p" else AM_IPA)
    if zone:
        out += " " + TIME_ZONES.get(zone, zone)
    if trail_period:
        out += "."
    return out


_NUMW = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"


def stage_times(t: str) -> str:
    # digits: 7 PM, 7:30 p.m., 7pm AKST
    def digits_time(m: re.Match) -> str:
        h = int(m.group(1))
        mi = int(m.group(2) or 0)
        if not (1 <= h <= 12 and 0 <= mi <= 59):
            return m.group(0)
        ampm = m.group(3).lower()
        zone = m.group(4)
        raw = m.group(0)
        dotted = raw.rstrip().endswith(".")
        rest = t[m.end():]
        trail = dotted and not zone and _needs_period(rest)
        return _time_out(h, mi, ampm, zone, trail)

    t = re.sub(
        r"(?<![\w:])(\d{1,2})(?::(\d{2}))?\s*([AaPp])\.?\s?[Mm](?:\.|\b)(?:\s+(" + ZONE_RE + r")\b)?",
        digits_time, t)

    # spelled hour: "two p.m.", "seven PM", "eleven p.m. Alaska"
    def words_time(m: re.Match) -> str:
        hw = m.group(1).lower()
        h = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
             "eleven", "twelve"].index(hw) + 1
        ampm = m.group(2).lower()
        zone = m.group(3)
        raw = m.group(0)
        dotted = raw.rstrip().endswith(".")
        rest = t[m.end():]
        trail = dotted and not zone and _needs_period(rest)
        lead = m.group(1)
        out = _time_out(h, 0, ampm, zone, trail)
        # keep the original (possibly capitalized) hour word, drop noon/midnight rewrite for spelled 12
        if h == 12:
            out = lead + " " + ph(PM_IPA if ampm == "p" else AM_IPA) + (" " + TIME_ZONES.get(zone, zone) if zone else "") + ("." if trail else "")
        else:
            out = out
        return out

    t = re.sub(
        r"\b(" + _NUMW + r")\s+([AaPp])\.\s?[Mm]\.?(?:\s+(" + ZONE_RE + r")\b)?|"
        r"\b(" + _NUMW + r")\s+(PM|AM)\b(?:\s+(" + ZONE_RE + r")\b)?",
        lambda m: words_time(_Fake(m)), t, flags=re.IGNORECASE if False else 0)

    # lone dotted a.m./p.m. or uppercase PM/AM (no number): read as letters, no pause
    t = re.sub(r"\b([ap])\.m\.?(?=\W|$)", lambda m: ph(PM_IPA if m.group(1) == "p" else AM_IPA), t, flags=re.I)
    t = re.sub(r"\bPM\b", ph(PM_IPA), t)
    # Bare time zones after a time expression ("... p m AKST")
    t = re.sub(r"(" + PH_CLOSE + r")\s+(" + ZONE_RE + r")\b", lambda m: m.group(1) + " " + TIME_ZONES[m.group(2)], t)
    # clock times without am/pm
    def hhmm(m: re.Match) -> str:
        h, mi = int(m.group(1)), int(m.group(2))
        if h > 24 or mi > 59:
            return m.group(0)
        if h >= 13:
            return int_words(h) + (" hundred" if mi == 0 else " " + minute_words(mi))
        if mi == 0:
            return hour_words(h) + " o'clock"
        return hour_words(h) + " " + minute_words(mi)
    t = re.sub(r"(?<![\d:.])(\d{1,2}):(\d{2})(?![\d:])", hhmm, t)
    return t


class _Fake:
    """Adapter so words_time can read groups from either alternative of the spelled-time regex."""
    def __init__(self, m: re.Match):
        self._m = m
        if m.group(1):
            self._g = (m.group(1), m.group(2), m.group(3))
        else:
            self._g = (m.group(4), m.group(5)[0], m.group(6))

    def group(self, i: int = 0):
        if i == 0:
            return self._m.group(0)
        return self._g[i - 1]

    def end(self):
        return self._m.end()


def stage_dates(t: str) -> str:
    def month_name(s: str) -> str:
        return MONTHS[s.lower().rstrip(".")]

    # Month D[-D2][, YYYY]  e.g. "Dec. 7", "December 12-15", "Dec 7th, 2026"
    def md(m: re.Match) -> str:
        mon = month_name(m.group(1))
        d1 = int(m.group(2))
        if not 1 <= d1 <= 31:
            return m.group(0)
        out = f"{mon} {ordinal_words(d1)}"
        if m.group(3):
            d2 = int(m.group(3))
            if 1 <= d2 <= 31 and d2 > d1:
                out += f" to {ordinal_words(d2)}"
        if m.group(4):
            out += ", " + year_words(int(m.group(4)))
        return out

    t = re.sub(
        r"\b(" + MONTH_RE + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:\s?(?:-|–|to)\s?(\d{1,2})(?:st|nd|rd|th)?)?(?:,?\s+(\d{4}))?\b(?!:)",
        md, t)
    # Month YYYY
    t = re.sub(r"\b(" + MONTH_RE + r")\.?,?\s+(\d{4})\b",
               lambda m: f"{month_name(m.group(1))} {year_words(int(m.group(2)))}", t)
    # numeric dates M/D[/YY[YY]]
    def numdate(m: re.Match) -> str:
        mo, d = int(m.group(1)), int(m.group(2))
        if not (1 <= mo <= 12 and 1 <= d <= 31):
            return m.group(0)
        name = list(MONTH_NUM)[mo - 1]
        out = f"{name} {ordinal_words(d)}"
        if m.group(3):
            y = int(m.group(3))
            if y < 100:
                y += 2000
            out += ", " + year_words(y)
        return out
    t = re.sub(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?(?![\d/])", numdate, t)
    # Standalone month abbreviations with a period ("Dec.")
    t = re.sub(r"\b(Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.", lambda m: MONTHS[m.group(1).lower()], t)
    # Day abbreviations with a period
    t = re.sub(r"\b(Mon|Tues?|Wed|Thu(?:rs?)?|Fri|Sat|Sun)\.", lambda m: DAYS[m.group(1).lower()], t)
    return t


def _scale_amount(num: str, scale: str | None) -> str:
    w = num_words(num)
    if scale:
        w += " " + SCALES[scale.lower()]
    return w


def stage_money(t: str) -> str:
    # ranges: "$10-12 million" -> "$10 million to $12 million"; "$5-$7" -> "$5 to $7"
    def money_range(m: re.Match) -> str:
        sym, a, b, scale = m.group(1), m.group(2), m.group(3), m.group(4) or ""
        sc = (" " + scale) if scale else ""
        return f"{sym}{a}{sc} to {sym}{b}{sc}"
    t = re.sub(r"([$£€¥])(\d[\d,]*(?:\.\d+)?)\s?[-–]\s?[$£€¥]?(\d[\d,]*(?:\.\d+)?)(?:\s?(thousand|million|billion|trillion|[KMBT]))?\b",
               money_range, t)
    def money(m: re.Match) -> str:
        sym, num, scale = m.group(1), m.group(2), m.group(3)
        one, many, c1, cm = CURRENCY[sym]
        n = num.replace(",", "")
        if scale:
            before = t[:m.start()].rstrip().lower()
            compound = bool(re.search(r"\b(a|an|the|its|their|his|her|another)$", before)) and re.match(r"\s+[a-z]", t[m.end():]) is not None
            return f"{_scale_amount(n, scale)} {one if compound else many}"
        if "." in n:
            whole, frac = n.split(".", 1)
            if len(frac) <= 2:
                frac = (frac + "00")[:2]
                dollars, cents = int(whole or 0), int(frac)
                parts = []
                if dollars or not cents:
                    parts.append(f"{int_words(dollars)} {one if dollars == 1 else many}")
                if cents:
                    parts.append(f"{int_words(cents)} {c1 if cents == 1 else cm}")
                return " and ".join(parts)
            return f"{num_words(n)} {many}"
        v = int(n)
        return f"{int_words(v)} {one if v == 1 else many}"

    t = re.sub(
        r"([$£€¥])\s?(\d[\d,]*(?:\.\d+)?)(?:\s?(thousand|million|billion|trillion|bn|tn|mm|[KMBTkmbt]))?(?![\w])",
        lambda m: money(m), t)
    # trailing scale without symbol: "4.3B", "250M" (uppercase only)
    t = re.sub(r"(?<![\w.$])(\d[\d,]*(?:\.\d+)?)\s?(B|M|T|bn|tn)\b(?!\.\w)",
               lambda m: _scale_amount(m.group(1), m.group(2)), t)
    # "4.3 billion" etc.
    t = re.sub(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s(thousand|million|billion|trillion)\b",
               lambda m: _scale_amount(m.group(1), m.group(2)), t)
    # codes "USD 5" "5 USD" are rare; leave.
    return t


def stage_percent(t: str) -> str:
    # ranges first: "10-12%" -> "10 to 12%"
    t = re.sub(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s?[-–]\s?(\d[\d,]*(?:\.\d+)?)\s?(%|percent\b)",
               lambda m: f"{m.group(1)} to {m.group(2)}{m.group(3) if m.group(3) == '%' else ' percent'}", t)
    def pct(m: re.Match) -> str:
        sign = {"-": "minus ", "+": "plus ", "": ""}[m.group(1) or ""]
        before = t[:m.start()].rstrip().lower()
        if sign and re.search(r"\b(down|up|off|fell|rose|gained|lost|dropped|jumped|climbed|slipped|lower|higher|slid|sank|surged|tumbled|added|shed)$", before):
            sign = ""
        return f"{sign}{num_words(m.group(2))} percent"
    t = re.sub(r"(?<![\w.])([+-]?)(\d[\d,]*(?:\.\d+)?)\s?%", pct, t)
    t = re.sub(r"\bper cent\b", "percent", t)
    return t


def stage_units(t: str) -> str:
    def unit(m: re.Match) -> str:
        num, u = m.group(1), m.group(2)
        one, many = UNITS[u]
        try:
            is_one = float(num.replace(",", "")) == 1.0
        except ValueError:
            is_one = False
        return f"{num_words(num)} {one if is_one else many}"
    t = UNIT_RE.sub(unit, t)
    # temperatures
    def deg(m: re.Match) -> str:
        scale = {"F": " Fahrenheit", "C": " Celsius", "": ""}[m.group(2) or ""]
        return f"{num_words(m.group(1))} degrees{scale}"
    t = re.sub(r"(?<![\w.])(-?\d+(?:\.\d+)?)\s?°\s?([FC])?", deg, t)
    t = t.replace("°", " degrees ")
    return t


def stage_fractions(t: str) -> str:
    fr = {"1/2": "one half", "1/4": "one quarter", "3/4": "three quarters", "1/3": "one third",
          "2/3": "two thirds"}
    def frac(m: re.Match) -> str:
        before = t[:m.start()].rstrip().lower()
        if re.search(r"\b(on|by|until|before|after|since|from|through|thru|dated|date)$", before):
            return m.group(0)  # looks like a date; stage_dates handles it
        return fr[m.group(1)]
    t = re.sub(r"(?<![\d/])(1/2|1/4|3/4|1/3|2/3)(?![\d/])", frac, t)
    t = re.sub(r"\b24/7\b", "twenty-four seven", t)
    t = re.sub(r"\bN/A\b", "not available", t)
    t = re.sub(r"\band/or\b", "and or", t, flags=re.I)
    return t


def stage_abbrev(t: str) -> str:
    # dotted initialisms: U.S., U.K., E.U., D.C., U.S.A. ...
    def initialism(m: re.Match) -> str:
        letters = re.sub(r"[^A-Za-z]", "", m.group(0))
        rest = t_ref[0][m.end():] if False else ""
        return spell_letters(letters)
    out, pos = [], 0
    for m in re.finditer(r"\b(?:[A-Z]\.){2,}", t):
        out.append(t[pos:m.start()])
        letters = re.sub(r"[^A-Za-z]", "", m.group(0))
        piece = spell_letters(letters)
        if _needs_period(t[m.end():]):
            piece += "."
        out.append(piece)
        pos = m.end()
    out.append(t[pos:])
    t = "".join(out)

    # St. -> Saint or Street
    def st(m: re.Match) -> str:
        rest = t_cur[m.end():] if False else None
        return m.group(0)
    res, pos = [], 0
    for m in re.finditer(r"\bSt\.", t):
        res.append(t[pos:m.start()])
        after = t[m.end():]
        nxt = re.match(r"\s+([A-Z][a-zA-Z']*)", after)
        prev = re.search(r"([A-Za-z0-9']+)\s*$", t[:m.start()])
        if nxt and not (prev and prev.group(1)[:1].isupper() and nxt.group(1) in SENTENCE_STARTERS):
            res.append("Saint")
        else:
            res.append("Street" + ("." if _needs_period(after) else ""))
        pos = m.end()
    res.append(t[pos:])
    t = "".join(res)

    # No. 5 -> Number five ; #5
    t = re.sub(r"\bNo\.\s?(?=\d)", "Number ", t)
    t = re.sub(r"#\s?(?=\d)", "number ", t)
    t = re.sub(r"#(?=[A-Za-z])", "", t)

    # titles and common abbreviations; keep sentence-end period for corporate suffixes
    def title(m: re.Match) -> str:
        word = TITLES[m.group(1)]
        if m.group(1) in {"Inc", "Corp", "Ltd", "Co", "Dept", "Univ", "Assn", "Bros", "approx", "Approx", "est", "govt", "Govt"}:
            if _needs_period(t[m.end():]):
                return word + "."
        return word
    t = TITLE_RE.sub(title, t)

    t = re.sub(r"\be\.g\.,?", "for example,", t)
    t = re.sub(r"\bi\.e\.,?", "that is,", t)
    t = re.sub(r"\betc\.", lambda m: "et cetera" + ("." if _needs_period(t[m.end():]) else ""), t)
    t = re.sub(r"\bvs\b\.?", "versus", t)
    t = re.sub(r"\bQ&A\b", "Q and A", t)
    return t


def stage_states(t: str) -> str:
    # "Juneau, AK" / "Springfield, IL." -> full state name (only right after "City,")
    def state(m: re.Match) -> str:
        return m.group(1) + ", " + STATES[m.group(2)] + (m.group(3) or "")
    t = re.sub(r"\b([A-Z][a-z]+(?: [A-Z][a-z]+)?),\s+(" + "|".join(STATES) + r")\b(?!\.[A-Za-z])(\.?)", state, t)
    return t


def stage_numbers(t: str) -> str:
    # letter+digit codes: F-35, B-52, G7, Q4, COVID-19, 5G, 3D
    lex = load_lexicon()
    def code(m: re.Match) -> str:
        letters, digits = m.group(1), m.group(2)
        if letters.upper() in lex["acronym_words"]:
            lw = letters.title()
        else:
            lw = spell_letters(letters)
        return f"{lw} {int_words(int(digits))}"
    t = re.sub(r"\b([A-Z]{1,5})-?(\d{1,3})\b(?![\d,.]\d)", code, t)
    t = re.sub(r"\b(\d{1,3})([GDK])\b", lambda m: int_words(int(m.group(1))) + " " + spell_letters(m.group(2)), t)
    # phone numbers
    t = re.sub(r"\b(\d{3})[-.](\d{3})[-.](\d{4})\b",
               lambda m: ", ".join(digits_words(g) for g in m.groups()), t)
    # ordinals
    t = re.sub(r"\b(\d{1,3})(?:st|nd|rd|th)\b", lambda m: ordinal_words(int(m.group(1))), t)
    # decades 1990s / '90s
    def decade(m: re.Match) -> str:
        y = int(m.group(1))
        w = year_words(y - y % 10)
        w = w[:-1] + "ies" if w.endswith("y") else w + "s"
        return w
    t = re.sub(r"(?<![\w,.])(1[0-9]{2}0|20[0-9]0)s\b", decade, t)
    t = re.sub(r"'(\d0)s\b", lambda m: (lambda w: w[:-1] + "ies")(int_words(int(m.group(1)))), t)
    # year ranges 2025-26, ranges, scores
    t = re.sub(r"(?<![\w,.])((?:19|20)\d{2})\s?[-–]\s?(\d{2})(?![\d,])",
               lambda m: f"{year_words(int(m.group(1)))} to {int_words(int(m.group(2)))}", t)
    t = re.sub(r"(?<![\w,.-])(\d[\d,]*(?:\.\d+)?)\s?[-–]\s?(\d[\d,]*(?:\.\d+)?)(?![\w-])",
               lambda m: f"{m.group(1)} to {m.group(2)}", t)
    # years: 1000-2099 standing alone
    def year(m: re.Match) -> str:
        return year_words(int(m.group(1)))
    t = re.sub(r"(?<![\w,.$-])(1[0-9]{3}|20[0-9]{2})(?![\d,]|\.\d)", year, t)
    # remaining numbers with optional thousands grouping and decimals, optional minus
    def number(m: re.Match) -> str:
        raw = m.group(0)
        if raw.startswith("-") and m.start() > 0 and t[m.start() - 1].isalnum():
            return m.group(0)
        return num_words(raw)
    t = re.sub(r"(?<![\w.])-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])-?\d+(?:\.\d+)?", number, t)
    return t


def stage_roman(t: str) -> str:
    def roman(m: re.Match) -> str:
        prefix, num = m.group(1), m.group(2)
        val = roman_to_int(num)
        if val is None or val > 3999:
            return m.group(0)
        style = ROMAN_PREFIX.get(prefix.lower())
        if style is None:
            return m.group(0)
        if style == "the":
            return f"{prefix} the {ordinal_words(val)}"
        return f"{prefix} {int_words(val)}"
    keys = "|".join(sorted((re.escape(k).replace("\\ ", r"\s+") for k in ROMAN_PREFIX), key=len, reverse=True))
    t = re.sub(r"\b(" + keys + r")\s+([IVXLCDM]{1,8})\b", roman, t, flags=re.I)
    return t


def stage_acronyms(t: str) -> str:
    lex = load_lexicon()
    words, letters = lex["acronym_words"], lex["acronym_letters"]

    def caps(m: re.Match) -> str:
        tok = m.group(0)
        up = tok.upper()
        if up in words:
            return tok.title()
        if up in letters:
            return spell_letters(tok)
        if len(tok) <= 5:
            return spell_letters(tok)
        return tok.title()  # long all-caps shout: read as a word

    # AT&T, S&P
    t = re.sub(r"\b([A-Z]{1,3})&([A-Z]{1,3})\b", lambda m: spell_letters(m.group(1)) + " and " + spell_letters(m.group(2)), t)
    t = re.sub(r"(?<![\w'-])[A-Z]{2,}(?![\w'-])(?!" + PH_CLOSE + ")", caps, t)
    # lone capital letters used as names ("Vitamin C", "Plan B"): leave to espeak
    return t


def stage_symbols(t: str) -> str:
    t = re.sub(r"\s*&\s*", " and ", t)
    t = re.sub(r"(?<=\d)\s?\+(?=\d)", " plus ", t)
    t = re.sub(r"\s=\s", " equals ", t)
    t = re.sub(r"(?<=\w)@(?=\w)", " at ", t)
    t = t.replace("×", " times ").replace("÷", " divided by ")
    t = re.sub(r"(?<=[A-Za-z])/(?=[A-Za-z])", " slash ", t)
    t = re.sub(r"(?<=\d)/(?=\d)", " slash ", t)
    t = re.sub(r"[*_~^|\\<>{}\[\]]", " ", t) if False else t
    return t


def stage_punctuation(t: str) -> str:
    # dashes -> commas (brief clause pause), keep hyphens inside words for lexicon
    t = re.sub(r"\s*(?:—|–|--)\s*", ", ", t)
    t = re.sub(r"\s+-\s+", ", ", t)
    # ellipsis
    t = re.sub(r"\.{3,}|…", ", ", t)
    # parentheses / brackets -> commas
    t = re.sub(r"\s*[\(\[]\s*", ", ", t)
    t = re.sub(r"\s*[\)\]]\s*", ", ", t)
    # a short quoted phrase that ends a sentence and follows a word with no punctuation
    # (Hegseth "false.") would run into the word before it once the quotes are gone
    t = re.sub(r'([\w' + PH_CLOSE + r'])\s+"([^"]{1,40}[.!?])"', r'\1, "\2"', t)
    # quotes
    t = t.replace('"', "")
    t = re.sub(r"(?<!\w)'|'(?!\w)", "", t)
    # collapse stray punctuation
    t = re.sub(r"\s+([,.;:!?])", r"\1", t)
    t = re.sub(r",\s*,+", ",", t)
    t = re.sub(r",\s*([.!?])", r"\1", t)
    t = re.sub(r"([.!?])\s*,", r"\1", t)
    t = re.sub(r"^\s*,\s*", "", t)
    t = re.sub(r"([;:]),", r"\1", t)
    t = re.sub(r"\.{2,}", ".", t)
    t = re.sub(r"[ \t]+", " ", t)
    return t.strip()


# ---------------------------------------------------------------- lexicon markers
def _suffix_ipa(ipa: str) -> str:
    last = ipa.rstrip("ˈˌː")[-1:]
    if last in "sʃzʒ" or ipa.endswith(("tʃ", "dʒ")):
        return "ɪz"
    if last in "ptkfθ":
        return "s"
    return "z"


def stage_lexicon(t: str) -> str:
    lex = load_lexicon()
    # respell first (plain text), longest keys first
    for key in sorted(lex["respell"], key=len, reverse=True):
        t = re.sub(r"(?<![\w'-])" + re.escape(key) + r"(?![\w-])", lex["respell"][key], t, flags=re.I)
    # phoneme overrides
    keys = sorted(lex["phonemes"], key=len, reverse=True)
    if keys:
        pat = re.compile(r"(?<![\w'-])(" + "|".join(re.escape(k).replace("\\ ", r"\s+") for k in keys) + r")(?:('s|’s|s)(?![\w]))?(?![\w-])", re.I)
        low = {k.lower(): v for k, v in lex["phonemes"].items()}
        def sub(m: re.Match) -> str:
            ipa = low.get(re.sub(r"\s+", " ", m.group(1).lower()))
            if ipa is None:
                return m.group(0)
            if m.group(2):
                ipa += _suffix_ipa(ipa)
            return ph(ipa)
        t = pat.sub(sub, t)
    return t


def stage_cleanup(t: str) -> str:
    # remaining hyphens between letters -> space (espeak reads compounds more evenly)
    t = re.sub(r"(?<=[A-Za-z])-(?=[A-Za-z])", " ", t)
    t = re.sub(r"(?<!\w)-(?=\w)|(?<=\w)-(?!\w)", " ", t)
    # drop remaining odd symbols, keep marker chars
    t = re.sub(r"[^\w\s.,;:!?'\-" + PH_OPEN + PH_CLOSE + r"ˈˌːəɪʊɛɔɑæðŋʃʒθɹɚɐɜɡʤʧ]", " ", t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s+([,.;:!?])", r"\1", t)
    t = re.sub(r",\s*,+", ",", t)
    return t.strip()


def normalize_paragraph(text: str) -> str:
    t = stage_unicode(text)
    t = re.sub(r"[ \t]*\n[ \t]*", " ", t)
    t = stage_times(t)
    t = stage_fractions(t)
    t = stage_dates(t)
    t = stage_money(t)
    t = stage_percent(t)
    t = stage_units(t)
    t = stage_abbrev(t)
    t = stage_states(t)
    t = stage_roman(t)
    t = stage_numbers(t)
    t = stage_symbols(t)
    t = stage_acronyms(t)
    t = stage_lexicon(t)
    t = stage_punctuation(t)
    t = stage_cleanup(t)
    if t and t[-1] not in ".!?":
        t += "."
    return t


def normalize(text: str) -> str:
    """Normalize a whole script; paragraphs (blank-line separated) stay separate."""
    paras = [p for p in re.split(r"\n\s*\n", text.replace("\r\n", "\n")) if p.strip()]
    return "\n\n".join(normalize_paragraph(p) for p in paras)


if __name__ == "__main__":
    import sys
    src = sys.stdin.read() if len(sys.argv) < 2 else " ".join(sys.argv[1:])
    print(normalize(src).replace(PH_OPEN, "⟦").replace(PH_CLOSE, "⟧"))
