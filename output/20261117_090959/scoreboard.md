# Accelerator scoreboard - run 20261117_090959

## Headline

- **Confirmed to match Tableau:** 8 of 439 calculations (1.8%). Runtime checks in Power BI: 0.
- **Auto-generated DAX (not proven correct):** 188 of 439 calculations have DAX generated with no review flag (42.8%).

## Reading the Portfolio Results

This scoreboard is generated from the workbooks present in this run; it does not assume
a fixed workbook inventory or outcome. Counts reflect available evidence, not AI estimates.
Generated worksheet coverage counts ordinary source-worksheet visuals, excluding
review-only previews; totals cannot establish correct DAX, filters or layout on their own.
Missing or failed workbook processing should be interpreted as incomplete, never as zero risk.

## Workbook Outcomes

| Workbook | Complexity | Calcs | Auto DAX | Generated worksheets | Review previews | Suppressed | Dropped bindings | Verified calcs | Runtime verified | Mismatches | Gate | Blockers / Must-review / Checklist | Outcome |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|
| financial_dashboard | RED | 37 | 81.1% | 4 / 13 | 2 | 7 | 3 | 1 (2.7%) | 0 | 0 | REVIEW_PENDING | 0 / 3 / 2 | ARTIFACT_GENERATED |
| HR Data | GREEN | 6 | 83.3% | 6 / 8 | 0 | 2 | 1 | 0 (0.0%) | 0 | 0 | REVIEW_PENDING | 0 / 4 / 2 | ARTIFACT_GENERATED |
| KPI Designs | RED | 282 | 37.2% | 5 / 57 | 0 | 52 | 245 | 1 (0.4%) | 0 | 0 | REVIEW_PENDING | 0 / 3 / 4 | ARTIFACT_GENERATED |
| Portifolio_Tableau | AMBER | 16 | 87.5% | 17 / 20 | 0 | 3 | 7 | 5 (31.2%) | 0 | 0 | REVIEW_PENDING | 0 / 3 / 3 | ARTIFACT_GENERATED |
| sales & customer dashboard | AMBER | 44 | 47.7% | 0 / 12 | 3 | 9 | 7 | 0 (0.0%) | 0 | 0 | BLOCKED | 1 / 3 / 4 | ARTIFACT_GENERATED |
| Sample_Superstore | AMBER | 28 | 21.4% | 5 / 12 | 0 | 7 | 26 | 0 (0.0%) | 0 | 0 | REVIEW_PENDING | 0 / 3 / 3 | ARTIFACT_GENERATED |
| TABLEAU ASSIGNMENTS | RED | 26 | 26.9% | 10 / 16 | 0 | 6 | 4 | 1 (3.8%) | 0 | 0 | BLOCKED | 1 / 4 / 4 | ARTIFACT_GENERATED |

## What blocks conversion

168 calculations are marked not converted. Fixing the largest pattern first gives the most progress.

| Pattern | Calculations not converted |
|---|---:|
| LOD expression | 78 |
| Table calculation | 36 |
| Aggregate measure | 21 |
| Parameter-driven | 18 |
| Row-level calculation | 15 |

**Portfolio:** 439 calculations, 188 auto-generated (42.8%), 8 numerically verified (1.8%), 0 verified against real Power BI execution, 0 mismatches.

Definitions: *Auto DAX* = generated with no review flag / all calculations. *Verified* = static match not review-gated, or runtime match, / all calculations. *Generated worksheets* counts normal materialized visuals (not runtime parity). *Review previews* are diagnostic and excluded from migration success. *Dropped bindings* counts fields/calculations removed from visuals because Power BI could not use them (for example text measures as chart values or colours): each one is a place the visual differs from Tableau. A verified match proves the grand-total context only. *Runtime verified* needs the runtime_parity.py harness; zero means Power BI execution has not been compared yet.

## Verification and Release Interpretation

1. Reconcile worksheet inventory with ordinary native visuals and separately count previews.
2. Inspect dropped bindings and calculation blockers before relying on dashboard results.
3. Compare numerical results in relevant filter contexts; a static match alone is limited evidence.
4. Test the PBIP in Power BI Desktop before claiming runtime parity or deployment readiness.
5. Record developer dispositions for blockers, must-review items and security findings.

Figures under the optional effort section are estimates supplied to the scoreboard,
not measured time savings unless an independent time study was performed.
