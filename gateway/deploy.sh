#!/bin/bash
# =============================================================================
# SEO Data Gateway — Deployment Script (v10)
# Uses Application Default Credentials for Google APIs and env vars for API keys
# Run from the seo-data-gateway/ directory
#
# To reuse existing API key (recommended):
#   GATEWAY_API_KEY="your_existing_key" ./deploy.sh
#
# To rotate to a new key (will require updating GitHub Actions secret):
#   ./deploy.sh
# =============================================================================

set -e

PROJECT_ID="YOUR_GCP_PROJECT"
REGION="us-central1"
FUNCTION_NAME="seo-data-gateway"
SA_EMAIL="seo-agent-reader@YOUR_GCP_PROJECT.iam.gserviceaccount.com"
NOTION_API_KEY_VALUE="${NOTION_API_KEY:-REPLACE_WITH_NOTION_API_KEY}"
NOTION_BRIEFINGS_DB_ID_VALUE="${NOTION_BRIEFINGS_DB_ID:-YOUR_NOTION_BRIEFINGS_DB_ID}"
NOTION_ACTIONS_DB_ID_VALUE="${NOTION_ACTIONS_DB_ID:-YOUR_NOTION_ACTIONS_DB_ID}"

echo "=== Step 1: Set project ==="
gcloud config set project $PROJECT_ID

echo ""
echo "=== Step 2: Enable required APIs ==="
gcloud services enable \
  cloudfunctions.googleapis.com \
  cloudbuild.googleapis.com \
  run.googleapis.com \
  artifactregistry.googleapis.com

echo ""
echo "=== Step 3: Resolve API key ==="
API_KEY="${GATEWAY_API_KEY:-$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")}"
if [ -n "$GATEWAY_API_KEY" ]; then
  echo "  Reusing existing API key from GATEWAY_API_KEY env var."
else
  echo "  Generated NEW API key: $API_KEY"
  echo ""
  echo "  WARNING: You generated a new key. Update the GitHub Actions"
  echo "     secret SEO_GATEWAY_API_KEY to match, or the nightly agent will fail."
fi
echo ""

echo ""
echo "=== Step 4: Deploy Cloud Function ==="
echo "Deploying as service account: $SA_EMAIL"
if [[ "$NOTION_API_KEY_VALUE" == "REPLACE_WITH_NOTION_API_KEY" ]]; then
  echo "WARNING: NOTION_API_KEY is not set. The function will deploy with a placeholder value."
  echo "         Export NOTION_API_KEY before running this script to enable Notion write/read/action endpoints."
fi
echo ""
gcloud functions deploy $FUNCTION_NAME \
  --gen2 \
  --runtime=python312 \
  --region=$REGION \
  --source=. \
  --entry-point=seo_gateway \
  --trigger-http \
  --allow-unauthenticated \
  --service-account=$SA_EMAIL \
  --memory=256MB \
  --timeout=300s \
  --set-env-vars="GA4_PROPERTY_ID=YOUR_GA4_PROPERTY_ID,SC_SITE_URL=sc-domain:example.com,CANONICAL_SITE_URL=https://example.com,GATEWAY_API_KEY=${API_KEY},NOTION_API_KEY=${NOTION_API_KEY_VALUE},NOTION_BRIEFINGS_DB_ID=${NOTION_BRIEFINGS_DB_ID_VALUE},NOTION_ACTIONS_DB_ID=${NOTION_ACTIONS_DB_ID_VALUE}"

echo ""
echo "=== Step 5: Get function URL ==="
FUNCTION_URL=$(gcloud functions describe $FUNCTION_NAME --region=$REGION --gen2 --format='value(serviceConfig.uri)')

