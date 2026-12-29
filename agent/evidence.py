"""Read-only, request-scoped access to the campaign evidence."""

import csv
import mimetypes
import os
import re
import sqlite3
from datetime import date
from functools import lru_cache
from pathlib import Path

DATA = Path(
    os.environ.get("CAMPAIGN_DATA", Path(__file__).resolve().parents[1] / "build" / "input")
).resolve()
TABLES = (
    "ads",
    "case_scopes",
    "ad_limits",
    "delivery_report",
    "outcome_reports",
    "secondary_reports",
    "ab_tests",
    "video_segment_metrics",
)


def rows(name):
    with (DATA / name).open(encoding="utf-8-sig", newline="") as stream:
        result = {}
        for r in csv.DictReader(stream):
            if not r["case_id"] or r["case_id"] in result:
                raise ValueError("Missing or duplicate case ID")
            result[r["case_id"]] = r
        return result


class RestrictedCampaign(PermissionError):
    """Distinct from disk or database access errors."""


@lru_cache
def briefs():
    result = {}
    for path in sorted((DATA / "campaign_briefs").glob("*.md")):
        body = path.read_text(encoding="utf-8")
        key = re.search(r"Campaign ID\*\* .(campaign_\d+)", body)[1]
        fields = dict(re.findall(r"^- \*\*(.+?)\*\* (.+)$", body, re.M))
        result[key] = dict(path=path.name, text=body, fields=fields)
    return result


@lru_cache(maxsize=256)
def media(relative):
    file = (DATA / relative).resolve()
    if not file.is_relative_to((DATA / "media").resolve()):
        raise ValueError("Invalid media path")
    mime = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
    info = dict(path=relative, kind=mime.split("/")[0], mime=mime, bytes=None)
    if file.is_file():
        with file.open("rb") as stream:
            header = stream.read(12)
        info.update(
            bytes=file.stat().st_size,
            recognized=(
                (mime == "image/jpeg" and header.startswith(bytes.fromhex("ffd8ff")))
                or (mime == "video/mp4" and header[4:8] == b"ftyp")
            ),
        )
    return info


