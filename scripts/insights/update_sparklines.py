#!/usr/bin/env python3
"""Pull the construction BLS series and write the website sparkline file.

This is the scheduled path for Pricing Insights. It follows the same math as
the What It Cost construction pipeline: monthly rows from March 2019, the same
change calculations, and 24-month sparklines. It writes only

    nextjs-breaking-ground/src/data/insights-sparklines.json

The series list is scripts/insights/series_config.json, copied from
Construction BLS Series/series_config.json in the What It Cost project.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = Path(__file__).resolve().parent / "series_config.json"
OUTPUT_PATH = (
    REPO_ROOT
    / "nextjs-breaking-ground"
    / "src"
    / "data"
    / "insights-sparklines.json"
)
BLS_URL = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
START_CUTOFF = "2019-03"
CHUNK_SIZE = 50
MAR2020 = "2020-03"
FIRST_MONTH_AFTER_MAR2020 = "2020-04"
UNEMPLOYMENT_SERIES_ID = "LNS14000000"
SPARKLINE_WINDOW = 24
SPARKLINE_WIDTH = 100
SPARKLINE_HEIGHT = 24
JSON_SUMMARY_KEYS = [
    "series_id",
    "material_name",
    "cluster",
    "latest_value",
    "MoM_Change",
    "YoY_Change",
    "change_since_mar2020",
    "avg_monthly_change_since_mar2020",
    "rank_in_cluster",
    "cluster_avg_monthly_change",
]


def fail(message: str) -> None:
    print(f"Error: {message}", file=sys.stderr)
    raise SystemExit(1)


def load_series_config() -> tuple[dict[str, str], dict[str, str]]:
    if not CONFIG_PATH.exists():
        fail(f"Series config not found: {CONFIG_PATH}")
    try:
        payload = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail(f"Series config is not valid JSON: {exc}")
    if not isinstance(payload, dict) or not payload:
        fail("Series config is empty or not an object.")

    id_to_name: dict[str, str] = {}
    id_to_cluster: dict[str, str] = {}
    for cluster, category_series in payload.items():
        if not isinstance(category_series, dict):
            fail(f"Cluster `{cluster}` must map series ids to names.")
        for series_id, material_name in category_series.items():
            cleaned_series_id = str(series_id).strip()
            cleaned_material_name = str(material_name).strip()
            if not cleaned_series_id or not cleaned_material_name:
                continue
            id_to_name[cleaned_series_id] = cleaned_material_name
            id_to_cluster[cleaned_series_id] = str(cluster).strip() or "Uncategorized"
    if not id_to_name:
        fail("Series config contains no usable series ids.")
    return id_to_name, id_to_cluster


def period_to_ym(year: str, period: str) -> str:
    if not period.startswith("M"):
        return f"{year}-{period}"
    return f"{year}-{int(period[1:]):02d}"


def fetch_bls_chunk(series_ids: list[str], start_year: str, end_year: str, key: str) -> list[dict]:
    payload = json.dumps(
        {
            "seriesid": series_ids,
            "startyear": start_year,
            "endyear": end_year,
            "registrationkey": key,
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        BLS_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(f"BLS request failed for {len(series_ids)} series: {exc}") from exc
    except ValueError as exc:
        raise RuntimeError("BLS API returned invalid JSON.") from exc

    if body.get("status") != "REQUEST_SUCCEEDED":
        raise RuntimeError(f"BLS API error: {body.get('message', ['Unknown error'])}")
    return body.get("Results", {}).get("series", [])


def fetch_all_series(series_ids: list[str], key: str) -> list[dict]:
    end_year = str(datetime.now().year)
    all_series: list[dict] = []
    for index in range(0, len(series_ids), CHUNK_SIZE):
        chunk = series_ids[index : index + CHUNK_SIZE]
        all_series.extend(fetch_bls_chunk(chunk, start_year="2019", end_year=end_year, key=key))
    return all_series


def process_series(series_id: str, material_name: str, data: list[dict]) -> list[dict]:
    rows: list[dict] = []
    for point in data:
        ym = period_to_ym(point["year"], point["period"])
        if ym < START_CUTOFF:
            continue
        try:
            value = float(point["value"])
        except (TypeError, ValueError):
            continue
        rows.append({"period_ym": ym, "value": value})

    rows.sort(key=lambda row: row["period_ym"])
    value_feb2020 = next((row["value"] for row in rows if row["period_ym"] == "2020-02"), None)
    use_level_diff = series_id == UNEMPLOYMENT_SERIES_ID
    mom_values: list[float] = []
    out: list[dict] = []

    for index, row in enumerate(rows):
        prev_value = rows[index - 1]["value"] if index > 0 else None
        value_12_ago = rows[index - 12]["value"] if index >= 12 else None

        if prev_value is None:
            mom = None
        elif use_level_diff:
            mom = row["value"] - prev_value
        else:
            mom = (row["value"] - prev_value) / prev_value * 100 if prev_value != 0 else None

        if value_12_ago is None:
            yoy = None
        elif use_level_diff:
            yoy = row["value"] - value_12_ago
        else:
            yoy = (row["value"] - value_12_ago) / value_12_ago * 100 if value_12_ago != 0 else None

        if mom is not None:
            mom_values.append(mom)

        mom_count = len(mom_values)
        rolling_1y = sum(mom_values[-12:]) / min(12, mom_count) if mom_count else None
        rolling_2y = sum(mom_values[-24:]) / min(24, mom_count) if mom_count else None
        rolling_3y = sum(mom_values[-36:]) / min(36, mom_count) if mom_count else None

        if value_feb2020 is None:
            since_feb2020 = None
        elif use_level_diff:
            since_feb2020 = row["value"] - value_feb2020
        else:
            since_feb2020 = (
                (row["value"] - value_feb2020) / value_feb2020 * 100 if value_feb2020 != 0 else None
            )

        out.append(
            {
                "series_id": series_id,
                "material_name": material_name,
                "period_ym": row["period_ym"],
                "value": row["value"],
                "MoM_Change": mom,
                "YoY_Change": yoy,
                "Rolling_1Y_Avg_MoM": rolling_1y,
                "Rolling_2Y_Avg_MoM": rolling_2y,
                "Rolling_3Y_Avg_MoM": rolling_3y,
                "Pct_Change_Since_Feb2020": since_feb2020,
            }
        )
    return out


def build_summaries(all_rows: list[dict], series_id_to_cluster: dict[str, str]) -> tuple[str, list[dict]]:
    latest_period = max(row["period_ym"] for row in all_rows)
    by_series: dict[str, list[dict]] = {}
    for row in all_rows:
        by_series.setdefault(row["series_id"], []).append(row)

    series_summaries: list[dict] = []
    for series_id, rows in by_series.items():
        rows_sorted = sorted(rows, key=lambda item: item["period_ym"])
        latest = rows_sorted[-1]
        mar2020_row = next((row for row in rows_sorted if row["period_ym"] == MAR2020), None)
        value_mar2020 = mar2020_row["value"] if mar2020_row else None

        if value_mar2020 is None:
            change_since_mar2020 = None
        elif series_id == UNEMPLOYMENT_SERIES_ID:
            change_since_mar2020 = latest["value"] - value_mar2020
        else:
            change_since_mar2020 = (
                (latest["value"] - value_mar2020) / value_mar2020 * 100 if value_mar2020 != 0 else None
            )

        mom_since_mar2020 = [
            row["MoM_Change"]
            for row in rows_sorted
            if row["period_ym"] >= FIRST_MONTH_AFTER_MAR2020 and row["MoM_Change"] is not None
        ]
        avg_monthly_change_since_mar2020 = (
            sum(mom_since_mar2020) / len(mom_since_mar2020) if mom_since_mar2020 else None
        )
        series_summaries.append(
            {
                "series_id": series_id,
                "material_name": latest["material_name"],
                "cluster": series_id_to_cluster.get(series_id, "Uncategorized"),
                "latest_value": latest["value"],
                "MoM_Change": latest["MoM_Change"],
                "YoY_Change": latest["YoY_Change"],
                "change_since_mar2020": change_since_mar2020,
                "avg_monthly_change_since_mar2020": avg_monthly_change_since_mar2020,
            }
        )

    cluster_avgs: dict[str, list[float]] = {}
    for summary in series_summaries:
        avg_change = summary.get("avg_monthly_change_since_mar2020")
        cluster_avgs.setdefault(summary["cluster"], [])
        if avg_change is not None:
            cluster_avgs[summary["cluster"]].append(avg_change)

    cluster_avg_monthly_change = {
        cluster: (sum(values) / len(values) if values else None)
        for cluster, values in cluster_avgs.items()
    }

    by_cluster: dict[str, list[dict]] = {}
    for summary in series_summaries:
        summary["cluster_avg_monthly_change"] = cluster_avg_monthly_change.get(summary["cluster"])
        by_cluster.setdefault(summary["cluster"], []).append(summary)

    for members in by_cluster.values():
        ordered = sorted(
            members,
            key=lambda item: (
                item.get("avg_monthly_change_since_mar2020") is None,
                -(item.get("avg_monthly_change_since_mar2020") or 0),
            ),
        )
        for rank, summary in enumerate(ordered, start=1):
            summary["rank_in_cluster"] = (
                rank if summary.get("avg_monthly_change_since_mar2020") is not None else None
            )

    summaries = [{key: summary.get(key) for key in JSON_SUMMARY_KEYS} for summary in series_summaries]
    return latest_period, summaries


def normalize_points(values: list[float], width: int, height: int) -> list[list[float]]:
    if not values:
        return []
    if len(values) == 1:
        return [[0.0, round(height / 2, 2)]]

    min_value = min(values)
    max_value = max(values)
    span = max_value - min_value
    x_step = width / (len(values) - 1)
    points: list[list[float]] = []
    for index, value in enumerate(values):
        x = round(index * x_step, 2)
        if span == 0:
            y = round(height / 2, 2)
        else:
            ratio = (value - min_value) / span
            y = round(height - (ratio * height), 2)
        points.append([x, y])
    return points


def build_sparkline(rows: list[dict]) -> dict[str, object]:
    # Match the local pipeline: sparkline values are read back from the CSV
    # text of the raw floats, then parsed again.
    tail_rows = rows[-SPARKLINE_WINDOW:]
    values = [float(str(row["value"])) for row in tail_rows]
    periods = [row["period_ym"] for row in tail_rows]
    points = normalize_points(values, SPARKLINE_WIDTH, SPARKLINE_HEIGHT)
    return {
        "window_months": len(tail_rows),
        "periods": periods,
        "values": values,
        "start_value": values[0],
        "end_value": values[-1],
        "min_value": min(values),
        "max_value": max(values),
        "delta_over_window": values[-1] - values[0],
        "is_up_from_start": values[-1] >= values[0],
        "width": SPARKLINE_WIDTH,
        "height": SPARKLINE_HEIGHT,
        "points": points,
        "svg_points": " ".join(f"{x},{y}" for x, y in points),
    }


def main() -> None:
    key = (os.environ.get("BLS_REGISTRATION_KEY") or os.environ.get("REGISTRATIONKEY") or "").strip()
    if not key:
        fail("BLS_REGISTRATION_KEY is not set.")

    series_id_to_name, series_id_to_cluster = load_series_config()
    series_ids = list(series_id_to_name)
    print(f"Loaded {len(series_ids)} series.")
    print("Fetching from BLS API...")
    try:
        raw_series = fetch_all_series(series_ids, key)
    except RuntimeError as exc:
        fail(str(exc))

    received = {
        str(series.get("seriesID", "")).strip(): series
        for series in raw_series
        if str(series.get("seriesID", "")).strip()
    }
    missing = [series_id for series_id in series_ids if series_id not in received]
    if missing:
        fail(f"BLS did not return {len(missing)} configured series: {', '.join(missing)}")
    print(f"Received {len(received)} series.")

    all_rows: list[dict] = []
    rows_by_series: dict[str, list[dict]] = {}
    for series_id in series_ids:
        material_name = series_id_to_name[series_id]
        processed = process_series(series_id, material_name, received[series_id].get("data", []))
        if not processed:
            fail(f"Series {series_id} returned no usable observations.")
        rows_by_series[series_id] = processed
        all_rows.extend(processed)

    all_rows.sort(key=lambda row: (row["series_id"], row["period_ym"]))
    latest_period, summaries = build_summaries(all_rows, series_id_to_cluster)

    updated_series: list[dict] = []
    for summary in summaries:
        series_copy = dict(summary)
        history = rows_by_series.get(str(series_copy["series_id"]), [])
        series_copy["sparkline_24m"] = build_sparkline(history) if history else None
        updated_series.append(series_copy)

    if len(updated_series) != len(series_ids):
        fail(f"Expected {len(series_ids)} series in the output, got {len(updated_series)}.")
    empty_sparklines = [item["series_id"] for item in updated_series if not item.get("sparkline_24m")]
    if empty_sparklines:
        fail(f"Missing sparklines for: {', '.join(empty_sparklines)}")

    payload = {
        "latest_period": latest_period,
        "source_json": "construction_bls_observations.json",
        "sparkline_window_months": SPARKLINE_WINDOW,
        "series": updated_series,
    }
    output_path = Path(os.environ["SPARKLINE_OUTPUT"]) if os.environ.get("SPARKLINE_OUTPUT") else OUTPUT_PATH
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Latest period: {latest_period}")
    print(f"Wrote {output_path}")


if __name__ == "__main__":
    main()
