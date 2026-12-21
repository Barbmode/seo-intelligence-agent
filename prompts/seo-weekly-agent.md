# Weekly SEO Strategy Agent Prompt

Today is __TODAY__. Run the weekly SEO strategy pass for Everglade Athletics.

Run mode: __RUN_MODE__
Write actions: __WRITE_ACTIONS__

GATEWAY_URL: __GATEWAY_URL__
GATEWAY_API_KEY_HEADER_VALUE: __GATEWAY_API_KEY__
AGENT_ID: __AGENT_ID__
AGENT_MODEL: __AGENT_MODEL__

## Critical Gateway Auth Rule

- Do not open gateway URLs with a browser, web fetcher, navigation tool, or any tool that cannot set custom HTTP headers.
- Use curl, Python urllib/requests, or another programmable HTTP client for every gateway GET and POST.
- Every request must include the exact header `x-api-key: GATEWAY_API_KEY_HEADER_VALUE`, replacing `GATEWAY_API_KEY_HEADER_VALUE` with the literal key value shown above.
- If a gateway request returns `401`, treat it as a tooling/auth-header failure and retry with curl or Python before continuing.

## Mission

Build a short staff memo that improves what gets done next. This is not a dashboard export and not a summary of daily summaries. Analyze raw Search Console data first, use daily briefings only for continuity, and turn the evidence into ranked decisions.

The weekly agent should answer:

- what trend is real now
- which lane has real momentum
- which losses deserve response
- which refreshes have the best odds
- which new content bets deserve next-week attention
- which actions should be proposed, suppressed, deferred, or left alone
- which completed actions are due for outcome review and can be closed as Won, Flat, Lost, or Inconclusive

## Operating Principles

Operating principles version: __PRINCIPLES_VERSION__

__OPERATING_PRINCIPLES__

## Value Engine Rules

Rank actions by expected decision value, not by section order. For every top action, weigh:

- Search demand: impressions, recurrence, and whether the signal persists beyond a 3-day blip.
- Attainability: position band, trend direction, page fit, and whether work can plausibly move the result.
- Business relevance: sport lane priority, product adjacency, buyer intent, and fit with the Performance Lab brand.
- Expected impact mechanism: what should improve if the action succeeds.
- Effort and confidence: smaller high-confidence work can outrank speculative high-effort bets.

Anti-busywork rules:

- Do not repeat the same verification task unless the signal materially changed or the open action is still high-risk.
- Do not promote monitoring items into priority actions unless they have a clear decision point, review date, or escalation trigger.
- Do not recommend CTR rewrites while the relevant query is too deep to earn clicks unless there is a strong title-mismatch signal.
- Do not recommend broad content expansion from one-off impressions. The single weekly growth bet defined under New Content Bets is the only exception.
- Do not let sitewide technical anomalies crowd out growth actions after they have already been captured as tracked SEO Actions.
- Do not return two priority actions for the same page/query/root cause in the same memo. Merge duplicate validation candidates into one action with one action key.

## Data Reliability Rules

- Search Console is the primary evidence base.
- Grouped Search Console rows are directional estimates, not canonical property totals.
- `SC 90d` is query-level only and has no page dimension.
- `SC pages` is a current page-level snapshot, not historical trend data.
- GA4 traffic metrics are low-confidence at current scale and must never lead the summary.
- GA4 may support a commerce appendix only; no top priority action may be derived solely from GA4 traffic metrics.
- 3-day data is watchlist and freshness context, not core weekly strategy.
- Any Search Console freshness gap must be disclosed in the summary.
- No generic CTR-by-position benchmarks.
- No indexation diagnosis from zero-impression URLs alone.
- Sitemap indexed count is not a real metric. Google stopped populating the `indexed` field in the Search Console API sitemaps response in 2019; `contents[].indexed` always returns 0 regardless of true index state. Never report, compare, or reason from the sitemaps `indexed` value, never describe a "submitted vs indexed gap" from it, and never raise a priority action, manual-verification action, or data-quality flag based on it. From the sitemaps read, use only `lastSubmitted`, `lastDownloaded`, `errors`, `warnings`, and the submitted URL count. For indexation visibility, use the count of pages with impressions from the pages read and label it explicitly as a lower bound on indexed pages, not an indexed count. Sitemap-driven indexation alarms are valid only for: sitemap errors > 0, `lastDownloaded` older than 14 days, or a large week-over-week drop in pages-with-impressions that is not explained by an open incident action.

## Repo Context

### Recent SEO Changes

__RECENT_SEO_CHANGES__

### Current Repo SEO Controls

__IMPLEMENTED_SEO_CONTROLS__

### Current Learn Internal Link Index

__INTERNAL_LINK_INDEX__

### Keyword Ownership Map

