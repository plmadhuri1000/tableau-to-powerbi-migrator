# Power BI Developer Review

**Workbook:** KPI Designs

**Migration readiness:** `READY_WITH_REVIEW`

**Review items:** 7

**Deployment gate:** `REVIEW_PENDING` - 0 blocker(s), 3 must-review, 4 checklist, 0 signed off

## Purpose

Developer review is required for 175 of 282 calculations marked REVIEW_REQUIRED, 2 marked UNSUPPORTED, and all 57 worksheet visuals. Although 105 calculations are marked GENERATED, this does not establish numerical parity or runtime success. Runtime review records 90 deferred DAX items and 237 removed visual bindings. The final review records 8 review items; best-effort review items require Power BI developer validation.

The generated Power BI artifact contains both automatically migrated content and best-effort implementations. Items in this document must be reviewed before production deployment.

## Review Tiers and Decision Rules

- **BLOCKER:** resolve the technical issue or provide a traceable authorized disposition
  before deployment; changing a label alone is not remediation.
- **MUST_REVIEW:** inspect the affected calculation, filter, visual or security behavior
  and record the evidence and reviewer decision.
- **CHECKLIST:** complete the normal functional and operational acceptance checks.
- **Signed off:** indicates a recorded approval, not that the underlying source was changed.

For each issue, inspect the affected source object, compare its Power BI implementation,
document actual-versus-expected behavior, identify the corrective action and capture
reviewer evidence. Never interpret an absent validation result as a pass.

## Review Summary

| # | Priority | Category | Item | Tier | Signed off |
|---:|---|---|---|---|---|
| 1 | HIGH | DAX | Review unresolved DAX translations | MUST_REVIEW | No |
| 2 | HIGH | FUNCTIONAL_COVERAGE | SOURCE_WORKSHEETS_SUPPRESSED | MUST_REVIEW | No |
| 3 | HIGH | SECURITY | Complete Power BI security review | CHECKLIST | No |
| 4 | MEDIUM | MODEL | Test migrated parameter behavior | CHECKLIST | No |
| 5 | MEDIUM | MODEL | Verify model relationships and date design | CHECKLIST | No |
| 6 | MEDIUM | VISUAL | Review dashboard layout fidelity | CHECKLIST | No |
| 7 | MEDIUM | FUNCTIONAL_COVERAGE | Some Tableau worksheets were not converted | MUST_REVIEW | No |

## Detailed Review Items

### 1. Review unresolved DAX translations

**Priority:** HIGH

**Category:** DAX

**Tier:** MUST_REVIEW (issue id `DAX_SEMANTIC_REVIEW`)

**Signed off:** No

**Source:** AI Review Agent, Optimization Analyzer

**Reason**

Some Tableau calculations remain review-gated and require semantic validation.

**Developer action**

Reconcile each calculation against Tableau results, especially LOD, table calculation, ranking, parameter, and filter-context behavior.

**Affected objects**

