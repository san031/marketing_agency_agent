"""The only module that reads the dataset.

All SQLite tables are small, so they are loaded into memory once.
`evidence_for()` returns only what a case may see at its `as_of` cutoff and
records every row it held back (and why) as an Exclusion, so the trace can
show what was left out as well as what was used.
"""
from __future__ import annotations

import csv
import re
import sqlite3
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Iterable

from core.contracts import (
    AbArm,
    Ad,
    AdLimit,
    Brief,
    Delivery,
    EvidencePack,
    Exclusion,
    OutcomeReport,
    Request,
    Scope,
    SecondaryReport,
    VideoSegment,
)

DEFAULT_DATASET = Path(__file__).resolve().parents[2] / "dataset"


def _rows(db_path: Path, table: str) -> list[dict]:
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(f'SELECT * FROM "{table}"')]
    finally:
        con.close()


def _blank_to_none(value: str | None) -> str | None:
    return value if value not in ("", None) else None


class DataStore:
    def __init__(self, dataset_dir: Path = DEFAULT_DATASET):
        self.dir = Path(dataset_dir)
        d = self.dir
        self.scopes = [Scope(**r) for r in _rows(d / "case_scopes.sqlite", "case_scopes")]
        self.ads = {r["ad_id"]: Ad(**r) for r in _rows(d / "ads.sqlite", "ads")}
        self.deliveries = [Delivery(**r) for r in _rows(d / "delivery_report.sqlite", "delivery_report")]
        self.outcomes = [OutcomeReport(**r) for r in _rows(d / "outcome_reports.sqlite", "outcome_reports")]
        self.secondaries = [SecondaryReport(**r) for r in _rows(d / "secondary_reports.sqlite", "secondary_reports")]
        self.limits = [AdLimit(**r) for r in _rows(d / "ad_limits.sqlite", "ad_limits")]
        self.ab_arms = [AbArm(**r) for r in _rows(d / "ab_tests.sqlite", "ab_tests")]
        self.segments = [VideoSegment(**r) for r in _rows(d / "video_segment_metrics.sqlite", "video_segment_metrics")]
        self.briefs = self._load_briefs(d / "campaign_briefs")

        # indexes
        self.scopes_by_case: dict[str, list[Scope]] = defaultdict(list)
        for s in self.scopes:
            if s.case_id:
                self.scopes_by_case[s.case_id].append(s)
        self.deliveries_by_scope: dict[str, list[Delivery]] = defaultdict(list)
        self.deliveries_by_ad: dict[str, list[Delivery]] = defaultdict(list)
        for dl in self.deliveries:
            self.deliveries_by_scope[dl.scope_id].append(dl)
            self.deliveries_by_ad[dl.ad_id].append(dl)
        self.outcomes_by_delivery = self._group(self.outcomes, "delivery_id")
        self.secondaries_by_delivery = self._group(self.secondaries, "delivery_id")
        self.arms_by_delivery = self._group(self.ab_arms, "delivery_id")
        self.segments_by_delivery = self._group(self.segments, "delivery_id")
        self.limits_by_scope = self._group(self.limits, "scope_id")

    @staticmethod
    def _group(items: Iterable, key: str) -> dict[str, list]:
        out: dict[str, list] = defaultdict(list)
        for it in items:
            out[getattr(it, key)].append(it)
        return out

    @staticmethod
    def _load_briefs(folder: Path) -> dict[str, Brief]:
        briefs: dict[str, Brief] = {}
        for p in sorted(folder.glob("*.md")):
            text = p.read_text(encoding="utf-8")
            m = re.search(r"Campaign ID\*\*\s*`(campaign_\d+)`", text)
            if m:
                briefs[m.group(1)] = Brief(campaign_id=m.group(1), path=f"campaign_briefs/{p.name}", text=text)
        return briefs

    # ------------------------------------------------------------------
    # requests
    # ------------------------------------------------------------------
    def load_requests(self, csv_path: Path) -> list[Request]:
        with open(csv_path, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        out = []
        for r in rows:
            r = {k: _blank_to_none(v) for k, v in r.items()}
            out.append(Request(**r))
        return out

    # ------------------------------------------------------------------
    # evidence, cut at as_of
    #
    # evidence_for() follows the chain case -> scopes -> deliveries ->
    # reports, plus scopes -> ad limits and deliveries -> ads. Each link is
    # its own method so each as_of cut can be tested on its own. Every
    # method that drops a record appends an Exclusion to `excluded`.
    # ------------------------------------------------------------------
    def evidence_for(self, req: Request) -> EvidencePack:
        as_of: date = req.as_of
        excluded: list[Exclusion] = []

        scopes = self.case_scopes(req.case_id)
        deliveries = self.visible_deliveries(scopes, as_of, excluded)
        outcomes = self.visible_reports(self.outcomes_by_delivery, deliveries, as_of, excluded,
                                        lambda o: o.report_id)
        secondaries = self.visible_reports(self.secondaries_by_delivery, deliveries, as_of, excluded,
                                           lambda s: s.report_id)
        ab_arms = self.visible_reports(self.arms_by_delivery, deliveries, as_of, excluded,
                                       lambda a: f"{a.comparison_id}/{a.arm_id}")
        segments = self.visible_reports(self.segments_by_delivery, deliveries, as_of, excluded,
                                        lambda v: v.segment_report_id)
        limits = self.limits_in_force(scopes, as_of, excluded)
        ads, peer_ads = self.ads_for(deliveries)
        peer_ids = {p.ad_id for p in peer_ads}

        return EvidencePack(
            request=req,
            brief=self.briefs.get(req.campaign_id),
            scopes=scopes,
            ads=ads,
            deliveries=deliveries,
            outcomes=outcomes,
            secondaries=secondaries,
            limits=limits,
            ab_arms=ab_arms,
            video_segments=segments,
            peer_ads=peer_ads,
            peer_deliveries=[dl for dl in deliveries if dl.ad_id in peer_ids],
            excluded=excluded,
        )

    @staticmethod
    def _visible(record, date_field: str, source_id: str, as_of: date, excluded: list[Exclusion]) -> bool:
        """True if the record's date is on or before as_of; otherwise log an exclusion."""
        when = getattr(record, date_field)
        if when > as_of:
            excluded.append(Exclusion(source_id=source_id, reason_code="after_as_of",
                                      detail=f"{date_field} {when} is after as_of {as_of}"))
            return False
        return True

    def case_scopes(self, case_id: str) -> list[Scope]:
        """case -> scopes. Scopes carry no date, so there is no as_of cut."""
        return list(self.scopes_by_case.get(case_id, []))

    def visible_deliveries(self, scopes: list[Scope], as_of: date, excluded: list[Exclusion]) -> list[Delivery]:
        """scopes -> deliveries that ran on or before as_of."""
        return [dl for s in scopes for dl in self.deliveries_by_scope.get(s.scope_id, [])
                if self._visible(dl, "delivery_date", dl.delivery_id, as_of, excluded)]

    def visible_reports(self, index: dict[str, list], deliveries: list[Delivery], as_of: date,
                        excluded: list[Exclusion], source_id) -> list:
        """deliveries -> one kind of report (outcome, secondary, A/B arm or video
        segment), keeping only those reported on or before as_of."""
        return [r for dl in deliveries for r in index.get(dl.delivery_id, [])
                if self._visible(r, "reported_on", source_id(r), as_of, excluded)]

    def limits_in_force(self, scopes: list[Scope], as_of: date, excluded: list[Exclusion]) -> list[AdLimit]:
        """scopes -> ad limits that were both reported and in effect by as_of.
        A limit known at as_of but effective later is excluded separately."""
        limits: list[AdLimit] = []
        for s in scopes:
            for lim in self.limits_by_scope.get(s.scope_id, []):
                if not self._visible(lim, "reported_on", lim.limit_id, as_of, excluded):
                    continue
                if lim.effective_on > as_of:
                    excluded.append(Exclusion(source_id=lim.limit_id, reason_code="limit_not_yet_effective",
                                              detail=f"known at as_of but effective {lim.effective_on}"))
                    continue
                limits.append(lim)
        return limits

    def ads_for(self, deliveries: list[Delivery]) -> tuple[list[Ad], list[Ad]]:
        """deliveries -> (campaign ads, peer ads). Peer ads that ran in the
        case's scopes are evidence only and are never funded."""
        ad_ids = sorted({dl.ad_id for dl in deliveries})
        known = [self.ads[a] for a in ad_ids if a in self.ads]
        return ([a for a in known if a.ad_source == "campaign"],
                [a for a in known if a.ad_source == "peer"])
