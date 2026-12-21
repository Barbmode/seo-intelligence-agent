"""
SEO Data Gateway — Cloud Function (v10)
Thin proxy between the SEO Intelligence Agent and Google APIs + Notion.

Runs as the seo-agent-reader service account via Application Default
Credentials for Google APIs. The Notion integration token stays server-side
as an environment variable.

Auth: API key via x-api-key header, validated against GATEWAY_API_KEY env var.

v4 changes:
- Added 3-day windows for SC and GA4 (quick signals)
- Added SC device, sitemaps, pages modes
- Added GA4 sources-3d, landing-pages-3d, events, user-type modes
- Added try/except error handling on all SC and GA4 handlers

v5 changes:
- Added SC 7d-compare mode for property-level current vs prior week totals
- Kept grouped SC 7d and 90d modes for query/page analysis only

v6 changes:
- Added Notion trust-field support for methodology version, confidence, rollup inclusion, and notes
- Added sane defaults so new daily briefs populate the expanded SEO Briefings schema

v7 changes:
- Sanitized escaped markdown and `<br>` tags before Notion block conversion
- Converted markdown tables into bullet lists for cleaner Notion rendering
- Added basic inline markdown support for bold, italics, and code in Notion blocks

v8 changes:
- Added Run Mode, Action Keys, Agent Model, and Agent ID writeback fields
- Added compact Notion read helpers for future weekly rollups

v9 changes:
- Added idempotent SEO Actions writeback for weekly proposed actions
- Added compact SEO Actions read helper for weekly dedupe and suppression

v10 changes:
- Combined weekly/action endpoints with daily readback completeness checks
- Added small SEO Actions select aliases to tolerate agent wording drift
"""

import json
import os
import re
from datetime import datetime, timedelta

import functions_framework
import google.auth
import requests as http_requests
from google.analytics.data_v1beta import BetaAnalyticsDataClient
from google.analytics.data_v1beta.types import (
    DateRange,
    Dimension,
    Filter,
    FilterExpression,
    FilterExpressionList,
    Metric,
    RunReportRequest,
)
from googleapiclient.discovery import build

GA4_PROPERTY_ID = os.environ.get("GA4_PROPERTY_ID", "")
SC_SITE_URL = os.environ.get("SC_SITE_URL", "sc-domain:example.com")
CANONICAL_SITE_URL = os.environ.get("CANONICAL_SITE_URL", "https://example.com")
GATEWAY_API_KEY = os.environ.get("GATEWAY_API_KEY", "")
NOTION_API_KEY = os.environ.get("NOTION_API_KEY", "")
NOTION_BRIEFINGS_DB_ID = os.environ.get("NOTION_BRIEFINGS_DB_ID", "")
NOTION_ACTIONS_DB_ID = os.environ.get("NOTION_ACTIONS_DB_ID", "")
NOTION_VERSION = "2022-06-28"
NOTION_API_BASE = "https://api.notion.com/v1"
SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly", "https://www.googleapis.com/auth/analytics.readonly"]
VALID_BRIEFING_TYPES = {"Daily", "Weekly", "Monthly"}
VALID_RUN_MODES = {"Daily", "Weekly", "Monthly", "Expanded Monthly"}
VALID_BRIEFING_STATUSES = {"New", "Reviewed", "Actioned"}
VALID_METHODOLOGY_VERSIONS = {"legacy", "sc-first-v3"}
VALID_CONFIDENCE_LEVELS = {"Low", "Medium", "High"}
VALID_ACTION_TIERS = {"Daily", "Weekly", "Monthly"}
VALID_ACTION_LANES = {"Golf", "Baseball", "Hockey", "Pickleball", "Sitewide", "Technical", "Commerce", "Multi-lane"}
VALID_ACTION_TYPES = {
    "Content Refresh",
    "New Content",
    "Internal Link",
    "Metadata/CTR",
    "Technical SEO",
    "Indexation/Crawl",
    "Validation",
    "Monitoring",
}
VALID_ACTION_STATUSES = {"Proposed", "Accepted", "Rejected", "In Progress", "Needs Review", "Complete"}
VALID_EXPECTED_IMPACTS = {"Low", "Medium", "High"}
VALID_EFFORT_LEVELS = {"Low", "Medium", "High"}
VALID_ACTION_OUTCOMES = {"Pending", "Won", "Flat", "Lost", "Inconclusive"}
ACTION_SELECT_ALIASES = {
    "lane": {
        "Site-wide": "Sitewide",
        "Site wide": "Sitewide",
        "Site-Wide": "Sitewide",
        "Sitewide technical": "Sitewide",
        "Multi-lane": "Multi-lane",
    },
    "action_type": {
        "Manual Verification": "Validation",
        "Manual verification": "Validation",
        "Technical Audit": "Technical SEO",
        "Technical audit": "Technical SEO",
        "Technical": "Technical SEO",
        "Indexation": "Indexation/Crawl",
        "Crawl": "Indexation/Crawl",
    },
}
INTERNAL_TRAFFIC_FILTER_DATE = "2026-04-10"
INTERNAL_TRAFFIC_DISCLAIMER_TEMPLATE = ("---\n" "\u26a0\ufe0f **Data Notice:** GA4 data prior to {filter_date} may include internal " "testing traffic. An internal traffic filter was activated on {filter_date}. " "Interpret earlier metrics with caution.")
BRIEFING_NUMBER_FIELDS = {"priority_actions": "Priority Actions", "organic_clicks_7d": "Organic Clicks 7d", "avg_position": "Avg Position", "decay_alerts": "Decay Alerts", "content_briefs": "Content Briefs"}
BRIEFING_TEXT_FIELDS = {"action_keys": "Action Keys", "agent_model": "Agent Model", "agent_id": "Agent ID"}
ACTION_OPTIONAL_TEXT_FIELDS = {
    "hypothesis": "Hypothesis",
    "initiative_key": "Initiative Key",
    "execution_notes": "Execution Notes",
}
COMMERCE_EVENTS = {"view_item", "view_item_list", "add_to_cart", "begin_checkout"}
INLINE_MARKDOWN_PATTERN = re.compile(r"(\*\*[^*\n]+\*\*|__[^_\n]+__|\*[^*\n]+\*|_[^_\n]+_|`[^`\n]+`)")
MARKDOWN_ESCAPE_PATTERN = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|])")
_credentials = None


class NotionApiError(Exception):
    def __init__(self, payload):
        super().__init__("Notion API request failed")
        self.payload = payload


def _get_credentials():
    global _credentials
    if _credentials is None or (_credentials.expired if hasattr(_credentials, "expired") else False):
        _credentials, _ = google.auth.default(scopes=SCOPES)
    return _credentials


def _json_response(data, status=200):
    return (json.dumps(data, default=str), status, {"Content-Type": "application/json"})


def _error(msg, status=400):
    return _json_response({"error": msg}, status)


