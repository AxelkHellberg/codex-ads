# Codex Ads

Codex Ads is a Codex-native plugin and local toolkit for paid-media audits, budget reviews, creative planning, client reporting, brand DNA extraction, asset prompt generation, and daily compatibility sync against a public upstream reference repository.

## What it ships

- Codex skills for `ads`, `ads-google`, `ads-meta`, `ads-youtube`, `ads-linkedin`, `ads-tiktok`, `ads-microsoft`, `ads-apple`, `ads-creative`, `ads-landing`, `ads-budget`, `ads-plan`, `ads-competitor`, `ads-math`, `ads-test`, `ads-report`, `ads-dna`, `ads-create`, `ads-generate`, and `ads-photoshoot`
- A Python CLI for deterministic local execution and automated verification
- Markdown, JSON, PDF, and placeholder asset outputs that match the paid-media workflow
- A daily upstream sync script that detects changes, regenerates derived metadata, verifies the repo, and can commit and push automatically

## Install

```bash
python3 -m pip install -e '.[dev]'
```

The plugin manifest lives at `.codex-plugin/plugin.json`. The runtime CLI is exposed as `codex-ads`.

## Command surface

```text
ads audit
ads google
ads meta
ads youtube
ads linkedin
ads tiktok
ads microsoft
ads apple
ads creative
ads landing
ads budget
ads plan
ads competitor
ads math
ads test
ads report
ads dna
ads create
ads generate
ads photoshoot
```

## Typical workflow

1. Provide a JSON payload or pasted metrics for one or more ad platforms.
2. Run `codex-ads audit --input <file>` to produce:
   - `ADS-AUDIT-REPORT.md`
   - `ADS-ACTION-PLAN.md`
   - `ADS-QUICK-WINS.md`
   - `ads-audit-summary.json`
3. Run `codex-ads report --summary ads-audit-summary.json` to generate `ADS-REPORT.pdf`.
4. Run `codex-ads dna --url https://example.com --html-file sample.html` or let Codex inspect the page directly.
5. Run `codex-ads create` and `codex-ads generate` to build briefs, asset prompts, and placeholder assets ready for Codex image generation.

## Example inputs

Individual platform commands accept either a direct platform object or a portfolio
object containing the requested platform. For example, `codex-ads google` requires
`platforms.google` when the input includes a `platforms` object; it reports an input
error if that entry is missing instead of scoring the portfolio root as Google
data. Omitting input still produces the existing missing-metrics assessment.

Sample fixtures for tests live in `tests/fixtures/`. The main audit schema is:

```json
{
  "business_type": "saas",
  "goal": "pipeline",
  "monthly_budget": 25000,
  "platforms": {
    "google": {
      "budget": 12000,
      "metrics": {
        "conversion_tracking_enabled": true,
        "enhanced_conversions_enabled": true,
        "wasted_spend_pct": 0.08
      }
    }
  }
}
```

Audit metrics use JSON booleans for boolean rules and finite JSON numbers for
numeric rules. Strings such as `"false"` or `"0.08"`, containers and non-finite
numbers produce warning findings rather than passing a rule or aborting the
audit. Missing metrics retain their existing warning behavior.

Fractional audit metrics, including spend shares, completion rates and coverage
ratios, use numbers from 0 to 1 inclusive (for example, `0.08` means 8%). Values
outside this range produce a warning finding with an explanation instead of a
pass/fail assessment. This applies to `wasted_spend_pct`, `fatigue_index`,
`learning_limited_pct`, `audience_overlap_pct`, `video_completion_rate`,
`form_completion_rate`, `campaigns_under_min_budget_pct`, `native_tiktok_ratio`,
`rsa_asset_coverage_pct`, `cpp_coverage_pct` and `search_match_broad_pct`. Counts,
durations, EMQ scores and budget-to-CPA multiples keep their existing thresholds.

Numeric audit metrics must also be nonnegative: negative counts, durations, EMQ
scores and budget-to-CPA multiples produce invalid-data warnings with the same
45-point score. Literal counts (`distinct_creatives`, `native_format_count`,
`audience_size`, `creative_angles`, `safe_zone_violations` and `tap_coverage_count`)
must also be whole numbers; fractional values produce the same invalid-data
warning. Integer-valued JSON numbers such as `4.0` remain accepted. Durations,
review ages, EMQ scores and budget-to-CPA multiples may remain fractional.
Valid scalar values retain their existing thresholds.

Audit inputs, `platforms`, each selected platform and its `metrics` must be JSON
objects. Explicit nulls, arrays and scalars in these positions are rejected with
a field-specific CLI usage error before writing reports. Omitted `platforms`
and `metrics` still default to empty objects. Individual platform commands accept
both direct platform objects and the portfolio wrapper shown above.

## Daily sync

The repository includes:

- `sync/upstream-map.yaml`
- `sync/upstream-state.json`
- `scripts/sync_upstream.py`

Run it locally:

```bash
python3 scripts/sync_upstream.py --verify
```

To let it stage, commit, and push after verification:

```bash
python3 scripts/sync_upstream.py --verify --commit --push
```

Generated upstream inventories are written under `sync/generated/`.

## Verification

```bash
python3 -m pytest
```
