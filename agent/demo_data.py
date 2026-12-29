"""Build a disposable eight-database example from original fictional records."""

import csv
import json
import sqlite3
from contextlib import closing
from pathlib import Path

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "campaigns.json"


def create_tables(folder, tables):
    for name, records in tables.items():
        # Names come from the fixed Python record definitions below.
        keys = list(records[0])
        with closing(sqlite3.connect(folder / (name + ".sqlite"))) as connection:
            connection.execute(f"CREATE TABLE {name} ({','.join(keys)})")
            connection.executemany(
                f"INSERT INTO {name} VALUES ({','.join('?' for _ in keys)})",
                ([row[key] for key in keys] for row in records),
            )
            connection.commit()


def build(folder, source=EXAMPLE):
    config = json.loads(source.read_text(encoding="utf8"))
    if config["synthetic"] is not True:
        raise ValueError("Expected an explicitly synthetic fixture")
    (folder / "campaign_briefs").mkdir(parents=True)
    tables = {
        name: []
        for name in (
            "ads",
            "case_scopes",
            "ad_limits",
            "delivery_report",
            "outcome_reports",
            "secondary_reports",
            "ab_tests",
            "video_segment_metrics",
        )
    }
    requests = []
    for index, case in enumerate(config["cases"], 1):
        key = case["id"]
        campaign = f"campaign_{90000 + index}"
        scope = key + "-feed"
        requests.append(
            dict(
                case_id=key,
                campaign_id=campaign,
                question=case["question"],
                as_of="2025-03-15",
                decision_deadline="2025-03-20",
                budget_usd=case["budget"],
                objective="net_value" if "unit" in case else "cost_per_outcome",
                success_event="shipped_order",
                outcome_value_usd=case.get("unit", ""),
                incentive_cost_usd=case.get("incentive", ""),
                secondary_metric="return_rate",
                secondary_operator="<=",
                secondary_limit_pct=case["limit"],
            )
        )
        (folder / "campaign_briefs" / (campaign + ".md")).write_text(
            f"- **Campaign ID** `{campaign}`\n- **Qualifying outcome** One shipped notebook order.\n",
            encoding="utf8",
        )
        tables["case_scopes"].append(
            dict(
                case_id=key,
                scope_id=scope,
                region="Maple Bay",
                country="CA",
                channel="catalog",
                audience="new readers",
                platform="web",
                language="en",
                device="desktop",
                os="web",
                eligible=1,
                max_spend_usd=case["cap"],
            )
        )
        for theme, clicks, count, bad, n, cap in case["ads"]:
            ad = key + "-" + theme
            delivery = ad + "-run"
            tables["ads"].append(
                dict(
                    ad_id=ad,
                    campaign_id=campaign,
                    ad_source="campaign",
                    brand=config["brand"],
                    media_path="",
                    cta="Browse",
                    ad_copy=config["ads"][theme],
                )
            )
            tables["ad_limits"].append(
                dict(
                    limit_id=ad + "-limit",
                    scope_id=scope,
                    ad_id=ad,
                    effective_on="2025-03-01",
                    reported_on="2025-03-02",
                    reason="Printing capacity",
                    max_spend_usd=cap,
                    remaining_capacity=None,
                )
            )
            tables["delivery_report"].append(
                dict(
                    delivery_id=delivery,
                    ad_id=ad,
                    scope_id=scope,
                    spend_usd=120,
                    clicks=clicks,
                    impressions=5000,
                    delivery_date="2025-03-01",
                )
            )
            tables["outcome_reports"].append(
                dict(
                    delivery_id=delivery,
                    report_id=ad + "-orders",
                    stage="outcome",
                    event="shipped_order",
                    count=count,
                    reported_on="2025-03-09",
                    settles_on=None,
                    measurement_definition=None,
                )
            )
            review = dict(
                delivery_id=delivery,
                report_id=ad + "-review",
                metric="return_rate",
                numerator=bad,
                denominator=n,
                reported_on="2025-03-10",
                window_days=7,
                settles_on="2025-03-18" if bad is None else None,
            )
            tables["secondary_reports"].append(review)
            if bad is None:
                tables["secondary_reports"].append(
                    dict(review, numerator=1, report_id=ad + "-future", reported_on="2025-03-18")
                )
            if key == "compare":
                tables["ab_tests"].append(
                    dict(
                        comparison_id=key + "-copy",
                        arm_id=theme,
                        delivery_id=delivery,
                        reported_on="2025-03-12",
                        assignment_method="Randomly assigned",
                        changed_element="Headline",
                        held_fixed="Audience, channel, offer and spend",
                    )
                )
    # No video or segment observations are supplied in the text-only example.
    tables.pop("video_segment_metrics")
    create_tables(folder, tables)
    with closing(sqlite3.connect(folder / "video_segment_metrics.sqlite")) as connection:
        connection.execute("CREATE TABLE video_segment_metrics (delivery_id, reported_on)")
    with (folder / "requests.csv").open("w", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=requests[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(requests)