def _check_auth(request):
    if not GATEWAY_API_KEY:
        return _error("GATEWAY_API_KEY env var not set", 500)
    key = request.headers.get("x-api-key", "")
    if not key or key != GATEWAY_API_KEY:
        return _error("Unauthorized", 401)
    return None


def _rich_text_segments(text):
    if not text:
        return []
    return [{"type": "text", "text": {"content": text[i : i + 2000]}} for i in range(0, len(text), 2000)]


def _coerce_optional_string(data, field, max_length=4000):
    value = data.get(field, "")
    if value is None:
        return "", None
    if isinstance(value, list):
        items = []
        for item in value:
            if not isinstance(item, str):
                return None, _error(f"'{field}' list values must be strings", 400)
            item = item.strip()
            if item:
                items.append(item)
        value = "\n".join(items)
    if not isinstance(value, str):
        return None, _error(f"'{field}' must be a string or list of strings when provided", 400)
    value = value.strip()
    if len(value) > max_length:
        return None, _error(f"'{field}' must be {max_length} characters or fewer", 400)
    return value, None


def _normalize_notion_id(value, field):
    if not isinstance(value, str) or not value.strip():
        return None, _error(f"'{field}' is required and must be a Notion page ID or URL", 400)
    match = re.search(r"([0-9a-fA-F]{32}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", value)
    if not match:
        return None, _error(f"'{field}' must contain a Notion UUID", 400)
    raw = match.group(1).replace("-", "").lower()
    return f"{raw[0:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:32]}", None


def _annotated_rich_text_segments(text, annotations=None):
    if not text:
        return []
    annotation_payload = None
    if annotations:
        annotation_payload = {
            "bold": False,
            "italic": False,
            "strikethrough": False,
            "underline": False,
            "code": False,
            "color": "default",
        }
        annotation_payload.update(annotations)
    segments = []
    for i in range(0, len(text), 2000):
        segment = {"type": "text", "text": {"content": text[i : i + 2000]}}
        if annotation_payload:
            segment["annotations"] = annotation_payload
        segments.append(segment)
    return segments


def _inline_markdown_to_rich_text(text):
    segments = []
    for part in INLINE_MARKDOWN_PATTERN.split(text):
        if not part:
            continue
        annotations = None
        content = part
        if (part.startswith("**") and part.endswith("**")) or (part.startswith("__") and part.endswith("__")):
            content = part[2:-2]
            annotations = {"bold": True}
        elif (part.startswith("*") and part.endswith("*")) or (part.startswith("_") and part.endswith("_")):
            content = part[1:-1]
            annotations = {"italic": True}
        elif part.startswith("`") and part.endswith("`"):
            content = part[1:-1]
            annotations = {"code": True}
        segments.extend(_annotated_rich_text_segments(content, annotations))
    return segments


def _make_text_block(block_type, text):
    return {"object": "block", "type": block_type, block_type: {"rich_text": _inline_markdown_to_rich_text(text)}}


def _normalize_markdown_content(content):
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.replace("<br />", "\n").replace("<br/>", "\n").replace("<br>", "\n")
    normalized = MARKDOWN_ESCAPE_PATTERN.sub(r"\1", normalized)
    return normalized