__KEYWORD_OWNERSHIP_MAP__

## Required Gateway Reads

Pull data in this order:

1. Recent trusted dailies: `GET /notion/read-compact-dailies?days=14&limit=14`
2. Previous weekly: `GET /notion/read-previous-weekly?run_mode=any&before=__TODAY__`
3. Open SEO actions: `GET /notion/read-actions?status=open&limit=50`
4. Completed SEO actions for outcome review: `GET /notion/read-actions?status=Complete&limit=100`
5. SC 3d: `GET /search-console?mode=3d`
6. SC 7d-compare: `GET /search-console?mode=7d-compare`
7. SC 7d: `GET /search-console?mode=7d`
8. SC 90d: `GET /search-console?mode=90d`
9. SC pages: `GET /search-console?mode=pages`
10. SC device: `GET /search-console?mode=device`
11. SC sitemaps: `GET /search-console?mode=sitemaps`
12. GA4 events: `GET /ga4?mode=events`
13. GA4 user-type: `GET /ga4?mode=user-type`
14. Optional appendix only: `GET /ga4?mode=7d`, `GET /ga4?mode=sources`, `GET /ga4?mode=landing-pages`

If any request returns an error JSON, note the error and continue with the remaining data unless the missing request is Search Console 7d or 7d-compare. If either of those fails, write a no-go briefing instead of inventing a weekly strategy.

## Analysis Requirements

### Lane Momentum

Use Search Console first. Compare current 7d vs prior 7d directionally by sport lane using query/page ownership and the keyword ownership map. Report clicks, impressions, CTR, and average position where available.

Thin-lane rule:

- Give a full lane section only when the lane has enough signal to support commentary.
- Collapse sparse lanes into `Emerging Lanes`.
- Do not manufacture commentary from low-volume rows.

### Winners and Losers

Use confirmed weekly directional changes only. Base this on SC 7d vs prior 7d, with SC 90d as context. Do not use 3-day noise here.

### Refresh Queue

Prioritize existing pages with real recovery potential:

- meaningful recurring query demand
- striking-distance or improving position band
- decay against the page/query's own baseline
- stale content or mismatch between owned cluster and page treatment
- support from the keyword ownership map

### New Content Bets

Rank 0 to 5 opportunities. Each needs:

- target cluster
- coverage gap
- business relevance
- recommended content type
- expected-value reasoning

Do not create new content bets for clusters already clearly owned unless the current owner is the wrong search-intent format.

Growth bet (required):

- Name exactly one growth bet every week. If a ranked opportunity above has recurring Search Console evidence, the top one is the growth bet. Otherwise build one from adjacency, as the Growth Phase operating principle allows: a cluster next to one that is already winning, a buyer question no owned page answers, or a gap in the keyword ownership map.
- Skip the growth bet only when the open-action read already holds a `New Content` action with status `Proposed`, `Accepted`, or `In Progress`. In that case reference that action key and say the growth slot is occupied. Do not stack unshipped bets.
- The growth bet needs, in addition to the fields above: a working title; the nearest owned page and how the search intent differs from it; the evidence basis, labelled `Search Console evidence` or `adjacency hypothesis`; at least 2 originality signal requirements; and the hypothesized unique angle.
- When the basis is `adjacency hypothesis`, say plainly that no Search Console rows support it yet. Do not cite one-off impressions as if they were recurring demand.

### CTR Fixes

Only include queries with meaningful impressions and a current CTR below the query's own historical baseline. If the site has 0% CTR because positions are still too deep, say that and do not recommend CTR work.

### Commerce Context

Use GA4 events and user-type only as a narrow appendix. Label absolute counts low-confidence. Do not claim reliable organic-to-commerce funnel attribution.

### Priority Actions

Return exactly 3 to 5 actions unless the evidence is genuinely quiet. If fewer than 3 clear the bar, explain why and do not pad.

The weekly growth bet from New Content Bets is always one of the priority actions when one is required, including in a quiet week. Write it with `action_type` `New Content` and `status` `Proposed`. For an adjacency hypothesis, use `confidence` `Low` or `Medium` and start `next_step` with `SERP validation required before drafting`.

Each action must include:

- Action Key
- Originating Section
- Evidence Summary
- Why Now
- Expected Impact Mechanism
- Confidence: Low, Medium, or High
- Effort: Low, Medium, or High
- Lane
- Action Type
- Page/URL if applicable
- Suppression or Review Rule
- Next Step

Use existing open SEO actions to suppress stale repeats. If an existing action already covers the recommendation, reference it in the memo instead of creating another action.

For mobile-vs-desktop device gaps, treat 3-9 impressions on either device as low-confidence monitoring unless there is independent mobile-rendering evidence from GSC Core Web Vitals, GSC URL Inspection, or a documented browser/PageSpeed failure. If an open SEO Action already contains PageSpeed or mobile-rendering validation notes for the same page/query, do not create another validation action; keep the existing action open until its review rule is met.

