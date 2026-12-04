#!/usr/bin/env python3
"""Drop personal-finance sentences from Newsy items before TTS and publishing.

Reads /workspace/newsy-feed/privacy-terms.txt (live, gitignored). The committed
privacy-terms.example.txt is a public template only.

Logs WARN lines with the item id and the number of removals, never the text.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
TERMS_PATH = Path(os.environ.get("NEWSY_PRIVACY_TERMS", str(ROOT / "privacy-terms.txt")))
EXAMPLE_PATH = ROOT / "privacy-terms.example.txt"
INBOX = ROOT / "inbox"
REJECTED = INBOX / "rejected"
FALLBACK_TITLE = "Newsy update"

# A sentence is "personal" for ticker rules if it talks about the listener's
# account, holdings, watch list, or similar — not general market news.
PERSONAL_FRAME_RE = re.compile(
    r"""
    \b(?:your|my|our)\s+
      (?:portfolio|account|accounts|stocks?|holdings?|positions?|shares|
         watch\s*lists?|watchlists?|trades?|trading)
    | \b(?:the\s+)?(?:MCP|trading|brokerage|Robinhood|Roth)\s+account
    | \b(?:watch\s*list|watchlist|holdings|portfolio)\b
    | \b(?:you|we|I)\s+(?:hold|held|own|owned|bought|sold|watch|watched|deposited)
    | \bin\s+your\s+\w+
    """,
    re.IGNORECASE | re.VERBOSE,
)


@dataclass
class Terms:
    phrases: list[re.Pattern] = field(default_factory=list)
    tickers: list[re.Pattern] = field(default_factory=list)
    figures: list[re.Pattern] = field(default_factory=list)
    accounts: list[re.Pattern] = field(default_factory=list)
    source: Path | None = None


def _word_pattern(phrase: str) -> re.Pattern:
    parts = [re.escape(p) for p in re.split(r"\s+", phrase.strip()) if p]
    body = r"\s+".join(parts)
    # Don't let short all-caps tokens match inside longer words (MCP vs MCPP).
    return re.compile(rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])", re.IGNORECASE)


def _ticker_pattern(sym: str) -> re.Pattern:
    return re.compile(rf"(?<![A-Za-z0-9]){re.escape(sym)}(?![A-Za-z0-9])", re.IGNORECASE)


def _optional_commas(digits: str) -> str:
    """Turn '1047' into r'1,?047' so both 1,047 and 1047 match."""
    digits = re.sub(r"\D", "", digits)
    if len(digits) <= 3:
        return re.escape(digits)
    groups = []
    s = digits
    while len(s) > 3:
        groups.append(s[-3:])
        s = s[:-3]
    groups.append(s)
    groups.reverse()
    return re.escape(groups[0]) + "".join(r",?" + re.escape(g) for g in groups[1:])


def _figure_pattern(fig: str) -> re.Pattern:
    raw = fig.strip()
    is_pct = raw.endswith("%")
    core = raw.replace("$", "").replace("%", "").replace(",", "").strip()
    minus = core.startswith("-")
    core = core.lstrip("+-")
    if "." in core:
        whole, frac = core.split(".", 1)
        number = _optional_commas(whole) + r"\." + re.escape(frac)
    else:
        number = _optional_commas(core) + r"(?:\.00)?"
    if minus:
        sign = r"(?:[-−]|minus\s+)"
    else:
        sign = r""
    dollar = r"(?:\$\s*)?"
    if is_pct:
        return re.compile(rf"{sign}{number}\s*(?:%|percent\b)", re.IGNORECASE)
    return re.compile(rf"{dollar}{sign}{number}\b")


def _account_pattern(tail: str) -> re.Pattern:
    tail = re.escape(tail.strip())
    # "9858", "ending in 9858", "••••9858", "****9858", "ending in ••••9858"
    prefix = r"(?:ending\s+in\s+)?(?:[•*xX#]{2,})?"
    return re.compile(rf"(?<![A-Za-z0-9]){prefix}{tail}(?![A-Za-z0-9])", re.IGNORECASE)


def parse_terms(text: str) -> Terms:
    terms = Terms()
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" in line:
            kind, _, rest = line.partition(":")
            kind, rest = kind.strip().lower(), rest.strip()
        else:
            kind, rest = "phrase", line
        if not rest:
            continue
        if kind == "ticker":
            terms.tickers.append(_ticker_pattern(rest))
        elif kind == "figure":
            terms.figures.append(_figure_pattern(rest))
        elif kind == "account":
            terms.accounts.append(_account_pattern(rest))
        else:
            terms.phrases.append(_word_pattern(rest))
    # "ending in" plus any 4-digit tail, not only the listed accounts
    terms.accounts.append(
        re.compile(r"\bending\s+in\s+(?:[•*xX#]{2,})?\d{4}\b", re.IGNORECASE)
    )
    return terms


def load_terms(path: Path | None = None) -> Terms:
    path = path or TERMS_PATH
    if not path.is_file():
        if EXAMPLE_PATH.is_file():
            terms = parse_terms(EXAMPLE_PATH.read_text(encoding="utf-8"))
            terms.source = EXAMPLE_PATH
            return terms
        terms = parse_terms("")
        terms.source = None
        return terms
    terms = parse_terms(path.read_text(encoding="utf-8"))
    terms.source = path
    return terms


def split_sentences(text: str) -> list[str]:
    """Split into sentences, keeping the trailing space so joins stay tidy."""
    if not text:
        return []
    parts = re.split(r"(?<=[.!?])(\s+)", text.strip())
    out: list[str] = []
    i = 0
    while i < len(parts):
        piece = parts[i]
        if i + 1 < len(parts) and re.fullmatch(r"\s+", parts[i + 1] or ""):
            piece += parts[i + 1]
            i += 2
        else:
            i += 1
        if piece.strip():
            out.append(piece)
    return out


def is_personal_sentence(sentence: str, terms: Terms) -> bool:
    if any(p.search(sentence) for p in terms.phrases):
        return True
    if any(p.search(sentence) for p in terms.figures):
        return True
    if any(p.search(sentence) for p in terms.accounts):
        return True
    if PERSONAL_FRAME_RE.search(sentence) and any(p.search(sentence) for p in terms.tickers):
        return True
    return False


def filter_text(text: str, terms: Terms) -> tuple[str, int]:
    """Remove matching sentences from a script (paragraphs preserved). Returns (text, n)."""
    if not isinstance(text, str) or not text.strip():
        return (text or ""), 0
    removed = 0
    paragraphs = re.split(r"(\n\s*\n)", text)
    kept: list[str] = []
    for block in paragraphs:
        if re.fullmatch(r"\n\s*\n", block or ""):
            kept.append(block)
            continue
        sentences = split_sentences(block)
        kept_s = []
        for s in sentences:
            if is_personal_sentence(s, terms):
                removed += 1
            else:
                kept_s.append(s)
        piece = "".join(kept_s).strip()
        kept.append(piece)
    # Drop empty paragraphs created by removals, collapse leftover blank lines
    text_out = "".join(kept)
    text_out = re.sub(r"\n{3,}", "\n\n", text_out).strip()
    return text_out, removed


def filter_title(title: str, terms: Terms) -> tuple[str, int]:
    if not isinstance(title, str):
        return FALLBACK_TITLE, 0
    if is_personal_sentence(title, terms):
        return FALLBACK_TITLE, 1
    return title, 0


def filter_headlines(headlines: object, terms: Terms) -> tuple[list[str], int]:
    if not isinstance(headlines, list):
        return [], 0
    kept: list[str] = []
    removed = 0
    for h in headlines:
        if not isinstance(h, str) or not h.strip():
            continue
        if is_personal_sentence(h, terms):
            removed += 1
        else:
            kept.append(h.strip())
    return kept[:3], removed


def filter_item(raw: dict, terms: Terms) -> tuple[dict, int]:
    """Return a shallow copy of the item with personal sentences removed."""
    out = dict(raw)
    removed = 0
    title, n = filter_title(out.get("title") if isinstance(out.get("title"), str) else FALLBACK_TITLE, terms)
    out["title"] = title
    removed += n
    headlines, n = filter_headlines(out.get("headlines"), terms)
    out["headlines"] = headlines
    removed += n
    script, n = filter_text(out.get("script") if isinstance(out.get("script"), str) else "", terms)
    out["script"] = script
    removed += n
    return out, removed


def _atomic_write_json(path: Path, data: object) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def warn(msg: str) -> None:
    stamp = datetime.now(ZoneInfo("America/Anchorage")).strftime("%Y-%m-%d %H:%M:%S %Z")
    print(f"{stamp} WARN {msg}", file=sys.stderr, flush=True)


def process_inbox(inbox: Path, terms: Terms) -> int:
    """Filter every inbox/*.json in place. Fully redacted items go to rejected/. Returns 0."""
    inbox = inbox.resolve()
    files = sorted(p for p in inbox.glob("*.json") if p.is_file())
    if not terms.source:
        warn("privacy terms file is missing; using built-in phrases only")
    elif terms.source == EXAMPLE_PATH:
        warn("privacy terms file is missing; using the public example list")
    for path in files:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            warn(f"privacy skipped {path.name}: invalid JSON")
            continue
        if not isinstance(raw, dict):
            continue
        item_id = raw.get("id") if isinstance(raw.get("id"), str) and raw["id"].strip() else path.stem
        filtered, removed = filter_item(raw, terms)
        if removed:
            warn(f"privacy id={item_id} removed={removed}")
        script = filtered.get("script") if isinstance(filtered.get("script"), str) else ""
        if not script.strip():
            rejected = inbox / "rejected"
            rejected.mkdir(parents=True, exist_ok=True)
            dest = rejected / path.name
            _atomic_write_json(dest, filtered)
            path.unlink()
            warn(f"privacy id={item_id} dropped=1 (nothing left to publish)")
            continue
        if removed:
            _atomic_write_json(path, filtered)
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Strip personal-finance sentences from Newsy inbox items")
    p.add_argument("--inbox", type=Path, default=INBOX)
    p.add_argument("--terms", type=Path, default=None)
    args = p.parse_args()
    terms = load_terms(args.terms) if args.terms else load_terms()
    process_inbox(args.inbox, terms)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as e:
        # Fail closed: publish.sh treats a non-zero exit as a stop, so personal
        # text cannot slip through because the filter crashed.
        warn(f"privacy filter crashed: {type(e).__name__}")
        raise SystemExit(1)