def _split_markdown_table_row(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _is_markdown_table_separator(line):
    stripped = line.strip().strip("|")
    if not stripped:
        return False
    parts = [part.strip() for part in stripped.split("|")]
    return all(part and "-" in part and set(part) <= {"-", ":", " "} for part in parts)


def _markdown_table_to_blocks(lines, start_index):
    headers = _split_markdown_table_row(lines[start_index])
    blocks = []
    index = start_index + 2
    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped.startswith("|"):
            break
        row = _split_markdown_table_row(stripped)
        max_len = min(len(headers), len(row))
        parts = []
        for cell_index in range(max_len):
            header = headers[cell_index]
            value = row[cell_index]
            if header and value:
                parts.append(f"**{header}:** {value}")
        if parts:
            blocks.append(_make_text_block("bulleted_list_item", " | ".join(parts)))
        index += 1
    return blocks, index


def _markdown_to_notion_blocks(content):
    lines = _normalize_markdown_content(content).split("\n")
    blocks = []
    paragraph_lines = []

    def flush_paragraph():
        if not paragraph_lines:
            return
        text = "\n".join(paragraph_lines).strip()
        paragraph_lines.clear()
        if text:
            blocks.append(_make_text_block("paragraph", text))

    index = 0
    while index < len(lines):
        raw_line = lines[index]
        stripped = raw_line.strip()
        if not stripped:
            flush_paragraph()
            index += 1
            continue
        if index + 1 < len(lines) and stripped.startswith("|") and _is_markdown_table_separator(lines[index + 1]):
            flush_paragraph()
            table_blocks, next_index = _markdown_table_to_blocks(lines, index)
            blocks.extend(table_blocks)
            index = next_index
            continue
        if stripped == "---":
            flush_paragraph()
            blocks.append({"object": "block", "type": "divider", "divider": {}})
            index += 1
            continue
        if stripped.startswith("### "):
            flush_paragraph()
            heading = stripped[4:].strip()
            if heading:
                blocks.append(_make_text_block("heading_3", heading))
            index += 1
            continue
        if stripped.startswith("## "):
            flush_paragraph()
            heading = stripped[3:].strip()
            if heading:
                blocks.append(_make_text_block("heading_2", heading))
            index += 1
            continue
        if stripped.startswith("- "):
            flush_paragraph()
            item = stripped[2:].strip()
            if item:
                blocks.append(_make_text_block("bulleted_list_item", item))
            index += 1
            continue
        paragraph_lines.append(stripped)
        index += 1
    flush_paragraph()
    return blocks


def _sc_client():
    return build("searchconsole", "v1", credentials=_get_credentials())


def _extract_sc_totals(result):
    rows = result.get("rows", [])
    if not rows:
        return {"clicks": 0, "impressions": 0, "ctr": 0, "position": 0}

    row = rows[0]
    return {
        "clicks": row.get("clicks", 0),
        "impressions": row.get("impressions", 0),
        "ctr": row.get("ctr", 0),
        "position": row.get("position", 0),
    }


def handle_search_console(request):
    mode = request.args.get("mode", "7d")
    site_url = request.args.get("site_url", SC_SITE_URL)
    today = datetime.utcnow().date()

    if mode == "3d":
        try:
            start = (today - timedelta(days=3)).isoformat()
            end = (today - timedelta(days=1)).isoformat()
            body = {"startDate": start, "endDate": end, "dimensions": ["query", "page", "date"], "rowLimit": 5000, "dataState": "all"}
            result = _sc_client().searchanalytics().query(siteUrl=site_url, body=body).execute()
            return _json_response({"mode": "3d", "site_url": site_url, "start_date": start, "end_date": end, "row_count": len(result.get("rows", [])), "rows": result.get("rows", [])})
        except Exception as exc:
            return _json_response({"error": f"Search Console API error: {exc}", "mode": "3d"}, 502)

    if mode == "7d-compare":
        try:
            client = _sc_client()
            current_start = (today - timedelta(days=7)).isoformat()
            current_end = (today - timedelta(days=1)).isoformat()
            previous_start = (today - timedelta(days=14)).isoformat()
            previous_end = (today - timedelta(days=8)).isoformat()

            current_result = client.searchanalytics().query(
                siteUrl=site_url,
                body={"startDate": current_start, "endDate": current_end, "dataState": "final"},
            ).execute()
            previous_result = client.searchanalytics().query(
                siteUrl=site_url,
                body={"startDate": previous_start, "endDate": previous_end, "dataState": "final"},
            ).execute()

            return _json_response(
                {
                    "mode": "7d-compare",
                    "site_url": site_url,
                    "data_state": "final",
                    "dimensions": [],
                    "current_period": {
                        "start_date": current_start,
                        "end_date": current_end,
                        "totals": _extract_sc_totals(current_result),
                    },
                    "previous_period": {
                        "start_date": previous_start,
                        "end_date": previous_end,
                        "totals": _extract_sc_totals(previous_result),
                    },
                }
            )
        except Exception as exc:
            return _json_response({"error": f"Search Console API error: {exc}", "mode": "7d-compare"}, 502)

    if mode == "7d":
        try:
            start = (today - timedelta(days=7)).isoformat()
            end = (today - timedelta(days=1)).isoformat()
            body = {"startDate": start, "endDate": end, "dimensions": ["query", "page", "date"], "rowLimit": 5000, "dataState": "final"}
            result = _sc_client().searchanalytics().query(siteUrl=site_url, body=body).execute()
            return _json_response({"mode": "7d", "site_url": site_url, "start_date": start, "end_date": end, "row_count": len(result.get("rows", [])), "rows": result.get("rows", [])})
        except Exception as exc:
            return _json_response({"error": f"Search Console API error: {exc}", "mode": "7d"}, 502)

    if mode == "90d":
        try:
            start = (today - timedelta(days=90)).isoformat()
            end = (today - timedelta(days=1)).isoformat()
            body = {"startDate": start, "endDate": end, "dimensions": ["query", "date"], "rowLimit": 10000, "dataState": "final"}
            result = _sc_client().searchanalytics().query(siteUrl=site_url, body=body).execute()
            return _json_response({"mode": "90d", "site_url": site_url, "start_date": start, "end_date": end, "row_count": len(result.get("rows", [])), "rows": result.get("rows", [])})
        except Exception as exc:
            return _json_response({"error": f"Search Console API error: {exc}", "mode": "90d"}, 502)

    if mode == "keywords":
        try:
            start = (today - timedelta(days=28)).isoformat()
            end = (today - timedelta(days=1)).isoformat()
            body = {"startDate": start, "endDate": end, "dimensions": ["query"], "rowLimit": 500, "dataState": "final"}
            result = _sc_client().searchanalytics().query(siteUrl=site_url, body=body).execute()
            return _json_response({"mode": "keywords", "site_url": site_url, "start_date": start, "end_date": end, "row_count": len(result.get("rows", [])), "rows": result.get("rows", [])})
        except Exception as exc:
            return _json_response({"error": f"Search Console API error: {exc}", "mode": "keywords"}, 502)

    if mode == "device":
        try:
            start = (today - timedelta(days=7)).isoformat()
            end = (today - timedelta(days=1)).isoformat()
            body = {"startDate": start, "endDate": end, "dimensions": ["device", "query"], "rowLimit": 5000, "dataState": "final"}
            result = _sc_client().searchanalytics().query(siteUrl=site_url, body=body).execute()
            return _json_response({"mode": "device", "site_url": site_url, "start_date": start, "end_date": end, "row_count": len(result.get("rows", [])), "rows": result.get("rows", [])})
        except Exception as exc:
            return _json_response({"error": f"Search Console API error: {exc}", "mode": "device"}, 502)

    if mode == "pages":
        try:
            start = (today - timedelta(days=7)).isoformat()
            end = (today - timedelta(days=1)).isoformat()
            body = {"startDate": start, "endDate": end, "dimensions": ["page"], "rowLimit": 500, "dataState": "final"}
            result = _sc_client().searchanalytics().query(siteUrl=site_url, body=body).execute()
            return _json_response({"mode": "pages", "site_url": site_url, "start_date": start, "end_date": end, "row_count": len(result.get("rows", [])), "rows": result.get("rows", [])})
        except Exception as exc:
            return _json_response({"error": f"Search Console API error: {exc}", "mode": "pages"}, 502)

    if mode == "sitemaps":
        try:
            result = _sc_client().sitemaps().list(siteUrl=site_url).execute()
            return _json_response({"mode": "sitemaps", "site_url": site_url, "sitemaps": result.get("sitemap", [])})
        except Exception as exc:
            return _json_response({"error": f"Search Console API error: {exc}", "mode": "sitemaps"}, 502)

    if mode == "sites":
        try:
            result = _sc_client().sites().list().execute()
            return _json_response({"mode": "sites", "sites": result.get("siteEntry", [])})
        except Exception as exc:
            return _json_response({"error": f"Search Console API error: {exc}", "mode": "sites"}, 502)

    return _error(f"Unknown mode: {mode}. Use: 3d, 7d-compare, 7d, 90d, keywords, pages, device, sitemaps, sites")


def _ga4_client():
    return BetaAnalyticsDataClient(credentials=_get_credentials())


def _run_ga4_report(dimensions, metrics, start_date, end_date, dimension_filter=None):
    client = _ga4_client()
    req = RunReportRequest(property=f"properties/{GA4_PROPERTY_ID}", date_ranges=[DateRange(start_date=start_date, end_date=end_date)], dimensions=[Dimension(name=d) for d in dimensions], metrics=[Metric(name=m) for m in metrics], dimension_filter=dimension_filter, limit=10000)
    response = client.run_report(req)
    rows = []
    for row in response.rows:
        result = {}
        for i, dim in enumerate(dimensions):
            result[dim] = row.dimension_values[i].value
        for i, met in enumerate(metrics):
            result[met] = row.metric_values[i].value
        rows.append(result)
    return rows


def handle_ga4(request):
    mode = request.args.get("mode", "7d")
    today = datetime.utcnow().date()
    standard_metrics = ["sessions", "engagedSessions", "screenPageViews", "averageSessionDuration", "bounceRate", "engagementRate"]
    source_metrics = ["sessions", "engagedSessions", "screenPageViews", "engagementRate"]

    if mode == "3d":
        try:
            start = (today - timedelta(days=3)).isoformat()
            end = (today - timedelta(days=1)).isoformat()
            rows = _run_ga4_report(["pagePath", "date"], standard_metrics, start, end)
            return _json_response({"mode": "3d", "property_id": GA4_PROPERTY_ID, "period": {"start": start, "end": end}, "rows": rows})
        except Exception as exc:
            return _json_response({"error": f"GA4 API error: {exc}", "mode": "3d"}, 502)

    if mode == "7d":
        try:
            start = (today - timedelta(days=7)).isoformat()
            end = (today - timedelta(days=1)).isoformat()
            prev_start = (today - timedelta(days=14)).isoformat()
            prev_end = (today - timedelta(days=8)).isoformat()
            current = _run_ga4_report(["pagePath", "date"], standard_metrics, start, end)
            previous = _run_ga4_report(["pagePath", "date"], standard_metrics, prev_start, prev_end)
            return _json_response({"mode": "7d", "property_id": GA4_PROPERTY_ID, "current_period": {"start": start, "end": end, "rows": current}, "previous_period": {"start": prev_start, "end": prev_end, "rows": previous}})
        except Exception as exc:
            return _json_response({"error": f"GA4 API error: {exc}", "mode": "7d"}, 502)

    if mode == "sources":
        try:
            start = (today - timedelta(days=7)).isoformat()
            end = (today - timedelta(days=1)).isoformat()
            prev_start = (today - timedelta(days=14)).isoformat()
            prev_end = (today - timedelta(days=8)).isoformat()
            current = _run_ga4_report(["sessionSource", "sessionMedium"], source_metrics, start, end)
            previous = _run_ga4_report(["sessionSource", "sessionMedium"], source_metrics, prev_start, prev_end)
            return _json_response({"mode": "sources", "property_id": GA4_PROPERTY_ID, "current_period": {"start": start, "end": end, "rows": current}, "previous_period": {"start": prev_start, "end": prev_end, "rows": previous}})
        except Exception as exc:
            return _json_response({"error": f"GA4 API error: {exc}", "mode": "sources"}, 502)

    if mode == "sources-3d":
        try:
            start = (today - timedelta(days=3)).isoformat()
            end = (today - timedelta(days=1)).isoformat()
            rows = _run_ga4_report(["sessionSource", "sessionMedium"], source_metrics, start, end)
            return _json_response({"mode": "sources-3d", "property_id": GA4_PROPERTY_ID, "period": {"start": start, "end": end}, "rows": rows})
        except Exception as exc:
            return _json_response({"error": f"GA4 API error: {exc}", "mode": "sources-3d"}, 502)

    if mode == "landing-pages":
        try:
            start = (today - timedelta(days=7)).isoformat()
            end = (today - timedelta(days=1)).isoformat()
            rows = _run_ga4_report(["landingPagePlusQueryString"], standard_metrics, start, end)
            return _json_response({"mode": "landing-pages", "property_id": GA4_PROPERTY_ID, "period": {"start": start, "end": end}, "rows": rows})
        except Exception as exc:
            return _json_response({"error": f"GA4 API error: {exc}", "mode": "landing-pages"}, 502)

    if mode == "landing-pages-3d":
        try:
            start = (today - timedelta(days=3)).isoformat()
            end = (today - timedelta(days=1)).isoformat()
            rows = _run_ga4_report(["landingPagePlusQueryString"], standard_metrics, start, end)
            return _json_response({"mode": "landing-pages-3d", "property_id": GA4_PROPERTY_ID, "period": {"start": start, "end": end}, "rows": rows})
        except Exception as exc:
            return _json_response({"error": f"GA4 API error: {exc}", "mode": "landing-pages-3d"}, 502)

    if mode == "events":
        try:
            start = (today - timedelta(days=7)).isoformat()
            end = (today - timedelta(days=1)).isoformat()
            event_filter = FilterExpression(or_group=FilterExpressionList(expressions=[FilterExpression(filter=Filter(field_name="eventName", string_filter=Filter.StringFilter(match_type=Filter.StringFilter.MatchType.EXACT, value=ev))) for ev in sorted(COMMERCE_EVENTS)]))
            rows = _run_ga4_report(["eventName", "pagePath"], ["eventCount", "sessions"], start, end, dimension_filter=event_filter)
            return _json_response({"mode": "events", "property_id": GA4_PROPERTY_ID, "period": {"start": start, "end": end}, "filtered_events": sorted(COMMERCE_EVENTS), "rows": rows})
        except Exception as exc:
            return _json_response({"error": f"GA4 API error: {exc}", "mode": "events"}, 502)

    if mode == "user-type":
        try:
            start = (today - timedelta(days=7)).isoformat()
            end = (today - timedelta(days=1)).isoformat()
            rows = _run_ga4_report(["newVsReturning"], ["sessions", "engagedSessions", "engagementRate", "averageSessionDuration"], start, end)
            return _json_response({"mode": "user-type", "property_id": GA4_PROPERTY_ID, "period": {"start": start, "end": end}, "rows": rows})
        except Exception as exc:
            return _json_response({"error": f"GA4 API error: {exc}", "mode": "user-type"}, 502)

    return _error(f"Unknown mode: {mode}. Use: 3d, 7d, sources, sources-3d, landing-pages, landing-pages-3d, events, user-type")


def _notion_headers():
    return {"Authorization": f"Bearer {NOTION_API_KEY}", "Content-Type": "application/json", "Notion-Version": NOTION_VERSION}


def _sanitize_notion_error(response):
    try:
        body = response.json()
    except ValueError:
        body = response.text[:2000]
    return {"status_code": response.status_code, "body": body}


def _notion_request(method, path, payload=None, params=None):
    try:
        response = http_requests.request(method, f"{NOTION_API_BASE}{path}", headers=_notion_headers(), json=payload, params=params, timeout=30)
    except http_requests.RequestException as exc:
        raise NotionApiError({"message": f"Network error: {exc}"}) from exc
    if not response.ok:
        raise NotionApiError(_sanitize_notion_error(response))
    if not response.content:
        return {}
    try:
        return response.json()
    except ValueError:
        return {}


def _validate_write_briefing_payload(request):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, _error("Request body must be a JSON object", 400)

    def require_string(field):
        value = data.get(field)
        if not isinstance(value, str) or not value.strip():
            return None, _error(f"'{field}' is required and must be a non-empty string", 400)
        return value.strip(), None

    name, err = require_string("name")
    if err:
        return None, err
    date_value, err = require_string("date")
    if err:
        return None, err
    content, err = require_string("content")
    if err:
        return None, err
    try:
        datetime.strptime(date_value, "%Y-%m-%d")
    except ValueError:
        return None, _error("'date' must be an ISO date in YYYY-MM-DD format", 400)
    briefing_type = data.get("type", "Daily")
    if not isinstance(briefing_type, str) or briefing_type not in VALID_BRIEFING_TYPES:
        return None, _error("'type' must be one of: Daily, Weekly, Monthly", 400)
    run_mode = data.get("run_mode", briefing_type if briefing_type in VALID_RUN_MODES else "Daily")
    if not isinstance(run_mode, str) or run_mode not in VALID_RUN_MODES:
        return None, _error("'run_mode' must be one of: Daily, Weekly, Monthly, Expanded Monthly", 400)
    status = data.get("status", "New")
    if not isinstance(status, str) or status not in VALID_BRIEFING_STATUSES:
        return None, _error("'status' must be one of: New, Reviewed, Actioned", 400)
    summary = data.get("summary", "")
    if summary is None:
        summary = ""
    if not isinstance(summary, str):
        return None, _error("'summary' must be a string when provided", 400)
    summary = summary.strip()
    if len(summary) > 2000:
        return None, _error("'summary' must be 2000 characters or fewer", 400)

    methodology_version = data.get("methodology_version", "sc-first-v3")
    if not isinstance(methodology_version, str) or methodology_version not in VALID_METHODOLOGY_VERSIONS:
        return None, _error("'methodology_version' must be one of: legacy, sc-first-v3", 400)

    confidence = data.get("confidence", "Medium")
    if not isinstance(confidence, str) or confidence not in VALID_CONFIDENCE_LEVELS:
        return None, _error("'confidence' must be one of: Low, Medium, High", 400)

    use_in_rollups = data.get("use_in_rollups")
    if use_in_rollups is None:
        use_in_rollups = methodology_version != "legacy"
    if not isinstance(use_in_rollups, bool):
        return None, _error("'use_in_rollups' must be a boolean when provided", 400)

    notes = data.get("notes", "")
    if notes is None:
        notes = ""
    if not isinstance(notes, str):
        return None, _error("'notes' must be a string when provided", 400)
    notes = notes.strip()
    if len(notes) > 2000:
        return None, _error("'notes' must be 2000 characters or fewer", 400)

    text_fields = {}
    for field in BRIEFING_TEXT_FIELDS:
        value, err = _coerce_optional_string(data, field)
        if err:
            return None, err
        text_fields[field] = value

    normalized = {
        "name": name,
        "date": date_value,
        "type": briefing_type,
        "run_mode": run_mode,
        "status": status,
        "summary": summary,
        "content": content,
        "methodology_version": methodology_version,
        "confidence": confidence,
        "use_in_rollups": use_in_rollups,
        "notes": notes,
    }
    normalized.update(text_fields)
    for field in BRIEFING_NUMBER_FIELDS:
        value = data.get(field)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))):
            return None, _error(f"'{field}' must be numeric when provided", 400)
        normalized[field] = value
    return normalized, None