class Evidence:
    def __init__(self):
        self.db = sqlite3.connect(":memory:", uri=True)
        self.db.row_factory = sqlite3.Row
        for t in TABLES:
            uri = (DATA / (t + ".sqlite")).as_uri() + "?mode=ro"
            self.db.execute(f"ATTACH DATABASE ? AS src_{t}", (uri,))
        self.db.execute("PRAGMA query_only=ON")
        self.clients = {
            r["campaign_id"]: r["brand"]
            for r in self.db.execute(
                "SELECT DISTINCT campaign_id,brand FROM ads WHERE ad_source='campaign'"
            )
        }

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.db.close()

    def _query(self, sql, args=()):
        return [dict(row) for row in self.db.execute(sql, args)]

    def campaigns(self, brand):
        return [k for k, v in self.clients.items() if v.casefold() == brand.casefold()]

    def _client(self, campaign):
        brand = self.clients[campaign]
        if brand.casefold() == "restricted":
            raise RestrictedCampaign("Age-restricted campaign excluded")
        return brand

    def brief(self, request):
        key = request["campaign_id"]
        return dict(
            client=self._client(key),
            campaign_id=key,
            **briefs()[key],
            remaining_usd=float(request["budget_usd"]),
            objective=request["objective"],
            event=request["success_event"],
            protected=request["secondary_metric"],
            operator=request["secondary_operator"],
            limit_pct=float(request["secondary_limit_pct"]),
            deadline=request["decision_deadline"],
            constraints=request["question"],
        )

    def ads(self, campaign, ad_id=None, source="campaign"):
        self._client(campaign)
        records = self._query(
            """SELECT * FROM ads WHERE campaign_id=? AND ad_source=?
            AND (? IS NULL OR ad_id=?) ORDER BY ad_id""",
            (campaign, source, ad_id, ad_id),
        )
        return [
            dict(r, media=[media(path).copy() for path in r["media_path"].splitlines() if path])
            for r in records
        ]

    def media_index(self):
        index = {}
        for key, brand in self.clients.items():
            if brand.casefold() == "restricted":
                continue
            for source in ("campaign", "peer"):
                for ad in self.ads(key, source=source):
                    for item in ad["media"]:
                        index.setdefault(item["path"], []).append(ad)
        return index

    def references(self, request):
        """Explicit historical or peer extracts are never spend candidates."""
        needed = set(re.findall(r"\bdelivery_\d+\b", request["question"]))
        found = []
        for peer in (False, True):
            if not needed:
                break
            pool = self.case(request, peer=peer, include_ineligible=True)
            for d in pool["deliveries"]:
                if d["delivery_id"] in needed:
                    found.append(
                        dict(
                            source="peer" if peer else "historical",
                            delivery=d,
                            scope=next(s for s in pool["scopes"] if s["scope_id"] == d["scope_id"]),
                            ad=next(a for a in pool["ads"] if a["ad_id"] == d["ad_id"]),
                        )
                    )
                    needed.remove(d["delivery_id"])
        return dict(records=found, missing=sorted(needed))

    def case(
        self,
        request,
        *,
        start=None,
        end=None,
        ad_id=None,
        scope_id=None,
        peer=False,
        include_ineligible=False,
    ):
        brief = self.brief(request)
        cutoff = date.fromisoformat(request["as_of"])
        first = date.fromisoformat(start) if start else date.min
        last = min(cutoff, date.fromisoformat(end)) if end else cutoff
        args = dict(
            request,
            first=first.isoformat(),
            last=last.isoformat(),
            ad=ad_id,
            scope=scope_id,
            source="peer" if peer else "campaign",
        )
        condition = "s.case_id IS NULL" if peer else "s.case_id=:case_id AND s.eligible=1"
        if include_ineligible and not peer:
            condition = "s.case_id=:case_id"
        base = f""" FROM delivery_report d JOIN case_scopes s USING(scope_id)
            JOIN ads a USING(ad_id) WHERE {condition} AND a.campaign_id=:campaign_id
            AND a.ad_source=:source AND d.delivery_date BETWEEN :first AND :last
            AND (:ad IS NULL OR d.ad_id=:ad) AND (:scope IS NULL OR d.scope_id=:scope)"""
        deliveries = self._query(
            "SELECT d.*" + base + " ORDER BY scope_id,ad_id,delivery_date,delivery_id", args
        )
        scopes = (
            self._query("SELECT * FROM case_scopes WHERE case_id=:case_id", args)
            if not peer
            else (self._query("SELECT DISTINCT s.*" + base, args))
        )
        limits = (
            []
            if peer
            else self._query(
                """SELECT l.* FROM ad_limits l
            JOIN case_scopes USING(scope_id) JOIN ads USING(ad_id)
            WHERE case_id=:case_id AND campaign_id=:campaign_id AND ad_source='campaign'
            AND reported_on<=:as_of AND effective_on<=:as_of
            AND (:ad IS NULL OR ad_id=:ad) AND (:scope IS NULL OR scope_id=:scope)
            ORDER BY effective_on,reported_on,limit_id""",
                args,
            )
        )
        lookup = {d["delivery_id"]: d for d in deliveries}
        for table in TABLES[4:]:
            for d in deliveries:
                d[table] = []
            if not lookup:
                continue
            slots = ",".join("?" for _ in lookup)
            for row in self._query(
                f"""SELECT * FROM {table} WHERE delivery_id IN ({slots})
                    AND reported_on<=? ORDER BY reported_on""",
                (*lookup, request["as_of"]),
            ):
                lookup[row["delivery_id"]][table].append(row)
        for d in deliveries:
            d["reports"] = d["outcome_reports"]
            d["outcome_reports"] = [
                r
                for r in d["reports"]
                if r["stage"] == "outcome" and r["event"] == request["success_event"]
            ]
            d["secondary_history"] = d["secondary_reports"]
            d["secondary_reports"] = [
                r for r in d["secondary_history"] if r["metric"] == request["secondary_metric"]
            ]
            d["limits"] = [
                l for l in limits if (l["ad_id"], l["scope_id"]) == (d["ad_id"], d["scope_id"])
            ]
        return dict(
            request=request,
            brief=brief,
            scopes=scopes,
            limits=limits,
            ads=self.ads(args["campaign_id"], ad_id, args["source"]),
            deliveries=deliveries,
            peer=peer,
        )
