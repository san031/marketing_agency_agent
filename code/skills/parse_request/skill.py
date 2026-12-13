"""Parser skill: read the question text into an Intent.

The model reads the question (call_stage on [stages.parse]: luna, retry,
escalate to astra, else None). Python then checks the answer against the case:
anything it cannot verify is dropped and recorded as an issue, never guessed.
None means "no Intent": later stages use the structured fields only, as in v1.0.

Checks (each drop is a trace issue with its code):
  parse_unquoted         a quote is not in the question -> that item is dropped
  parse_unknown_id       a region, scope or ad is not in the case's lists -> dropped
  parse_unstated_number  a price or minimum is not written in its quote/the question -> set to null
  parse_bad_date         result date is not YYYY-MM-DD -> date set to null
  parse_closure_incomplete  a closed region's scope_ids miss some of its scopes (rule 4) -> flagged, kept as given
  parse_closed_market    a region is in both markets_to_book and closures -> kept in closures only (rule 10)
  parse_unnamed_market   a market the question does not write (name, short form or initials) -> dropped (rules 1, 10)
  parse_repaired         (a decision, not an issue) a fix with exactly one answer:
                         case/spacing of a listed ID or region, or a test price or
                         result date whose quote is off but whose numbers/date are
                         written in the question -> quote replaced by those sentences
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from core.config import Config
from core.contracts import EvidencePack
from core.llm import LLMClient, UsageMeter, call_stage
from core.trace import CaseTrace
from skills.parse_request.schema import Closure, Condition, Intent

INSTRUCTIONS = (Path(__file__).parent / "instructions.md").read_text(encoding="utf-8")
CACHE_KEY = "parse-v1"   # same static prefix for every case, so it can be cached


def build_input(pack: EvidencePack) -> str:
    """The case facts the model may use. The instructions stay fixed; only this changes per case."""
    r = pack.request
    return json.dumps({
        "question": r.question,
        "as_of": str(r.as_of),
        "decision_deadline": str(r.decision_deadline) if r.decision_deadline else None,
        "budget_usd": r.budget_usd,
        "scopes": [{"scope_id": s.scope_id, "region": s.region, "audience": s.audience,
                    "platform": s.platform, "eligible": s.eligible, "max_spend_usd": s.max_spend_usd}
                   for s in pack.scopes],
        "ads": [{"ad_id": a.ad_id, "cta": a.cta} for a in pack.ads],
    }, ensure_ascii=False, indent=1)


def run(pack: EvidencePack, trace: CaseTrace, *, client: LLMClient, meter: UsageMeter,
        config: Config) -> Intent | None:
    with trace.stage("parse_request") as st:
        raw = call_stage(client=client, meter=meter, config=config, stage="parse",
                         instructions=INSTRUCTIONS, input=build_input(pack), schema=Intent,
                         trace=trace, cache_key=CACHE_KEY)
        if raw is None:
            st["summary"] = {"intent": None, "reason": "model stage fell back"}
            return None
        intent = check(raw, pack, trace)
        st["summary"] = {"intent": intent.model_dump(), "raw_changed": intent != raw}
    return intent


# ---------------------------------------------------------------- checks

def _norm(text: str) -> str:
    """Compare quotes ignoring case, spacing and curly vs straight quotes."""
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text).strip().lower()


def _quoted(quote: str, question: str) -> bool:
    return bool(quote.strip()) and _norm(quote) in _norm(question)


def _stated(x: float, text: str) -> bool:
    """Is the number written in the text? 27.0 matches '27' and '$27'; 2.5 matches '2.5'."""
    s = str(int(x)) if float(x).is_integer() else str(x)
    return re.search(rf"(?<![\d.]){re.escape(s)}(?:\.0+)?(?![\d])", text.replace(",", "")) is not None


_MONTHS = ["january", "february", "march", "april", "may", "june", "july",
           "august", "september", "october", "november", "december"]


def _key(text: str) -> str:
    """Spelling key: case and spacing ignored. 'AD_46 ' and 'ad_46' share a key."""
    return re.sub(r"\s+", "", text).lower()


_GENERIC = {"designated", "area", "greater", "city", "county", "new", "the", "of", "us"}


def _named(region: str, question: str) -> bool:
    """Is the region written in the question: its full name, a run of its words that is not
    only generic words (3+ letters: 'York', 'Eastern', 'area B'), or its initials in capitals ('LA', 'US')?"""
    q, words = _norm(question), _norm(region).split()
    for i in range(len(words)):
        for j in range(i + 1, len(words) + 1):
            part = words[i:j]
            text = " ".join(part)
            if all(w in _GENERIC for w in part) or len(text) < 3:
                continue
            if re.search(rf"(?<!\w){re.escape(text)}(?!\w)", q):
                return True
    initials = "".join(w[0] for w in region.split() if w[0].isalpha()).upper()
    return len(initials) >= 2 and re.search(rf"\b{initials}\b", question) is not None


def _sentences(question: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", question.strip()) if s]


def _span_with(question: str, test) -> str | None:
    """Shortest run of consecutive sentences for which test(text) is true, else None."""
    sents, best = _sentences(question), None
    for i in range(len(sents)):
        for j in range(i, len(sents)):
            text = " ".join(sents[i:j + 1])
            if test(text):
                if best is None or len(text) < len(best):
                    best = text
                break
    return best


def _date_written(d: date, text: str) -> bool:
    """Is this month and day written in the text? 'Jan 31', 'January 31st', '31 January', '1/31', '2027-01-31'."""
    t = _norm(text)
    full = _MONTHS[d.month - 1]
    names = "|".join([full, full[:3]] + (["sept"] if d.month == 9 else []))
    day = rf"0?{d.day}(?:st|nd|rd|th)?"
    patterns = [rf"\b(?:{names})\.?\s+{day}\b",
                rf"\b{day}\s+(?:of\s+)?(?:{names})\b",
                rf"\b0?{d.month}/0?{d.day}\b",
                rf"\b{d.isoformat()}\b"]
    return any(re.search(p, t) for p in patterns)


def check(intent: Intent, pack: EvidencePack, trace: CaseTrace) -> Intent:
    q = pack.request.question
    regions = {s.region for s in pack.scopes if s.region}
    scope_region = {s.scope_id: s.region for s in pack.scopes}
    ad_ids = {a.ad_id for a in pack.ads}

    def spell(value: str, listed, where: str) -> str | None:
        """Exact match; else the one listed value equal up to case and spacing; else None."""
        if value in listed:
            return value
        hits = [x for x in listed if _key(x) == _key(value)]
        if len(hits) == 1:
            trace.decide("parse_repaired", f"{where}: {value!r} -> {hits[0]!r} (case/spacing)")
            return hits[0]
        return None

    def known_ads(ids: list[str], where: str) -> list[str]:
        out = []
        for i in ids:
            fixed = spell(i, ad_ids, where)
            if fixed is None:
                trace.issue("parse_unknown_id", f"{where}: ad {i} is not a campaign ad of this case")
            elif fixed not in out:
                out.append(fixed)
        return out

    # closures: drop-only for the quote (a false closure moves money); spelling repair for IDs
    closures: list[Closure] = []
    for c in intent.closures:
        if not _quoted(c.quote, q):
            trace.issue("parse_unquoted", f"closure dropped, quote not in question: {c.quote!r}")
            continue
        region = c.region
        if region is not None:
            fixed = spell(region, regions, "closure.region")
            if fixed is None:
                trace.issue("parse_unknown_id", f"closure: region {region!r} not in scope list")
            region = fixed
        scope_ids = []
        for sid in c.scope_ids:
            fixed = spell(sid, scope_region, "closure.scope_ids")
            if fixed is None:
                trace.issue("parse_unknown_id", f"closure: scope {sid} not in scope list")
            elif region is None or scope_region[fixed] != region:
                trace.issue("parse_unknown_id", f"closure: scope {fixed} is not in closed region {region!r}")
            elif fixed not in scope_ids:
                scope_ids.append(fixed)
        if region is not None:   # rule 4: flag only; widening a closure would move money on a wrong region
            full = [s.scope_id for s in pack.scopes if s.region == region]
            missing = [sid for sid in full if sid not in scope_ids]
            if missing:
                trace.issue("parse_closure_incomplete",
                            f"closure {region!r}: scope_ids {scope_ids} miss {missing} (rule 4); kept as given")
        closures.append(Closure(quote=c.quote, region=region, scope_ids=scope_ids,
                                ad_ids=known_ads(c.ad_ids, "closure.ad_ids")))
    closed = {c.region for c in closures if c.region}

    # markets to book: spelling repair, then rule 10
    markets = []
    for m in intent.markets_to_book:
        fixed = spell(m, regions, "markets_to_book")
        if fixed is None:
            trace.issue("parse_unknown_id", f"markets_to_book: {m!r} not in scope list")
        elif fixed in closed:
            trace.issue("parse_closed_market", f"markets_to_book: {fixed!r} is closed; kept in closures only")
        elif not _named(fixed, q):   # rule 1: never a region the question does not write
            trace.issue("parse_unnamed_market", f"markets_to_book: {fixed!r} is not written in the question; dropped")
        elif fixed not in markets:
            markets.append(fixed)

    # minimum confirmed outcomes: drop-only (it blocks funding)
    min_out = intent.min_confirmed_outcomes
    if min_out is not None and not _stated(min_out, q):
        trace.issue("parse_unstated_number", f"min_confirmed_outcomes {min_out} is not written in the question")
        min_out = None

    # test pricing: if the quote is off, or is in the question but misses a number that is
    # written there (c637 quoted the test, not its "$25-per-arm minimum"), re-quote the
    # shortest run of sentences holding every number (and the model's quote, if it was real)
    tp = intent.test_pricing
    if tp is not None:
        nums = [v for v in (tp.media_per_arm_usd, tp.min_media_per_arm_usd) if v is not None] \
               + list(tp.one_time_fees_usd)
        real = _quoted(tp.quote, q)
        if not real or not all(_stated(x, tp.quote) for x in nums):
            def holds(t: str) -> bool:
                return all(_stated(x, t) for x in nums) and (not real or _norm(tp.quote) in _norm(t))
            span = _span_with(q, holds) if nums else None
            if span:
                why = "not in question" if not real else "in question but misses a number"
                trace.decide("parse_repaired", f"test_pricing: quote {tp.quote!r} {why}; "
                                               f"numbers {nums} are written; quote -> {span!r}")
                tp = tp.model_copy(update={"quote": span})
            elif not real:
                trace.issue("parse_unquoted", f"test_pricing dropped, quote not in question: {tp.quote!r}")
                tp = None
    if tp is not None:
        upd = {}
        for field in ("media_per_arm_usd", "min_media_per_arm_usd"):
            v = getattr(tp, field)
            if v is not None and not _stated(v, tp.quote):
                trace.issue("parse_unstated_number", f"test_pricing.{field} {v} not in its quote")
                upd[field] = None
        fees = [f for f in tp.one_time_fees_usd if _stated(f, tp.quote)]
        if len(fees) != len(tp.one_time_fees_usd):
            trace.issue("parse_unstated_number", f"test_pricing fees {tp.one_time_fees_usd} -> {fees}")
            upd["one_time_fees_usd"] = fees
        if tp.arms is not None and not _stated(tp.arms, q) and tp.arms != 2:
            trace.issue("parse_unstated_number", f"test_pricing.arms {tp.arms} not in question")
            upd["arms"] = None
        tp = tp.model_copy(update=upd)

    # result deadline: check the date first; if the quote is off but the date is written, re-quote
    rd = intent.result_deadline
    if rd is not None:
        d = None
        if rd.date is not None:
            try:
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", rd.date):
                    raise ValueError
                d = date.fromisoformat(rd.date)
            except ValueError:
                trace.issue("parse_bad_date", f"result_deadline date {rd.date!r} is not a real YYYY-MM-DD date")
                rd = rd.model_copy(update={"date": None})
        if not _quoted(rd.quote, q):
            span = _span_with(q, lambda t: _date_written(d, t)) if d else None
            if span:
                trace.decide("parse_repaired", f"result_deadline: quote {rd.quote!r} not in question; "
                                               f"{d} is written; quote -> {span!r}")
                rd = rd.model_copy(update={"quote": span})
            else:
                trace.issue("parse_unquoted", f"result_deadline dropped, quote not in question: {rd.quote!r}")
                rd = None

    # conditions (shown only): drop-only for the quote; spelling repair for ads
    conditions: list[Condition] = []
    for c in intent.conditions:
        if not _quoted(c.quote, q):
            trace.issue("parse_unquoted", f"condition dropped, quote not in question: {c.quote!r}")
            continue
        conditions.append(c.model_copy(update={"ad_ids": known_ads(c.ad_ids, "condition.ad_ids")}))

    return intent.model_copy(update={
        "closures": closures, "markets_to_book": markets, "min_confirmed_outcomes": min_out,
        "test_pricing": tp, "result_deadline": rd, "conditions": conditions,
    })