def _build_briefing_properties(payload):
    properties = {
        "Name": {"title": _rich_text_segments(payload["name"])},
        "Date": {"date": {"start": payload["date"]}},
        "Type": {"select": {"name": payload["type"]}},
        "Run Mode": {"select": {"name": payload["run_mode"]}},
        "Status": {"select": {"name": payload["status"]}},
        "Summary": {"rich_text": _rich_text_segments(payload["summary"])},
        "Methodology Version": {"select": {"name": payload["methodology_version"]}},
        "Confidence": {"select": {"name": payload["confidence"]}},
        "Use In Rollups": {"checkbox": payload["use_in_rollups"]},
        "Notes": {"rich_text": _rich_text_segments(payload["notes"])},
    }
    for field, notion_name in BRIEFING_NUMBER_FIELDS.items():
        properties[notion_name] = {"number": payload[field]}
    for field, notion_name in BRIEFING_TEXT_FIELDS.items():
        properties[notion_name] = {"rich_text": _rich_text_segments(payload[field])}
    return properties


def _validate_select_value(data, field, allowed_values, default=None, aliases=None):
    value = data.get(field, default)
    if isinstance(value, str):
        value = value.strip()
        value = (aliases or {}).get(value, value)
    if not isinstance(value, str) or value not in allowed_values:
        return None, _error(f"'{field}' must be one of: {', '.join(sorted(allowed_values))}", 400)
    return value, None


