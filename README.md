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

## Daily sync

The repository includes:

- `sync/upstream-map.yaml`
- `sync/upstream-state.json`
- `scripts/sync_upstream.py`

Run it locally:

```bash
python3 scripts/sync_upstream.py --verify
```

Publishing with `--commit --push` requires the consumer checkout to be on
`main`, with its current commit exactly matching the freshly queried `main`
branch at the single configured `origin` push destination. Detached checkouts,
other branches, unpublished local commits, remote changes, and missing or
unreadable remote branches stop before sync work begins. Origin URLs that would
be rewritten again to a different destination during verification are rejected.
This prevents a sync
push from publishing unrelated committed history. Resolve these differences
explicitly before retrying, including after a failed push; sync does not retry
an unresolved publication. Commit-only syncs can still run on feature branches.
The branch, commit and push destination are reread after each remote query, and
the base is checked again before committing the candidate. The final push
remains non-forcing if the remote advances meanwhile. These checks do not lock
the checkout or remote against concurrent changes.

To let it stage, commit, and push after verification:

```bash
python3 scripts/sync_upstream.py --verify --commit --push
```

Generated upstream inventories are written under `sync/generated/`.

For both `codex-ads sync` and the standalone script, `--push` requires `--commit`.
An invalid combination exits with a usage error before reading sync configuration,
checking upstream, verifying, or changing files. The Python `sync_repo` API rejects
`push=True, commit=False` with `ValueError` at the same boundary. Omitting both
options keeps the update local; `--commit` alone creates a local sync commit.

The `tracked_branch` in `sync/upstream-state.json` controls both the remote-head
lookup and the shallow clone. A configured release branch can be synced even
when its commits are absent from the upstream default branch.

Sync starts with a shallow upstream clone. If the previous checkpoint is older
than that history window, it fetches the checkpoint before calculating the change
inventory. An unavailable checkpoint stops the sync without advancing its state
or replacing generated inventories.

With `--verify`, tests inspect the proposed generated output before the checkpoint
advances. If verification fails, sync restores the previous generated files and
removes newly created outputs, leaving the confirmed inventory and checkpoint
together for the next attempt.

With `--commit`, a failed local staging or commit operation restores the previous
checkpoint bytes and its original index entry when Git confirms that `HEAD` did
not change. Generated candidate inventories remain available for inspection;
after fixing the local failure, rerunning sync rebuilds and commits the update.
A failed push, changed `HEAD`, or unavailable `HEAD` read-back preserves the
candidate checkpoint. Inspect local and remote history before recovering those
outcomes; sync does not automatically retry a failed push.

## Verification

```bash
python3 -m pytest
```
