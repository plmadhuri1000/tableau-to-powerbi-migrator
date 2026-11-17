# TABLEAU ASSIGNMENTS: migration status

Run 20261117_090959, generated 2026-11-17T11:02:30.

**Status: BLOCKED.**
- Converted: 62% of the workbook (35 of 56 objects).
- Converted with nothing left to decide: 48% (27 of 56).
- Confirmed to match Tableau: 1 of 26 calculations.

> Converted does not mean correct. Only the confirmed figure says anything about whether the numbers match Tableau.

## What this report measures

- **Converted:** an object was emitted or represented; it may still require review.
- **Confirmed:** the available validation evidence supports the checked comparison context.
- **Native worksheet:** a source worksheet materialized as an ordinary Power BI visual.
- **Review preview:** a diagnostic representation, not a migrated worksheet.
- **Suppressed:** no normal native visual was emitted for that worksheet.
- **Blocked:** unresolved gate issues prevent treating this run as deployment-ready.
- **Unknown/not checked:** evidence is missing and must not be treated as success.

For object-level evidence, open `workbook_summary.xlsx` and filter the Calculations and
Worksheets tabs. Use `actions.csv` to assign ownership and track dispositions.
Power BI Desktop runtime parity is separate from this static report.

## Next steps

1. **A table link could not be created:** Find the rows that repeat or have blank keys in the source, correct or remove them, then re-run.
2. **Some calculations need checking:** Compare the calculation's results with Tableau on a few points before relying on it.
3. **Check a suggested formula:** Compare product order total with Tableau on a few points, then decide whether to adopt the suggested DAX

7 more action(s) are in actions.csv.

## Why review is needed

- **Some calculations need checking.** The calculation's meaning depends on Tableau behaviour that is not proven to match the generated formula, such as table calculations, level-of-detail expressions, ranking, or parameter-driven logic. *Check:* Compare the calculation's results with Tableau on a few points before relying on it.
- **Some visuals need checking.** A chart's behaviour depends on Tableau settings (such as sorting, partitioning or grouping) that are not fully proven in Power BI. *Check:* Open the visual in Power BI and compare its values and sort order with the Tableau worksheet.
- **Table relationships need confirming.** Relationships were found in the Tableau model and have been mapped, but their direction or cardinality is not proven. *Check:* Confirm each relationship's direction and cardinality in the Power BI model view.
- **Access rules need a decision.** Tableau user filters or permissions were found, but the accelerator cannot tell which access rules must be recreated in Power BI. *Check:* Confirm with the business owner whether row-level security is needed, and set it up if so.
- **Manual review needed.** The accelerator could not prove this part of the migration matches Tableau. *Check:* Review this item against the Tableau workbook.
- **Layout needs checking.** The dashboard layout was converted approximately, so positions or sizes may differ from Tableau. *Check:* Review the page layout in Power BI against the Tableau dashboard.
- **Source data or worksheets need checking.** A source table or worksheet could not be fully read or materialised from the Tableau file. *Check:* Confirm the source data and worksheet are present in the Tableau file and rerun the migration.
- **Helper sheets were found.** Tableau worksheets that only create legends or helper values were found. They are not dashboard visuals. *Check:* Confirm they are not needed, then leave them out of the final report.
- **A table link could not be created.** Two tables are joined on a column whose values are not unique on either side, or the join key contains blank values. Power BI needs one side to be unique, so the link was not created, and visuals that depend on it cannot filter each other. *Check:* Find the rows that repeat or have blank keys in the source, correct or remove them, then re-run.


6 Tableau worksheet(s) were not created as visuals and need review. See the Worksheets tab in workbook_summary.xlsx.

Full technical detail is in migration_documentation.md and powerbi_developer_review.md.