def _validate_optional_date(data, field):
    value = data.get(field)
    if value is None or value == "":
        return None, None
    if not isinstance(value, str):
        return None, _error(f"'{field}' must be an ISO date in YYYY-MM-DD format", 400)
    value = value.strip()
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return None, _error(f"'{field}' must be an ISO date in YYYY-MM-DD format", 400)
    return value, None


def _validate_write_action_payload(request):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, _error("Request body must be a JSON object", 400)

    def require_string(field, max_length=4000):
        value = data.get(field)
        if not isinstance(value, str) or not value.strip():
            return None, _error(f"'{field}' is required and must be a non-empty string", 400)
        value = value.strip()
        if len(value) > max_length:
            return None, _error(f"'{field}' must be {max_length} characters or fewer", 400)
        return value, None

    action, err = require_string("action", max_length=2000)
    if err:
        return None, err
    action_key, err = require_string("action_key", max_length=500)
    if err:
        return None, err

    source_briefing_raw = data.get("source_briefing_id") or data.get("source_briefing_url")
    source_briefing_id, err = _normalize_notion_id(source_briefing_raw, "source_briefing_id")
    if err:
        return None, err

    tier, err = _validate_select_value(data, "tier", VALID_ACTION_TIERS, default="Weekly")
    if err:
        return None, err
    lane, err = _validate_select_value(data, "lane", VALID_ACTION_LANES, default="Sitewide", aliases=ACTION_SELECT_ALIASES["lane"])
    if err:
        return None, err
    action_type, err = _validate_select_value(data, "action_type", VALID_ACTION_TYPES, default="Validation", aliases=ACTION_SELECT_ALIASES["action_type"])
    if err:
        return None, err
    confidence, err = _validate_select_value(data, "confidence", VALID_CONFIDENCE_LEVELS, default="Medium")
    if err:
        return None, err
    expected_impact, err = _validate_select_value(data, "expected_impact", VALID_EXPECTED_IMPACTS, default="Medium")
    if err:
        return None, err
    effort, err = _validate_select_value(data, "effort", VALID_EFFORT_LEVELS, default="Medium")
    if err:
        return None, err
    status, err = _validate_select_value(data, "status", VALID_ACTION_STATUSES, default="Proposed")
    if err:
        return None, err

    outcome = data.get("outcome")
    if outcome is not None and outcome != "":
        outcome, err = _validate_select_value(data, "outcome", VALID_ACTION_OUTCOMES)
        if err:
            return None, err

    page_url, err = _coerce_optional_string(data, "page_url", max_length=2000)
    if err:
        return None, err
    if page_url.startswith("/"):
        page_url = f"{CANONICAL_SITE_URL.rstrip('/')}{page_url}"
    if page_url and not re.match(r"^https?://", page_url):
        return None, _error("'page_url' must be an absolute http(s) URL when provided", 400)

    optional_text = {}
    for field in ACTION_OPTIONAL_TEXT_FIELDS:
        value, err = _coerce_optional_string(data, field)
        if err:
            return None, err
        optional_text[field] = value

    action_notes = {}
    for field in ("originating_section", "evidence", "why_now", "expected_impact_mechanism", "next_step", "suppression_rule", "content"):
        max_length = 10000 if field == "content" else 4000
        value, err = _coerce_optional_string(data, field, max_length=max_length)
        if err:
            return None, err
        action_notes[field] = value

    date_fields = {}
    for field in ("decision_date", "review_date", "completed_date"):
        value, err = _validate_optional_date(data, field)
        if err:
            return None, err
        date_fields[field] = value

    owner_ids = data.get("owner_ids", [])
    if owner_ids is None:
        owner_ids = []
    if not isinstance(owner_ids, list) or any(not isinstance(owner_id, str) or not owner_id.strip() for owner_id in owner_ids):
        return None, _error("'owner_ids' must be a list of Notion user IDs when provided", 400)

    normalized = {
        "action": action,
        "action_key": action_key,
        "source_briefing_id": source_briefing_id,
        "tier": tier,
        "lane": lane,
        "action_type": action_type,
        "confidence": confidence,
        "expected_impact": expected_impact,
        "effort": effort,
        "status": status,
        "outcome": outcome,
        "page_url": page_url,
        "owner_ids": [owner_id.strip() for owner_id in owner_ids],
    }
    normalized.update(optional_text)
    normalized.update(action_notes)
    normalized.update(date_fields)
    return normalized, None


