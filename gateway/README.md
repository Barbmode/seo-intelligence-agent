# SEO Data Gateway (v10)

Thin Cloud Function proxy between the SEO Intelligence Agent, Google APIs (Search Console + GA4), and Notion.

The gateway sanitizes escaped markdown in agent-generated briefings, strips inline HTML line breaks, converts markdown tables into bullet lists, writes the expanded SEO Briefings schema, exposes compact Notion read helpers for weekly rollups and writeback verification, and writes proposed SEO Actions for the weekly decision layer.

## Architecture

- Runs **as** the `seo-agent-reader` service account using Application Default Credentials
- No JSON key files, no Secret Manager
- API key auth via `x-api-key` header (key stored as env var on the function, never in prompts)
- Notion reads/writes use a server-side `NOTION_API_KEY` env var; the agent never handles the token

## Files

- `main.py` — Cloud Function entry point (`seo_gateway`)
- `requirements.txt` — Python dependencies
- `deploy.sh` — Automated deployment script
- `.gcloudignore` — Deployment exclusions

## Manual Deployment

### Prerequisites
- `gcloud` CLI installed and authenticated
- GCP project `YOUR_GCP_PROJECT` exists
- Service account `seo-agent-reader@YOUR_GCP_PROJECT.iam.gserviceaccount.com` exists with SC + GA4 read access
- A Notion internal integration token with access to the SEO Briefings and SEO Actions databases

### Steps

```bash
# 1. Set project
gcloud config set project YOUR_GCP_PROJECT

# 2. Enable APIs
gcloud services enable cloudfunctions.googleapis.com cloudbuild.googleapis.com run.googleapis.com artifactregistry.googleapis.com

# 3. Generate an API key
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
# SAVE the output

# 4. Deploy (from seo-data-gateway/ directory)
export NOTION_API_KEY="ntn_..."

gcloud functions deploy seo-data-gateway \
  --gen2 --runtime=python312 --region=us-central1 \
  --source=. --entry-point=seo_gateway \
  --trigger-http --allow-unauthenticated \
  --service-account=seo-agent-reader@YOUR_GCP_PROJECT.iam.gserviceaccount.com \
  --memory=256MB --timeout=300s \
  --set-env-vars="GA4_PROPERTY_ID=YOUR_GA4_PROPERTY_ID,SC_SITE_URL=sc-domain:example.com,CANONICAL_SITE_URL=https://example.com,GATEWAY_API_KEY=YOUR_KEY_HERE,NOTION_API_KEY=${NOTION_API_KEY},NOTION_BRIEFINGS_DB_ID=YOUR_NOTION_BRIEFINGS_DB_ID,NOTION_ACTIONS_DB_ID=YOUR_NOTION_ACTIONS_DB_ID"

# 5. Get URL
gcloud functions describe seo-data-gateway --region=us-central1 --gen2 --format='value(serviceConfig.uri)'
```

## Endpoints

| Path | Auth | Description |
|------|------|-------------|
| `GET /health` | None | Status check |
| `GET /search-console?mode=3d` | x-api-key | Last 3 days, per-query per-page per-date (`dataState=all`) |
| `GET /search-console?mode=7d-compare` | x-api-key | Property-level current 7-day vs prior 7-day totals with no dimensions |
| `GET /search-console?mode=7d` | x-api-key | Last 7 days, per-query per-page per-date |
| `GET /search-console?mode=90d` | x-api-key | 90-day query trends, per-query per-date |
| `GET /search-console?mode=keywords` | x-api-key | Top keywords, last 28 days |
| `GET /search-console?mode=device` | x-api-key | Last 7 days, per-device per-query |
| `GET /search-console?mode=pages` | x-api-key | Last 7 days, per-page aggregates |
| `GET /search-console?mode=sitemaps` | x-api-key | Sitemap submission and indexing summary |
| `GET /search-console?mode=sites` | x-api-key | List verified sites |
| `GET /ga4?mode=3d` | x-api-key | Last 3 days, per-page per-date |
| `GET /ga4?mode=7d` | x-api-key | Last 7 days vs prior 7 days, per-page per-date |
| `GET /ga4?mode=sources` | x-api-key | Traffic sources, 7d vs prior 7d |
| `GET /ga4?mode=sources-3d` | x-api-key | Traffic sources, last 3 days |
| `GET /ga4?mode=landing-pages` | x-api-key | Landing page performance, last 7 days |
| `GET /ga4?mode=landing-pages-3d` | x-api-key | Landing page performance, last 3 days |
| `GET /ga4?mode=events` | x-api-key | Event counts for commerce and engagement events |
| `GET /ga4?mode=user-type` | x-api-key | New vs returning user breakdown |
| `POST /notion/write-briefing` | x-api-key | Idempotent create/update into the SEO Briefings Notion DB, including methodology/confidence/rollup/run-mode/action-key metadata |
| `POST /notion/write-action` | x-api-key | Idempotent create/update into the SEO Actions Notion DB, keyed by `Action Key` and linked to a source briefing |
| `GET /notion/read-actions?status=open&limit=25` | x-api-key | Compact SEO Actions records for weekly dedupe and stale-action suppression |
| `GET /notion/read-compact-dailies?days=14&limit=14` | x-api-key | Compact trusted daily records for weekly rollups; no full page body |
| `GET /notion/read-compact-dailies?days=3&limit=10&include_content_checks=1` | x-api-key | Compact daily readback with section completeness checks for workflow verification |
| `GET /notion/read-previous-weekly?run_mode=Weekly` | x-api-key | Latest trusted weekly briefing metadata; use `run_mode=any` to include expanded monthly weekly records |