echo ""
echo "========================================="
echo "  DEPLOYMENT COMPLETE"
echo "========================================="
echo ""
echo "  Function URL: ${FUNCTION_URL}"
echo "  API Key:      ${API_KEY}"
echo ""
echo "  Test health:"
echo "    curl ${FUNCTION_URL}/health"
echo ""
echo "  Test SC 3d:"
echo "    curl -H 'x-api-key: ${API_KEY}' '${FUNCTION_URL}/search-console?mode=3d'"
echo ""
echo "  Test SC 7d compare:"
echo "    curl -H 'x-api-key: ${API_KEY}' '${FUNCTION_URL}/search-console?mode=7d-compare'"
echo ""
echo "  Test SC device:"
echo "    curl -H 'x-api-key: ${API_KEY}' '${FUNCTION_URL}/search-console?mode=device'"
echo ""
echo "  Test SC sitemaps:"
echo "    curl -H 'x-api-key: ${API_KEY}' '${FUNCTION_URL}/search-console?mode=sitemaps'"
echo ""
echo "  Test SC pages:"
echo "    curl -H 'x-api-key: ${API_KEY}' '${FUNCTION_URL}/search-console?mode=pages'"
echo ""
echo "  Test GA4 3d:"
echo "    curl -H 'x-api-key: ${API_KEY}' '${FUNCTION_URL}/ga4?mode=3d'"
echo ""
echo "  Test GA4 sources-3d:"
echo "    curl -H 'x-api-key: ${API_KEY}' '${FUNCTION_URL}/ga4?mode=sources-3d'"
echo ""
echo "  Test GA4 landing-pages-3d:"
echo "    curl -H 'x-api-key: ${API_KEY}' '${FUNCTION_URL}/ga4?mode=landing-pages-3d'"
echo ""
echo "  Test GA4 events:"
echo "    curl -H 'x-api-key: ${API_KEY}' '${FUNCTION_URL}/ga4?mode=events'"
echo ""
echo "  Test GA4 user-type:"
echo "    curl -H 'x-api-key: ${API_KEY}' '${FUNCTION_URL}/ga4?mode=user-type'"
echo ""
echo "  Test Notion write:"
echo "    curl -X POST -H 'x-api-key: ${API_KEY}' -H 'content-type: application/json' \\"
echo "      '${FUNCTION_URL}/notion/write-briefing' \\"
echo "      -d '{\"name\":\"SEO Briefing - test\",\"date\":\"2026-04-14\",\"type\":\"Daily\",\"run_mode\":\"Daily\",\"content\":\"## Test\nBody\"}'"
echo ""
echo "  Test Notion action write:"
echo "    curl -X POST -H 'x-api-key: ${API_KEY}' -H 'content-type: application/json' \\"
echo "      '${FUNCTION_URL}/notion/write-action' \\"
echo "      -d '{\"action\":\"Validate sitemap indexed-count discrepancy\",\"action_key\":\"manual-verification:sitemap:indexed-count-discrepancy\",\"source_briefing_id\":\"REPLACE_WITH_WEEKLY_BRIEFING_PAGE_ID\",\"tier\":\"Weekly\",\"lane\":\"Technical\",\"action_type\":\"Validation\",\"hypothesis\":\"Sitemaps API may be stale while page-level impressions confirm index presence.\",\"confidence\":\"Medium\",\"expected_impact\":\"Medium\",\"effort\":\"Low\",\"status\":\"Proposed\"}'"
echo ""
echo "  Test Notion action read:"
echo "    curl -H 'x-api-key: ${API_KEY}' '${FUNCTION_URL}/notion/read-actions?status=open&limit=25'"
echo ""
echo "  Test compact daily read:"
echo "    curl -H 'x-api-key: ${API_KEY}' '${FUNCTION_URL}/notion/read-compact-dailies?days=14'"
echo ""
echo "  Test compact daily read with content checks:"
echo "    curl -H 'x-api-key: ${API_KEY}' '${FUNCTION_URL}/notion/read-compact-dailies?days=3&limit=10&include_content_checks=1'"
echo ""
echo "  Test previous weekly read:"
echo "    curl -H 'x-api-key: ${API_KEY}' '${FUNCTION_URL}/notion/read-previous-weekly?run_mode=any'"
echo ""
echo "========================================="