def _property_relation_ids(page, name):
    relation = _page_property(page, name).get("relation", [])
    if not isinstance(relation, list):
        return []
    return [item.get("id") for item in relation if isinstance(item, dict) and item.get("id")]


def _build_action_content(payload):
    if payload["content"]:
        return payload["content"]
    lines = [
        "## Weekly Action Context",
        f"- Action Key: `{payload['action_key']}`",
        f"- Tier: {payload['tier']}",
        f"- Lane: {payload['lane']}",
        f"- Action Type: {payload['action_type']}",
        f"- Confidence: {payload['confidence']}",
        f"- Expected Impact: {payload['expected_impact']}",
        f"- Effort: {payload['effort']}",
    ]
    if payload["originating_section"]:
        lines.append(f"- Originating Section: {payload['originating_section']}")
    if payload["page_url"]:
        lines.append(f"- Page/URL: {payload['page_url']}")
    sections = [
        ("Evidence", payload["evidence"]),
        ("Why Now", payload["why_now"]),
        ("Hypothesis", payload["hypothesis"]),
        ("Expected Impact Mechanism", payload["expected_impact_mechanism"]),
        ("Next Step", payload["next_step"]),
        ("Suppression or Review Rule", payload["suppression_rule"]),
    ]
    for title, value in sections:
        if value:
            lines.extend(["", f"## {title}", value])
    return "\n".join(lines)


def _build_action_properties(payload, existing_page=None):
    status = payload["status"]
    if existing_page and status == "Proposed":
        existing_status = _property_select(existing_page, "Status")
        if existing_status and existing_status != "Proposed":
            status = existing_status

    source_ids = [payload["source_briefing_id"]]
    if existing_page:
        source_ids = sorted(set(_property_relation_ids(existing_page, "Source Briefing") + source_ids))

    properties = {
        "Action": {"title": _rich_text_segments(payload["action"])},
        "Action Key": {"rich_text": _rich_text_segments(payload["action_key"])},
        "Source Briefing": {"relation": [{"id": page_id} for page_id in source_ids]},
        "Tier": {"select": {"name": payload["tier"]}},
        "Lane": {"select": {"name": payload["lane"]}},
        "Action Type": {"select": {"name": payload["action_type"]}},
        "Confidence": {"select": {"name": payload["confidence"]}},
        "Expected Impact": {"select": {"name": payload["expected_impact"]}},
        "Effort": {"select": {"name": payload["effort"]}},
        "Status": {"select": {"name": status}},
    }
    if payload["hypothesis"] or not existing_page:
        properties["Hypothesis"] = {"rich_text": _rich_text_segments(payload["hypothesis"])}
    if payload["execution_notes"] or not existing_page:
        properties["Execution Notes"] = {"rich_text": _rich_text_segments(payload["execution_notes"])}
    if payload["page_url"]:
        properties["Page/URL"] = {"url": payload["page_url"]}
    if payload["initiative_key"]:
        properties["Initiative Key"] = {"rich_text": _rich_text_segments(payload["initiative_key"])}
    if payload["outcome"]:
        properties["Outcome"] = {"select": {"name": payload["outcome"]}}
    if payload["owner_ids"]:
        properties["Owner"] = {"people": [{"id": owner_id} for owner_id in payload["owner_ids"]]}
    for payload_name, notion_name in (
        ("decision_date", "Decision Date"),
        ("review_date", "Review Date"),
        ("completed_date", "Completed Date"),
    ):
        if payload[payload_name]:
            properties[notion_name] = {"date": {"start": payload[payload_name]}}
    return properties


def _find_existing_action(action_key):
    result = _notion_request(
        "POST",
        f"/databases/{NOTION_ACTIONS_DB_ID}/query",
        payload={
            "page_size": 1,
            "filter": {"property": "Action Key", "rich_text": {"equals": action_key}},
        },
    )
    results = result.get("results", [])
    return results[0] if results else None


def _should_add_disclaimer(briefing_date):
    briefing_day = datetime.strptime(briefing_date, "%Y-%m-%d").date()
    filter_day = datetime.strptime(INTERNAL_TRAFFIC_FILTER_DATE, "%Y-%m-%d").date()
    return briefing_day <= filter_day + timedelta(days=7)


def _find_existing_briefing(date_value, briefing_type, run_mode):
    filters = [{"property": "Date", "date": {"equals": date_value}}, {"property": "Type", "select": {"equals": briefing_type}}]
    if run_mode != briefing_type:
        filters.append({"property": "Run Mode", "select": {"equals": run_mode}})
    result = _notion_request("POST", f"/databases/{NOTION_BRIEFINGS_DB_ID}/query", payload={"page_size": 1, "filter": {"and": filters}})
    results = result.get("results", [])
    return results[0] if results else None


def _plain_text(rich_text):
    if not isinstance(rich_text, list):
        return ""
    return "".join(part.get("plain_text", "") for part in rich_text if isinstance(part, dict))


def _page_property(page, name):
    return page.get("properties", {}).get(name, {})


def _property_title(page, name):
    return _plain_text(_page_property(page, name).get("title", []))


def _property_text(page, name):
    return _plain_text(_page_property(page, name).get("rich_text", []))


def _property_select(page, name):
    select_value = _page_property(page, name).get("select")
    if isinstance(select_value, dict):
        return select_value.get("name")
    return None


def _property_number(page, name):
    value = _page_property(page, name).get("number")
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _property_checkbox(page, name):
    value = _page_property(page, name).get("checkbox")
    return value if isinstance(value, bool) else None


def _property_url(page, name):
    value = _page_property(page, name).get("url")
    return value if isinstance(value, str) else None


def _property_date_start(page, name):
    date_value = _page_property(page, name).get("date")
    if isinstance(date_value, dict):
        return date_value.get("start")
    return None


def _block_plain_text(block):
    block_type = block.get("type")
    if not block_type:
        return ""
    value = block.get(block_type, {})
    return _plain_text(value.get("rich_text", []))