## Testing

```bash
URL="https://REGION-YOUR_GCP_PROJECT.cloudfunctions.net/seo-data-gateway"
KEY="your-key-here"

curl $URL/health
curl -H "x-api-key: $KEY" "$URL/search-console?mode=7d-compare"
curl -H "x-api-key: $KEY" "$URL/search-console?mode=sites"
curl -H "x-api-key: $KEY" "$URL/ga4?mode=7d"
curl -H "x-api-key: $KEY" "$URL/notion/read-actions?status=open&limit=25"
curl -H "x-api-key: $KEY" "$URL/notion/read-compact-dailies?days=14"
curl -H "x-api-key: $KEY" "$URL/notion/read-compact-dailies?days=3&limit=10&include_content_checks=1"
curl -H "x-api-key: $KEY" "$URL/notion/read-previous-weekly?run_mode=any"
curl -X POST -H "x-api-key: $KEY" -H "content-type: application/json" \
  "$URL/notion/write-briefing" \
  -d '{
    "name": "SEO Briefing - test",
    "date": "2026-04-11",
    "type": "Daily",
    "run_mode": "Daily",
    "summary": "Gateway smoke test.",
    "methodology_version": "sc-first-v3",
    "confidence": "Medium",
    "use_in_rollups": true,
    "notes": "Gateway smoke test for expanded Notion briefing schema.",
    "priority_actions": 0,
    "organic_clicks_7d": 0,
    "avg_position": 50,
    "decay_alerts": 0,
    "content_briefs": 0,
    "action_keys": "",
    "agent_model": "claude-sonnet-5-5",
    "agent_id": "agent_REDACTED",
    "content": "## Test\nThis is a test briefing.\n\n---\n\n### Notes\n- Item one\n- Item two"
  }'

curl -X POST -H "x-api-key: $KEY" -H "content-type: application/json" \
  "$URL/notion/write-action" \
  -d '{
    "action": "Validate sitemap indexed-count discrepancy",
    "action_key": "manual-verification:sitemap:indexed-count-discrepancy",
    "source_briefing_id": "REPLACE_WITH_WEEKLY_BRIEFING_PAGE_ID",
    "tier": "Weekly",
    "lane": "Technical",
    "page_url": "/sitemap.xml",
    "action_type": "Validation",
    "hypothesis": "Search Console sitemap indexed-count data may be stale while page-level impressions confirm index presence.",
    "confidence": "Medium",
    "expected_impact": "Medium",
    "effort": "Low",
    "status": "Proposed",
    "evidence": "Sitemaps API reports indexed=0 while SC pages reports impression-generating URLs.",
    "why_now": "The signal has recurred across daily briefs and should be resolved or suppressed before it crowds out growth work.",
    "expected_impact_mechanism": "Manual verification determines whether this is a real crawl/indexation issue or an API artifact.",
    "next_step": "Open Search Console Page Indexing and Sitemaps UI, then record the result on the action.",
    "suppression_rule": "Suppress future weekly priority unless the indexed-count discrepancy materially worsens or Search Console UI confirms a real coverage problem."
  }'
```

`GET /health` now returns `notion_configured` so you can verify whether the Notion token is present after deploy.