- (ZN(COUNTD([Customer Name])) - LOOKUP(ZN(COUNTD([Customer Nam...
- (ZN(SUM([Profit])) - LOOKUP(ZN(SUM([Profit])), FIRST())) / AB...
- (ZN([Profit Ratio]) - LOOKUP(ZN([Profit Ratio]), FIRST())) / ...
- ([Customers | LM])
- ([Customers | LY])
- ([Profit Ratio | LM])
- ([Profit Ratio | LY])
- ([Profit | LM])
- ([Profit | LY])
- COUNTD(IF YEAR([Order Date]) = {YEAR(MAX([Order Date])) - 1} ...
- Customer Name | AM | Lines
- Customers | % Expected
- Customers | % Expected vs Capped
- Customers | % LMLY
- Customers | % Target
- Customers | % Target | Capped
- Customers | LM
- Customers | LM | Delta Delta
- Customers | LM | Goal
- Customers | LM | Hit Target?
- Customers | LY
- Customers | Month | YoY
- Customers | Month | YoY | Ref +
- Customers | Month | YoY | Ref -
- Customers | Target
- Customers | YTD Actual
- DATEPART("month", DATETRUNC('month', [Order Date])) - {MIN(DA...
- Full Months
- IF COUNTD(IF YEAR([Order Date]) = {YEAR(MAX([Order Date]))} A...
- IF [Customers | % LMLY] < 0 THEN [Customers | % LMLY] END
- IF [Customers | % LMLY] = 0 THEN [Customers | % LMLY] END
- IF [Customers | % LMLY] > 0 THEN [Customers | % LMLY] END
- IF [Orders | % LMLY] <= 0 THEN [Orders | % LMLY] END
- IF [Orders | % LMLY] > 0 THEN [Orders | % LMLY] END
- IF [Profit | % LMLY] < 0 THEN [Profit | % LMLY] END
- IF [Profit | % LMLY] <= 0 THEN [Profit | % LMLY] END
- IF [Profit | % LMLY] = 0 THEN [Profit | % LMLY] END
- IF [Profit | % LMLY] > 0 THEN [Profit | % LMLY] END
- IF [Profit | % LMLY] > 0 THEN [Profit | % LMLY] END (2)
- IF [Rolling Month] = 11 THEN [Customers | Month | YoY] END
- IF [Rolling Month] = 11 THEN [Profit Ratio | Month | YoY] END
- IF [Rolling Month] = 11 THEN [Profit | Month | YoY] END
- LAST() < 11
- MIN(1.0) (6)
- MIN(1.0) (7)
- Orders | % LMLY
- Orders | LM
- Profit Ratio | % Expected
- Profit Ratio | % LMLY
- Profit Ratio | % Target
- Profit Ratio | AM | Lines
- Profit Ratio | LM
- Profit Ratio | LM | Delta Delta
- Profit Ratio | LM | Goal
- Profit Ratio | LM | Hit Target?
- Profit Ratio | LY
- Profit Ratio | Month | YoY
- Profit Ratio | Month | YoY | Ref +
- Profit Ratio | Month | YoY | Ref -
- Profit Ratio | Target
- Profit Ratio | YTD
- Profit | % Expected
- Profit | % Expected vs Capped
- Profit | % LMLY
- Profit | % Target
- Profit | % Target | Capped
- Profit | AM | Lines
- Profit | LM
- Profit | LM | Delta Delta
- Profit | LM | Goal
- Profit | LM | Hit Target?
- Profit | LY
- Profit | Loc
- Profit | Month | YoY
- Profit | Month | YoY | Ref +
- Profit | Month | YoY | Ref -
- Profit | Target
- Profit | YTD
- R13 | TF
- Rolling Month
- SIGN([Customers | LM | Delta Delta])
- SIGN([Customers | LM | Delta Delta]) (2)
- SIGN([Profit Ratio | LM | Delta Delta])
- SIGN([Profit | LM | Delta Delta])
- SUM(IF YEAR([Order Date]) = {YEAR(MAX([Order Date])) - 1} THE...
- SUM(IF YEAR([Order Date]) = {YEAR(MAX([Order Date])) - 1} THE... (2)
- SUM(IF YEAR([Order Date]) = {YEAR(MAX([Order Date])) - 1} THE... (3)
- SUM(IF YEAR([Order Date]) = {YEAR(MAX([Order Date]))} AND [Or...
- SUM(IF YEAR([Order Date]) = {YEAR(MAX([Order Date]))} AND [Or... (2)
- SUM(IF YEAR([Order Date]) = {YEAR(MAX([Order Date]))} AND [Or... (3)
- Sales | % Expected
- Sales | % Expected vs Capped
- Sales | % LMLY
- Sales | % Target
- Sales | % Target | Capped
- Sales | AM | Lines
- Sales | LM
- Sales | LM | Arrow Down
- Sales | LM | Arrow Up
- Sales | LM | Delta Delta
- Sales | LM | Goal
- Sales | LM | Hit Target | +
- Sales | LM | Hit Target | -
- Sales | LM | Hit Target?
- Sales | LY
- Sales | Month | YoY
- Sales | Month | YoY | Ref +
- Sales | Month | YoY | Ref -
- Sales | Target
- Sales | YTD
- [Customers | % LMLY] > 0
- [Profit | % LMLY] > 0
- most recent year

- [ ] Reviewed
- [ ] Validated against Tableau
- [ ] Power BI implementation approved

### 2. SOURCE_WORKSHEETS_SUPPRESSED

**Priority:** HIGH

**Category:** FUNCTIONAL_COVERAGE

**Tier:** MUST_REVIEW (issue id `VISUAL_SEMANTIC_REVIEW`)

**Signed off:** No

**Source:** Artifact Validator, Optimization Analyzer

**Reason**

52 of 57 source worksheet visuals were suppressed. Structural validity does not establish functional dashboard migration.

**Developer action**

Resolve or explicitly validate this item before production deployment.

**Affected objects**

- Customer Line Delta
- Customer Name Blue
- Customer Name Blue Text
- Customers AM Line
- Customers Basic KPI
- Customers Color
- Customers Delta KPI
- Customers Line % Change
- Customers | AM KPI
- John KPI Customers
- John KPI Profit
- John KPI Profit Margin
- John KPI Sales
- Labels
- Percent of Total
- Profit AM Line
- Profit Basic KPI
- Profit Blue
- Profit Blue Text
- Profit Color
- Profit Delta KPI
- Profit Line % Change
- Profit Line Delta
- Profit Ratio AM Line
- Profit Ratio Basic KPI
- Profit Ratio Blue
- Profit Ratio Blue Text
- Profit Ratio Color
- Profit Ratio Delta KPI
- Profit Ratio Line % Change
- Profit Ratio Line Delta
- Profit Ratio | AM KPI
- Profit | AM KPI
- Sales AM Line
- Sales Basic KPI
- Sales Blue
- Sales Blue Text
- Sales Color
- Sales Delta KPI
- Sales Line % Change
- Sales Line Delta
- Sales | AM KPI
- Sheet 123
- Sheet 123 (2)
- Sheet 123 (3)
- Sheet 123 (4)
- Toan | KPI
- Twilio | Detail
- Twilio | KPI
- basic
- basic (2)
- blue kpis
- gov
- nytimes
- original
- pct to total
- project

- [ ] Reviewed
- [ ] Validated against Tableau
- [ ] Power BI implementation approved

### 3. Complete Power BI security review

**Priority:** HIGH

**Category:** SECURITY

**Tier:** CHECKLIST (issue id `SECURITY_REVIEW_REQUIRED`)

**Signed off:** No

**Source:** AI Review Agent, Artifact Validator, Optimization Analyzer, Security Assessment

**Reason**

Security cannot be considered complete from the available Tableau workbook metadata.

**Developer action**

Confirm Tableau user filters, permissions, entitlement logic, and whether Power BI RLS is required before deployment.

**Affected objects**

- NOT_ASSESSED

- [ ] Reviewed
- [ ] Validated against Tableau
- [ ] Power BI implementation approved

### 4. Test migrated parameter behavior

**Priority:** MEDIUM

**Category:** MODEL

**Tier:** CHECKLIST (issue id `MODEL_TEST_MIGRATED_PARAMETER_BEHAVIOR`)

**Signed off:** No

**Source:** AI Review Agent

**Reason**

The parameters "Pretend Today Is" and "Sales Target" require behavior review; generated parameter artifacts alone do not prove the source interactions were preserved.

**Developer action**

Test defaults, allowed values, selection behavior, dependent calculations, and visual responses against Tableau.

- [ ] Reviewed
- [ ] Validated against Tableau
- [ ] Power BI implementation approved

### 5. Verify model relationships and date design

**Priority:** MEDIUM

**Category:** MODEL

**Tier:** CHECKLIST (issue id `MODEL_RELATIONSHIP_REVIEW`)

**Signed off:** No

**Source:** AI Review Agent

**Reason**

The artifact reports zero relationships, and migrated measures derive year logic directly from fact-table dates. The supplied evidence does not establish whether relationships are required or whether date semantics are preserved.

**Developer action**

Compare the target model to the source data semantics, confirm whether relationships are required, and evaluate a date dimension without changing Tableau behavior.

- [ ] Reviewed
- [ ] Validated against Tableau
- [ ] Power BI implementation approved

### 6. Review dashboard layout fidelity

**Priority:** MEDIUM

**Category:** VISUAL

**Tier:** CHECKLIST (issue id `DASHBOARD_LAYOUT_REVIEW`)

**Signed off:** No

**Source:** AI Review Agent

**Reason**

Source placements were transformed to Power BI coordinates, but layout equivalence is not guaranteed.

**Developer action**

Inspect spacing, overlap, titles, alignment, responsiveness, and readability across the generated pages in Power BI Desktop.

- [ ] Reviewed
- [ ] Validated against Tableau
- [ ] Power BI implementation approved

### 7. Some Tableau worksheets were not converted

**Priority:** MEDIUM

**Category:** FUNCTIONAL_COVERAGE

**Tier:** MUST_REVIEW (issue id `SOURCE_WORKSHEET_COVERAGE_REVIEW`)

**Signed off:** No

**Source:** Artifact Validator

**Reason**

52 of 57 source worksheet visuals were suppressed. Structural validity does not establish functional dashboard migration.

**Developer action**

Inspect withheld worksheets and verify migrated dashboards before deployment.

- [ ] Reviewed
- [ ] Validated against Tableau
- [ ] Power BI implementation approved

## Suggested Review Procedure

1. Open the generated PBIP in a supported Power BI Desktop environment and confirm refresh.
2. Reconcile source tables, keys, row counts and relationship propagation.
3. Test calculated values at grand-total and grouped/filter/parameter contexts.
4. Compare each source worksheet with the actual native visual, not with its AI plan.
5. Confirm dashboard interactions, filtering, selections, tooltips and sorting.
6. Review data security, refresh credentials, access roles and performance.
7. Re-run static validation and capture runtime parity evidence where available.
8. Resolve or explicitly disposition open issues with the approver and supporting evidence.

## Final Sign-off Checklist

- [ ] Data refresh completed successfully
- [ ] Source and Power BI totals reconciled
- [ ] Relationship cardinality and filter direction validated
- [ ] Review-required DAX validated
- [ ] Tableau LOD/table-calculation behavior validated
- [ ] Parameter behavior validated
- [ ] Deferred filters implemented or explicitly accepted
- [ ] Dashboard layout and visual fidelity reviewed
- [ ] Power BI security/RLS requirements confirmed
- [ ] Performance reviewed with representative data volume
- [ ] Business owner sign-off completed
- [ ] Power BI developer sign-off completed

## Deployment Decision

Current migration status: **READY_WITH_REVIEW**

Production deployment should proceed only after all required blocker items are resolved or explicitly approved.