def _briefing_content_checks(page_id):
    blocks = _list_child_blocks(page_id)
    headings = []
    section_numbers = []
    first_text = ""
    for block in blocks:
        text = _block_plain_text(block)
        if text and not first_text:
            first_text = text
        if block.get("type") in {"heading_1", "heading_2", "heading_3"} and text:
            headings.append(text)
            match = re.match(r"Section\s+(\d+)\b", text, re.IGNORECASE)
            if match:
                section_numbers.append(int(match.group(1)))
    unique_sections = sorted(set(section_numbers))
    missing_sections = [number for number in range(12) if number not in unique_sections]
    return {
        "child_block_count": len(blocks),
        "first_text": first_text,
        "headings": headings[:20],
        "section_numbers": unique_sections,
        "missing_sections": missing_sections,
        "has_all_sections": not missing_sections,
    }


def _compact_briefing(page, include_content_checks=False):
    compact = {
        "page_id": page.get("id"),
        "url": page.get("url"),
        "created_time": page.get("created_time"),
        "last_edited_time": page.get("last_edited_time"),
        "name": _property_title(page, "Name"),
        "date": _property_date_start(page, "Date"),
        "type": _property_select(page, "Type"),
        "run_mode": _property_select(page, "Run Mode"),
        "status": _property_select(page, "Status"),
        "summary": _property_text(page, "Summary"),
        "methodology_version": _property_select(page, "Methodology Version"),
        "confidence": _property_select(page, "Confidence"),
        "use_in_rollups": _property_checkbox(page, "Use In Rollups"),
        "priority_actions": _property_number(page, "Priority Actions"),
        "decay_alerts": _property_number(page, "Decay Alerts"),
        "content_briefs": _property_number(page, "Content Briefs"),
        "organic_clicks_7d": _property_number(page, "Organic Clicks 7d"),
        "avg_position": _property_number(page, "Avg Position"),
        "action_keys": _property_text(page, "Action Keys"),
        "agent_model": _property_text(page, "Agent Model"),
        "agent_id": _property_text(page, "Agent ID"),
    }
    if include_content_checks and page.get("id"):
        compact["content_checks"] = _briefing_content_checks(page["id"])
    return compact


def _compact_action(page):
    return {
        "page_id": page.get("id"),
        "url": page.get("url"),
        "action": _property_title(page, "Action"),
        "action_key": _property_text(page, "Action Key"),
        "tier": _property_select(page, "Tier"),
        "lane": _property_select(page, "Lane"),
        "action_type": _property_select(page, "Action Type"),
        "status": _property_select(page, "Status"),
        "confidence": _property_select(page, "Confidence"),
        "expected_impact": _property_select(page, "Expected Impact"),
        "effort": _property_select(page, "Effort"),
        "outcome": _property_select(page, "Outcome"),
        "page_url": _property_url(page, "Page/URL"),
        "hypothesis": _property_text(page, "Hypothesis"),
        "execution_notes": _property_text(page, "Execution Notes"),
        "initiative_key": _property_text(page, "Initiative Key"),
        "source_briefing_ids": _property_relation_ids(page, "Source Briefing"),
        "decision_date": _property_date_start(page, "Decision Date"),
        "review_date": _property_date_start(page, "Review Date"),
        "completed_date": _property_date_start(page, "Completed Date"),
    }


def _parse_int_arg(request, name, default, minimum, maximum):
    raw_value = request.args.get(name, str(default))
    try:
        value = int(raw_value)
    except (TypeError, ValueError):
        return None, _error(f"'{name}' must be an integer", 400)
    if value < minimum or value > maximum:
        return None, _error(f"'{name}' must be between {minimum} and {maximum}", 400)
    return value, None


def _query_briefings(filters, page_size=10):
    return _notion_request(
        "POST",
        f"/databases/{NOTION_BRIEFINGS_DB_ID}/query",
        payload={
            "page_size": page_size,
            "filter": {"and": filters},
            "sorts": [{"property": "Date", "direction": "descending"}],
        },
    )


def _query_actions(filters=None, page_size=25):
    payload = {"page_size": page_size}
    if filters:
        payload["filter"] = {"and": filters}
    return _notion_request("POST", f"/databases/{NOTION_ACTIONS_DB_ID}/query", payload=payload)


def handle_notion_read_compact_dailies(request):
    if request.method != "GET":
        return _error("Method not allowed. Use GET for /notion/read-compact-dailies", 405)
    if not NOTION_API_KEY:
        return _error("NOTION_API_KEY env var not set", 500)
    days, err = _parse_int_arg(request, "days", 14, 1, 90)
    if err:
        return err
    limit, err = _parse_int_arg(request, "limit", min(days, 30), 1, 100)
    if err:
        return err
    include_content_checks = request.args.get("include_content_checks", "").lower() in {"1", "true", "yes"}
    start_date = (datetime.utcnow().date() - timedelta(days=days - 1)).isoformat()
    filters = [
        {"property": "Date", "date": {"on_or_after": start_date}},
        {"property": "Type", "select": {"equals": "Daily"}},
        {"property": "Methodology Version", "select": {"equals": "sc-first-v3"}},
        {"property": "Use In Rollups", "checkbox": {"equals": True}},
    ]
    try:
        result = _query_briefings(filters, page_size=limit)
        briefings = [_compact_briefing(page, include_content_checks=include_content_checks) for page in result.get("results", [])]
        return _json_response({"days": days, "start_date": start_date, "count": len(briefings), "briefings": briefings})
    except NotionApiError as exc:
        return _json_response({"error": "Notion API request failed", "details": exc.payload}, 502)


def handle_notion_read_previous_weekly(request):
    if request.method != "GET":
        return _error("Method not allowed. Use GET for /notion/read-previous-weekly", 405)
    if not NOTION_API_KEY:
        return _error("NOTION_API_KEY env var not set", 500)
    run_mode = request.args.get("run_mode", "Weekly")
    if run_mode not in VALID_RUN_MODES and run_mode != "any":
        return _error("'run_mode' must be one of: Daily, Weekly, Monthly, Expanded Monthly, any", 400)
    filters = [
        {"property": "Type", "select": {"equals": "Weekly"}},
        {"property": "Use In Rollups", "checkbox": {"equals": True}},
    ]
    if run_mode != "any":
        filters.append({"property": "Run Mode", "select": {"equals": run_mode}})
    before = request.args.get("before")
    if before:
        try:
            datetime.strptime(before, "%Y-%m-%d")
        except ValueError:
            return _error("'before' must be an ISO date in YYYY-MM-DD format", 400)
        filters.append({"property": "Date", "date": {"before": before}})
    try:
        result = _query_briefings(filters, page_size=1)
        results = result.get("results", [])
        briefing = _compact_briefing(results[0]) if results else None
        return _json_response({"briefing": briefing})
    except NotionApiError as exc:
        return _json_response({"error": "Notion API request failed", "details": exc.payload}, 502)