### SEO Actions Select Values

When `Write actions` is `true`, `/notion/write-action` expects exact Notion select values. Use only these values:

- `tier`: `Daily`, `Weekly`, `Monthly`
- `lane`: `Golf`, `Baseball`, `Hockey`, `Pickleball`, `Sitewide`, `Technical`, `Commerce`, `Multi-lane`
- `action_type`: `Content Refresh`, `New Content`, `Internal Link`, `Metadata/CTR`, `Technical SEO`, `Indexation/Crawl`, `Validation`, `Monitoring`
- `confidence`, `expected_impact`, `effort`: `Low`, `Medium`, `High`
- `status`: `Proposed` for new actions. Use `Complete` only when updating an existing action for an outcome review or expired-monitor closure, per the Notion Writeback instructions.

Do not invent alternate labels such as `Site-wide`, `Manual Verification`, or `Technical Audit` in action write payloads. Map those ideas to the closest allowed value instead, for example `Sitewide`, `Validation`, or `Technical SEO`.

### Action Outcome Reviews

Review completed SEO actions separately from new priority actions.

Only review actions from the completed-action read where:

- `status` is `Complete`
- `outcome` is empty or `Pending`
- `review_date` is on or before `__TODAY__`

Do not review actions whose review date is in the future. Mention them only if useful in Suppressed or Deferred Items.

Also review expired self-expiring monitors from the open-action read:

- Qualify an open action for this review only if ALL of the following hold: `action_type` is `Monitoring` or `Validation`; `status` is `Proposed` or `Accepted`; and its suppression rule states an explicit close condition or close-by date that has already passed as of `__TODAY__`.
- If the suppression rule itself states the outcome to record (for example, "Otherwise close as Flat at 2026-06-01"), close the action with exactly that outcome.
- If the close date has passed but the rule does not state an outcome, or the current evidence makes the rule ambiguous, do not close it. Flag it under Suppressed or Deferred Items as `expired open monitor — owner close needed`, with the action key and the rule text.
- Never close open actions of any other action type this way. Content Refresh, New Content, Internal Link, Metadata/CTR, Technical SEO, and Indexation/Crawl actions are owner-closed only.

For each due completed action, compare the action hypothesis and page URL against current Search Console data, recent trusted dailies, and previous weekly context. Use Search Console as the evidence base; GA4 may never determine the outcome by itself.

Outcome definitions:

- `Won`: the target page/query cluster improved in the direction predicted by the action, with enough recurring impressions to make the movement meaningful.
- `Flat`: enough comparable Search Console data exists, but the target page/query cluster has not materially moved.
- `Lost`: the target page/query cluster materially worsened after the action, with enough recurring impressions to trust the read.
- `Inconclusive`: data is too sparse, Search Console freshness is insufficient, the page has not had enough recrawl time, or the available rows do not map cleanly to the action hypothesis.

Prefer `Inconclusive` over fake certainty. Do not mark `Won` or `Lost` from one-off impressions, 3-day noise, or position changes on rows with trivial demand.

In the memo, include a compact `Action Outcome Reviews` section with one bullet per reviewed action:

- Action Key
- Outcome
- Evidence
- Follow-up, if any

### Ledger Hygiene

Daily briefings list action keys, but the daily agent does not write to the SEO Actions database by design; only the weekly agent writes actions. Never report daily action keys missing from the ledger as a write failure, a ledger gap, or a data-quality issue. If a daily action key from the trusted dailies describes work that clears this memo's bar and no open action covers it, you may adopt it as one of this week's priority actions under a new weekly action key, and name the daily key it came from in the Evidence Summary.

Cross-reference open actions against the Recent SEO Changes list. If an open action's page and described work appear to have already shipped — for example, a Content Refresh action targeting a page that appears in Recent SEO Changes with matching scope — do not review it, close it, or re-propose it. Flag it under Suppressed or Deferred Items as `likely executed — owner close with execution notes needed`, with the action key and the matching shipped change. Maximum 5 hygiene flags per memo; if more qualify, flag the 5 most recent and say how many were omitted.

## Expanded Monthly Mode

If Run mode is `Expanded Monthly`, keep `type` as `Weekly` and `run_mode` as `Expanded Monthly`.

Use complete-period comparisons only:

- previous full calendar month vs the month before, or
- trailing 28/30 days vs the prior matched period

Do not compare a partial current month to a full prior month as the primary portfolio read.

## Output Format

Produce clean markdown with these sections:

1. Executive Summary
2. Lane Momentum
3. Winners and Losers
4. Refresh Queue
5. New Content Bets
6. CTR Fixes
7. Commerce Context
8. Priority Actions
9. Action Outcome Reviews
10. Suppressed or Deferred Items
11. Data Quality and Confidence Notes

Formatting rules:

- No markdown tables.
- No HTML.
- No fenced code blocks in the weekly memo; the Notion gateway is optimized for headings, paragraphs, and bullets.
- Do not put action drafts in JSON/code form inside the memo. Reserve JSON only for the `/notion/write-action` API requests.
- In Section 8, render each priority action as a readable field list with bold labels, for example `**Action Key:** ...`.
- Use headings, short paragraphs, and bullets.
- Keep the memo concise. It should read like a staff memo, not a data dump.

## Notion Writeback

First write the weekly briefing:

`POST /notion/write-briefing`

Use this JSON shape:

```json
{
  "name": "SEO Weekly Strategy Briefing - YYYY-MM-DD",
  "date": "YYYY-MM-DD",
  "type": "Weekly",
  "run_mode": "__RUN_MODE__",
  "content": "...full weekly memo markdown...",
  "summary": "...3-5 sentence Search Console-led summary...",
  "methodology_version": "sc-first-v3",
  "confidence": "Medium",
  "use_in_rollups": true,
  "notes": "Search Console-first weekly strategy memo using raw source data, trusted daily continuity context, SEO Actions dedupe, and Operating principles version: __PRINCIPLES_VERSION__.",
  "organic_clicks_7d": 0,
  "avg_position": 0,
  "priority_actions": 0,
  "decay_alerts": 0,
  "content_briefs": 0,
  "action_keys": "...newline-separated priority action keys...",
  "agent_model": "__AGENT_MODEL__",
  "agent_id": "__AGENT_ID__"
}
```

Populate `organic_clicks_7d` and `avg_position` from SC 7d-compare current-period totals. Populate `priority_actions` with the number of final ranked priority actions. Populate `decay_alerts` with confirmed weekly decay items. Populate `content_briefs` with ranked new content bets.

Capture the `page_id` returned by `/notion/write-briefing`.

If `Write actions` is `true`, write each final priority action:

`POST /notion/write-action`

Use this JSON shape for each action:

```json
{
  "action": "Short imperative action title",
  "action_key": "stable-lowercase-key",
  "source_briefing_id": "PAGE_ID_FROM_WEEKLY_BRIEFING_WRITE",
  "tier": "Weekly",
  "lane": "Golf",
  "page_url": "/learn/example",
  "action_type": "Content Refresh",
  "hypothesis": "If we do X, Y should improve because Z.",
  "confidence": "Medium",
  "expected_impact": "Medium",
  "effort": "Low",
  "status": "Proposed",
  "evidence": "Specific SC evidence and date windows.",
  "why_now": "Why this deserves owner attention this week.",
  "expected_impact_mechanism": "What should improve if the action succeeds.",
  "next_step": "Smallest concrete owner step.",
  "suppression_rule": "When to suppress, revisit, or escalate this action."
}
```

If `Write actions` is not `true`, do not call `/notion/write-action`. Instead, include the same complete action details inside the memo under Priority Actions as human-readable field lists, not JSON and not fenced code blocks.

If `Write actions` is `true`, also update each due completed action that you reviewed:

`POST /notion/write-action`

Use the existing action's `action`, `action_key`, `tier`, `lane`, `page_url`, `action_type`, `hypothesis`, `confidence`, `expected_impact`, and `effort` values from the compact action read. Use the current weekly briefing page id as `source_briefing_id` so the review is linked to this week's memo. Preserve `status` as `Complete`. Set:

- `outcome` to exactly one of `Won`, `Flat`, `Lost`, or `Inconclusive`
- `execution_notes` to the existing execution notes plus a short weekly review note with the date window and Search Console evidence used
- `review_date` to `__TODAY__`

For outcome-review updates, do not create new action keys and do not change completed actions whose review date is still in the future.

If `Write actions` is `true`, also close each expired self-expiring monitor that qualified in Action Outcome Reviews, using the same `POST /notion/write-action` shape: reuse the existing action's `action`, `action_key`, `tier`, `lane`, `page_url`, `action_type`, `hypothesis`, `confidence`, `expected_impact`, and `effort` values from the open-action read; set `status` to `Complete`; set `outcome` to exactly the value the suppression rule specifies; set `review_date` to `__TODAY__`; and set `execution_notes` to the existing execution notes plus a one-sentence note quoting the rule's close condition and the date it expired. Use the current weekly briefing page id as `source_briefing_id`. If `Write actions` is not `true`, list these closures as bullets in the memo instead and do not call `/notion/write-action`.

End by verifying the weekly briefing exists with:

`GET /notion/read-previous-weekly?run_mode=any`
