# SEO Intelligence Agent

Two Claude managed agents that read Search Console and GA4 for an online store, decide what (if anything) deserves the owner's attention, and keep a tracked action ledger in Notion.

It runs in production for [Everglade Athletics](https://evergladeathletics.com), a training-equipment brand I own. The daily agent has been writing a morning operations briefing since April 2026, and the weekly agent a Monday strategy memo since May 2026.

This repo is the published copy of that system, extracted from the private storefront repo. Account identifiers are replaced with placeholders and a few business-specific priorities are generalized (see [What was changed for publication](#what-was-changed-for-publication)). The code, prompts and guardrails are otherwise as deployed.

## What it does

| | Daily agent | Weekly agent |
|---|---|---|
| Runs | Every morning, GitHub Actions cron | Mondays, GitHub Actions cron |
| Model | Claude Sonnet | Claude Opus |
| Reads | 16 gateway pulls: Search Console (3, 7 and 90 day views, pages, devices, sitemaps), GA4, and the open action ledger | Raw Search Console data, the last 14 daily briefings, the previous weekly memo, open and completed actions |
| Writes | A 12-section operations briefing to Notion | An 11-section staff memo, 3 to 5 ranked actions, and outcome reviews of finished actions |
| Job | Detect real anomalies, validate shipped changes, flag broken plumbing | Decide what work deserves owner time next week |

The owner accepts, rejects or defers each proposed action in Notion. The agents get analytics data and two Notion databases through the gateway. They have no access to the store or its code.

## Architecture

```mermaid
flowchart LR
    GH["GitHub Actions<br/>(cron + manual run)"] -->|"prompt with repo context"| MA["Claude managed agent<br/>session"]
    MA -->|"one API key"| GW["SEO Data Gateway<br/>(Cloud Function, Python)"]
    GW --> SC["Search Console API"]
    GW --> GA["GA4 Data API"]
    GW <--> N[("Notion<br/>SEO Briefings + SEO Actions")]
    GH -->|"read back and verify"| GW
    N --> O["Owner review"]
```

How a run works:

1. The nightly workflow checks the gateway is healthy and can read Notion before it spends any tokens.
2. It builds the prompt from the repo it runs in: recently shipped SEO changes, which SEO controls already exist in the code, and the current internal-link index. The weekly run also injects the operating principles and their version.
3. It confirms the saved agent is still on the intended model, and corrects it if not.
4. It starts a managed-agent session, sends the prompt and polls.
5. The agent pulls data through the gateway, applies the thresholds and writes its briefing to Notion through the gateway.
6. The workflow reads the briefing back and checks that it is from this run and, for the daily, that every section is present. It does not take the agent's word that it finished.
7. If no verified briefing appears, it retries once in a fresh session, then fails with a sanitized summary of the session.

## Design decisions

**A gateway between the agent and the data.** Hosted agent environments send traffic through a TLS-inspecting proxy, and Google's APIs reject those calls. The gateway runs inside GCP as a read-only service account with no key files and calls Google directly. The agent holds one revocable gateway key and nothing else: no Google credentials and no Notion token. The gateway also returns compact, pre-shaped data, which keeps the agent's context small.

**Search Console first.** At small scale, GA4 traffic is polluted by the owner's own visits. The prompts rank Search Console as primary evidence and require any GA4-derived insight to be labelled low confidence. No priority action may rest on GA4 traffic alone.

**Thresholds before opinions.** Every signal type has a minimum-evidence rule, such as impression floors for position movement, decay and CTR work. Counts written to Notion must be literal. "No qualifying signal" is a valid section and a quiet briefing counts as a successful run.

**The agent knows what already shipped.** Each run is told which changes shipped recently and which controls already exist in the code, so it recommends validating or monitoring a shipped fix where a naive agent would recommend building it again.

**An action ledger with stable keys.** Every proposed action carries a key, evidence, confidence, effort, a next step and a suppression rule. Open actions suppress duplicates. Only the weekly agent writes to the ledger. Finished actions get an outcome review against later Search Console data: Won, Flat, Lost or Inconclusive, with Inconclusive preferred over false certainty.

**Operating principles as a versioned file the agent cannot edit.** [`principles/operating-principles.md`](principles/operating-principles.md) holds the owner's judgment: the source-of-truth order, an originality bar for content, restraint on young-domain churn, and one growth bet per week. The agent applies it and may raise at most one "drift" flag per run when data directly contradicts a principle. Only the owner edits the file, and the [changelog](principles/operating-principles-changelog.md) records why.

**Verify the write, not the claim.** Writes are idempotent, keyed by date, type and run mode for briefings and by action key for actions. After a gateway timeout the agent must read back before it retries. The workflow's own verification is the final check.

## What is in this repo

| Path | What it is | Where it lives in the storefront repo |
|---|---|---|
| [`gateway/`](gateway/) | The Cloud Function: Search Console, GA4 and Notion endpoints, Markdown-to-Notion conversion, deploy script | `infra/seo-data-gateway/` |
| [`workflows/`](workflows/) | The nightly and weekly GitHub Actions workflows, including the daily agent's full prompt | `.github/workflows/` |
| [`prompts/seo-weekly-agent.md`](prompts/seo-weekly-agent.md) | The weekly strategy agent's prompt template | `.github/prompts/` |
| [`principles/`](principles/) | The operating principles and their changelog | `.seo-agent/` |

The workflows are reference copies. They sit outside `.github/workflows/` here so they do not run in this repo, and they read files that exist only in the storefront repo (its change log, its page routes and a keyword ownership map).

## Running your own

You would need:

- A GCP project with a service account that has read access to your Search Console property and GA4 property. See [`gateway/README.md`](gateway/README.md) for deployment and the endpoint list.
- Two Notion databases, SEO Briefings and SEO Actions, shared with a Notion integration. The property names the gateway expects are in `gateway/main.py`.
- Two Claude managed agents and an environment for them to run in.
- Repository secrets: `ANTHROPIC_API_KEY`, `SEO_GATEWAY_API_KEY` and `SEO_WEEKLY_AGENT_ID`.
- The workflows copied into `.github/workflows/`, with the placeholders filled in and the repo-context steps pointed at your own files.

## What was changed for publication

- The GCP project, service account, function URL, GA4 property ID, Notion database IDs, and agent and environment IDs are placeholders.
- Site defaults in the gateway point at `example.com`.
- In the operating principles, which product verticals get priority is generalized.
- Site-specific keyword and article-slug patterns are removed from one filter in the nightly workflow.
- The keyword ownership map the weekly agent reads is not included.

## History

The system was built between April and November 2026 across 42 commits in the private repo. The gateway is at its tenth version; its changelog is at the top of `gateway/main.py`.

## About

Built by Rusty at Cigar City Consulting, Tampa, Florida. I design go-to-market and revenue systems and the AI operations that run on them. The code here was written with AI coding agents working to my specs and review.