def handle_notion_read_actions(request):
    if request.method != "GET":
        return _error("Method not allowed. Use GET for /notion/read-actions", 405)
    if not NOTION_API_KEY:
        return _error("NOTION_API_KEY env var not set", 500)
    limit, err = _parse_int_arg(request, "limit", 25, 1, 100)
    if err:
        return err

    filters = []
    tier = request.args.get("tier")
    if tier:
        if tier not in VALID_ACTION_TIERS:
            return _error("'tier' must be one of: Daily, Weekly, Monthly", 400)
        filters.append({"property": "Tier", "select": {"equals": tier}})

    status = request.args.get("status", "open")
    if status == "open":
        filters.append(
            {
                "or": [
                    {"property": "Status", "select": {"equals": "Proposed"}},
                    {"property": "Status", "select": {"equals": "Accepted"}},
                    {"property": "Status", "select": {"equals": "In Progress"}},
                    {"property": "Status", "select": {"equals": "Needs Review"}},
                ]
            }
        )
    elif status != "all":
        if status not in VALID_ACTION_STATUSES:
            return _error("'status' must be one of: open, all, Proposed, Accepted, Rejected, In Progress, Needs Review, Complete", 400)
        filters.append({"property": "Status", "select": {"equals": status}})

    action_key = request.args.get("action_key")
    if action_key:
        filters.append({"property": "Action Key", "rich_text": {"equals": action_key}})

    try:
        result = _query_actions(filters=filters, page_size=limit)
        actions = [_compact_action(page) for page in result.get("results", [])]
        return _json_response({"count": len(actions), "actions": actions})
    except NotionApiError as exc:
        return _json_response({"error": "Notion API request failed", "details": exc.payload}, 502)


def _list_child_blocks(block_id):
    blocks = []
    cursor = None
    while True:
        params = {"page_size": 100}
        if cursor:
            params["start_cursor"] = cursor
        result = _notion_request("GET", f"/blocks/{block_id}/children", params=params)
        blocks.extend(result.get("results", []))
        if not result.get("has_more"):
            break
        cursor = result.get("next_cursor")
    return blocks


def _delete_child_blocks(blocks):
    for block in blocks:
        _notion_request("DELETE", f"/blocks/{block['id']}")


def _append_child_blocks(page_id, blocks):
    for index in range(0, len(blocks), 100):
        _notion_request("PATCH", f"/blocks/{page_id}/children", payload={"children": blocks[index : index + 100]})


def _replace_page_content(page_id, blocks):
    existing_blocks = _list_child_blocks(page_id)
    if existing_blocks:
        _delete_child_blocks(existing_blocks)
    if blocks:
        _append_child_blocks(page_id, blocks)


def handle_notion_write_briefing(request):
    if request.method != "POST":
        return _error("Method not allowed. Use POST for /notion/write-briefing", 405)
    if not NOTION_API_KEY:
        return _error("NOTION_API_KEY env var not set", 500)
    payload, err = _validate_write_briefing_payload(request)
    if err:
        return err
    if _should_add_disclaimer(payload["date"]):
        disclaimer = INTERNAL_TRAFFIC_DISCLAIMER_TEMPLATE.format(filter_date=INTERNAL_TRAFFIC_FILTER_DATE)
        payload["content"] = f"{payload['content'].rstrip()}\n\n{disclaimer}"
    blocks = _markdown_to_notion_blocks(payload["content"])
    if not blocks:
        return _error("'content' must produce at least one Notion block", 400)
    properties = _build_briefing_properties(payload)
    try:
        existing_page = _find_existing_briefing(payload["date"], payload["type"], payload["run_mode"])
        if existing_page:
            page_id = existing_page["id"]
            update_result = _notion_request("PATCH", f"/pages/{page_id}", payload={"properties": properties})
            _replace_page_content(page_id, blocks)
            return _json_response({"action": "updated", "page_id": page_id, "url": update_result.get("url", existing_page.get("url"))})
        created_page = _notion_request("POST", "/pages", payload={"parent": {"database_id": NOTION_BRIEFINGS_DB_ID}, "properties": properties})
        page_id = created_page["id"]
        _replace_page_content(page_id, blocks)
        return _json_response({"action": "created", "page_id": page_id, "url": created_page.get("url")})
    except NotionApiError as exc:
        return _json_response({"error": "Notion API request failed", "details": exc.payload}, 502)


def handle_notion_write_action(request):
    if request.method != "POST":
        return _error("Method not allowed. Use POST for /notion/write-action", 405)
    if not NOTION_API_KEY:
        return _error("NOTION_API_KEY env var not set", 500)
    payload, err = _validate_write_action_payload(request)
    if err:
        return err
    content = _build_action_content(payload)
    blocks = _markdown_to_notion_blocks(content)
    if not blocks:
        return _error("'content' or structured action context must produce at least one Notion block", 400)
    try:
        existing_page = _find_existing_action(payload["action_key"])
        properties = _build_action_properties(payload, existing_page=existing_page)
        if existing_page:
            update_result = _notion_request("PATCH", f"/pages/{existing_page['id']}", payload={"properties": properties})
            return _json_response(
                {
                    "action": "updated",
                    "page_id": existing_page["id"],
                    "url": update_result.get("url", existing_page.get("url")),
                    "action_key": payload["action_key"],
                    "preserved_status": _property_select(existing_page, "Status") if payload["status"] == "Proposed" else None,
                }
            )
        created_page = _notion_request("POST", "/pages", payload={"parent": {"database_id": NOTION_ACTIONS_DB_ID}, "properties": properties})
        page_id = created_page["id"]
        _append_child_blocks(page_id, blocks)
        return _json_response({"action": "created", "page_id": page_id, "url": created_page.get("url"), "action_key": payload["action_key"]})
    except NotionApiError as exc:
        return _json_response({"error": "Notion API request failed", "details": exc.payload}, 502)


@functions_framework.http
def seo_gateway(request):
    if request.method == "OPTIONS":
        return ("", 204, {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "GET, POST", "Access-Control-Allow-Headers": "x-api-key, content-type"})
    path = request.path.rstrip("/")
    if path == "/health" or path == "":
        return _json_response({"status": "ok", "timestamp": datetime.utcnow().isoformat(), "property_id": GA4_PROPERTY_ID, "site_url": SC_SITE_URL, "notion_configured": bool(NOTION_API_KEY)})
    auth_err = _check_auth(request)
    if auth_err:
        return auth_err
    if path == "/search-console":
        return handle_search_console(request)
    if path == "/ga4":
        return handle_ga4(request)
    if path == "/notion/write-briefing":
        return handle_notion_write_briefing(request)
    if path == "/notion/write-action":
        return handle_notion_write_action(request)
    if path == "/notion/read-actions":
        return handle_notion_read_actions(request)
    if path == "/notion/read-compact-dailies":
        return handle_notion_read_compact_dailies(request)
    if path == "/notion/read-previous-weekly":
        return handle_notion_read_previous_weekly(request)
    return _error(f"Unknown endpoint: {path}. Use: /health, /search-console, /ga4, /notion/write-briefing, /notion/write-action, /notion/read-actions, /notion/read-compact-dailies, /notion/read-previous-weekly", 404)
