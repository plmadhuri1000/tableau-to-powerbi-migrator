"""Compact, context-grounded few-shot guidance shared across migration agents.

These are conceptual examples, not certified Tableau/Power BI parity evidence.
Never substitute the example table/field names for actual workbook bindings.
"""
import os

_DAX = '''Illustrative decision examples (not reusable field names or certified parity):
A. Input SUM([Amount]) with target_reference 'Fact'[Amount] and numeric measure intent.
   Output status GENERATED, dax_expression SUM('Fact'[Amount]).
   Only when aggregation granularity, binding, and type are supplied.
B. Input COUNTD([Customer ID]) with target_reference 'Fact'[Customer ID].
   Output status GENERATED, dax_expression DISTINCTCOUNT('Fact'[Customer ID]) only when the source and target null/blank semantics and grain are compatible; otherwise REVIEW_REQUIRED.
C. Input WINDOW_MAX(SUM([Amount])) without Tableau addressing, partition/order and visual context.
   Output REVIEW_REQUIRED, dax_expression null. Do not invent MAX('Fact'[Amount]).
D. Input {FIXED [Region]: SUM([Amount])} with no confirmed source filter order or target model relationships.
   Output REVIEW_REQUIRED, dax_expression null. Do not claim CALCULATE/ALLEXCEPT is always equivalent.
E. Input [Metric] / [Count] when both dependencies have exact, validated target measure references.
   Output GENERATED, dax_expression DIVIDE([Metric], [Count]) only when operand meanings and numeric types are proved.
Never copy Fact, Amount, Customer ID, Metric or Count into output unless explicitly present in supplied target bindings.'''

_VISUAL = '''Illustrative worksheet-to-visual decisions (not workbook-specific):
A. Categorical dimension on Rows, numeric aggregated measure on Columns, mark Bar, both bound, no unresolved filters: candidate CLUSTERED_BAR_CHART, PLANNED only when all bindings and encodings are supported.
B. Date on Columns, measure on Rows, mark Line, both bound: LINE_CHART if sorting, date granularity and filters can be preserved; otherwise REVIEW_REQUIRED.
C. One validated numeric measure on Text/Label, no grouping or problematic mark encodings: MULTI_ROW_CARD or CARD only when supported by the artifact writer; otherwise REVIEW_REQUIRED.
D. WINDOW_MAX-derived value on visual axis without addressing/partition context: REVIEW_REQUIRED, not PLANNED.
E. Measure Names axis or dynamic dimension parameter without confirmed field mapping: REVIEW_REQUIRED or UNSUPPORTED according to source evidence, not a fabricated category axis.
Never copy illustrative field names, invent visual roles, or change worksheet title. Every example is conditional, not proof of semantic parity.'''


def few_shot_guidance(agent):
    """Return bounded guidance; disable with TABLEAU_AGENT_EXAMPLES=0."""
    if os.environ.get('TABLEAU_AGENT_EXAMPLES', '1').strip().lower() in {'0', 'false', 'off'}:
        return ''
    return '\n\n' + (_DAX if agent == 'dax' else _VISUAL if agent == 'visual' else '')


# Batch-specific, bounded examples. These are *decision* exemplars rather than
# runnable artifacts; actual target names must always come from model bindings.
_BATCH_DAX = {
    "aggregate": "SUM([Amount]) with a verified numeric column -> SUM('BoundTable'[BoundColumn]); if the field is not bound, REVIEW_REQUIRED.",
    "distinct": "COUNTD([Identifier]) -> DISTINCTCOUNT('BoundTable'[BoundId]) only after verifying Tableau NULL and DAX BLANK semantics and aggregation grain.",
    "lod": "{ FIXED [Dimension]: SUM([Amount]) } -> REVIEW_REQUIRED unless grouping, filter order and relationships establish a faithful DAX context.",
    "window": "WINDOW_MAX(SUM([Amount])) -> REVIEW_REQUIRED without partition, addressing, ordering and the worksheet evaluation context.",
    "parameter": "IF YEAR([Date]) = [Parameters].[Year] THEN [Amount] END -> resolve the typed parameter and bound date column before generating period DAX; otherwise REVIEW_REQUIRED.",
    "rank": "INDEX() or RANK() -> REVIEW_REQUIRED without explicit partition, sorting, and tie semantics.",
    "division": "[Numerator]/[Denominator] -> DIVIDE([Validated Numerator],[Validated Denominator]) only when both measures are available and zero handling is compatible.",
}
_BATCH_VISUAL = {
    "bar": "Bound categorical Rows and aggregated numeric Columns, Bar marks -> CLUSTERED_BAR_CHART candidate when sort, filters, and encodings are supported.",
    "line": "Bound ordered date Columns and numeric Rows, Line marks -> LINE_CHART candidate only if date grain and filters are preserved.",
    "card": "Single bound numeric Text/Label measure, no categories -> single-value visual compatible with the writer; otherwise REVIEW_REQUIRED.",
    "table": "Discrete dimensions and bound measures in text table -> TABLE candidate when per-cell grain and filtering can be preserved.",
    "complex": "Unresolved table calculation, Measure Names, or dynamic dimension axis -> REVIEW_REQUIRED until partitioning or dynamic bindings are verified.",
}



# More demanding, bounded examples use fictional model names.  They document
# decision conditions rather than asserting universal Tableau/DAX equivalence.
_COMPLEX_DAX = {
    "nested_lod": """COMPLEX LOD: Tableau { FIXED [Customer ID] : SUM([Sales]) } embedded in AVG(...). First determine whether Tableau evaluates per customer row, per distinct customer, or worksheet grain. If physical Customer ID and Sales bindings plus filter order are verified, a candidate may need an intermediate customer-grain table (e.g. AVERAGEX(SUMMARIZE('Fact', 'Fact'[CustomerId], "CustomerSales", SUM('Fact'[Sales])), [CustomerSales])). This is illustrative ONLY: relationships, context filters, nulls, and duplicate customers must be checked. Without those facts, REVIEW_REQUIRED with null DAX; never substitute AVERAGE('Fact'[Sales]).""",
    "nested_window": """COMPLEX TABLE CALC: WINDOW_MAX(SUM([Sales])) / WINDOW_SUM(SUM([Sales])) requires Tableau partition, addressing, sort, frame, and table calculation nesting. A visual-total or ALLSELECTED expression is only a candidate when the target visual/filter context demonstrably matches; otherwise REVIEW_REQUIRED with null DAX. Do not turn WINDOW_MAX into MAX of raw rows.""",
    "nested_parameter": """COMPLEX PARAMETER/DATE: IF [Parameters].[Year Mode] = 'PY' THEN SUM(IF YEAR([Order Date]) = [Parameters].[Year]-1 THEN [Sales] END) ELSE SUM(IF YEAR([Order Date]) = [Parameters].[Year] THEN [Sales] END) END. Resolve BOTH typed parameter bindings, allowed selections/defaults, verified fact/date references and filter behavior. A guarded candidate may use SWITCH(SELECTEDVALUE('Mode'[Value], 'CY'), 'PY', CALCULATE(SUM('Fact'[Sales]), FILTER('Fact', YEAR('Fact'[OrderDate]) = SELECTEDVALUE('Year'[Value])-1)), CALCULATE(...)). Names are placeholders; REVIEW_REQUIRED when year selection or filter context is unknown.""",
    "ranking": """COMPLEX RANK: RANK_DENSE(SUM([Sales])) and INDEX() can depend on the displayed domain, partition, ordering, ties and missing marks. RANKX(ALLSELECTED(...)) is NOT automatically equivalent. Require complete worksheet table-calculation metadata and validated axis grain, otherwise REVIEW_REQUIRED/null.""",
    "fixed_filters": """COMPLEX FIXED FILTER ORDER: { FIXED [Region] : COUNTD([Customer ID]) } ignores ordinary dimension filters but is affected by context/data-source/extract filters in Tableau. CALCULATE(DISTINCTCOUNT(...), ALLEXCEPT(...)) is NOT universally equivalent; identify source filter classes and model relationship propagation first. When unproven return REVIEW_REQUIRED/null.""",
}
_COMPLEX_VISUAL = {
    "dual_axis": """COMPLEX DUAL AXIS: Tableau date Columns + SUM(Sales) bars and SUM(Profit Ratio) line, dual axes possibly synchronized. Candidate LINE_AND_CLUSTERED_COLUMN_CHART only if BOTH axes' numeric roles, independent scales, secondary-axis policy, sort and bindings are proved; otherwise REVIEW_REQUIRED. Do not drop a measure or silently synchronize axes.""",
    "heatmap": """COMPLEX HEATMAP: Tableau discrete Region rows x Product Category columns, Square Marks color=SUM(Sales), size=COUNTD(Orders), with Top-N and categorical filters. A MATRIX with conditional formatting is a candidate only if both color measure and size encoding are preserved or explicitly reported as a fidelity gap; never declare fully PLANNED if size encoding is lost.""",
    "dynamic_measures": """COMPLEX MEASURE NAMES: Tableau Measure Names/Measure Values selecting Sales, Profit, Quantity via filters. Use exactly the supplied selected members, target measure bindings and order. Multiple KPI/table fields may require separate visual roles; never invent a Measure Names column. If members or one measure's DAX is unresolved, REVIEW_REQUIRED.""",
    "table_calc_visual": """COMPLEX RUNNING TOTAL: Tableau line chart by month uses RUNNING_SUM(SUM([Sales])) with restart per Region and Month addressing. Require verified partition, direction, date sort, missing-value behavior and DAX measure equivalence; an ordinary SUM([Sales]) line is not equivalent. REVIEW_REQUIRED if any semantic input is absent.""",
    "scatter": """COMPLEX SCATTER: Tableau Circle marks with SUM(Sales) on X, AVG(Discount) on Y, Customer ID on Detail, Profit on Size, Region on Color, Top-N filter. Candidate SCATTER_CHART only when all role bindings and granularity agree; dropping Detail changes point counts and requires REVIEW_REQUIRED.""",
}

def select_batch_examples(agent, batch, limit=3):
    """Select relevant safety examples without inspecting names as workbook IDs.

    Only formula/structural evidence is used. Caps prompt overhead and never
    changes the generated decision or its validation requirements.
    """
    if os.environ.get('TABLEAU_AGENT_EXAMPLES', '1').strip().lower() in {'0', 'false', 'off'}:
        return ''
    if not isinstance(batch, (list, tuple)):
        return ''
    import json
    examples = _BATCH_DAX if agent == 'dax' else _BATCH_VISUAL if agent == 'visual' else {}
    found = []
    for item in batch:
        if not isinstance(item, dict):
            continue
        if agent == 'dax':
            formula = str(item.get('source_formula') or '').upper()
            detected = []
            if 'FIXED' in formula or 'INCLUDE' in formula or 'EXCLUDE' in formula: detected.append('lod')
            if 'WINDOW_' in formula or 'RUNNING_' in formula: detected.append('window')
            if 'INDEX(' in formula or 'RANK(' in formula: detected.append('rank')
            if '[PARAMETERS]' in formula or item.get('referenced_parameters'): detected.append('parameter')
            if 'COUNTD(' in formula: detected.append('distinct')
            if '/' in formula: detected.append('division')
            if 'SUM(' in formula or 'AVG(' in formula: detected.append('aggregate')
        else:
            evidence = item.get('source_visual_evidence') or {}
            source = json.dumps(evidence, ensure_ascii=False, default=str).lower()
            detected = []
            if any(k in source for k in ('window_', 'index(', 'measure names', 'dynamic dimension')): detected.append('complex')
            if 'line' in source: detected.append('line')
            if 'bar' in source: detected.append('bar')
            if any(k in source for k in ('text', 'label', 'card')): detected.append('card')
            if any(k in source for k in ('table', 'crosstab')): detected.append('table')
        for kind in detected:
            if kind in examples and kind not in found:
                found.append(kind)
    # Add advanced examples only when the source evidence requests their semantics.
    complex_examples = _COMPLEX_DAX if agent == 'dax' else _COMPLEX_VISUAL if agent == 'visual' else {}
    advanced = []
    for item in batch:
        if not isinstance(item, dict):
            continue
        if agent == 'dax':
            formula = str(item.get('source_formula') or '').upper()
            if ('{ FIXED' in formula or '{FIXED' in formula) and any(x in formula for x in ('AVG(', 'SUM(', 'COUNTD(')):
                advanced.append('fixed_filters')
            if 'FIXED' in formula and any(x in formula for x in ('AVG(', 'WINDOW_', 'RANK(')):
                advanced.append('nested_lod')
            if 'WINDOW_' in formula or 'RUNNING_' in formula:
                advanced.append('nested_window')
            if 'INDEX(' in formula or 'RANK' in formula:
                advanced.append('ranking')
            if '[PARAMETERS]' in formula and ('YEAR(' in formula or 'DATE' in formula or 'CASE' in formula or 'IF ' in formula):
                advanced.append('nested_parameter')
        else:
            evidence = item.get('source_visual_evidence') or {}
            encoded = json.dumps(evidence, ensure_ascii=False, default=str).lower()
            if 'dual' in encoded or ('line' in encoded and 'bar' in encoded): advanced.append('dual_axis')
            if 'square' in encoded or 'heatmap' in encoded: advanced.append('heatmap')
            if 'measure names' in encoded or 'measure values' in encoded: advanced.append('dynamic_measures')
            if 'running_' in encoded or 'window_' in encoded: advanced.append('table_calc_visual')
            if 'scatter' in encoded or ('circle' in encoded and 'detail' in encoded): advanced.append('scatter')
    # Prioritize semantically risky cases over ordinary types.
    order = (['lod', 'window', 'rank', 'parameter', 'distinct', 'division', 'aggregate']
             if agent == 'dax' else ['complex', 'line', 'bar', 'card', 'table'])
    try:
        budget = max(0, min(int(limit), 5))
    except (TypeError, ValueError, OverflowError):
        budget = 0
    advanced_order = (['nested_lod', 'fixed_filters', 'nested_window', 'ranking', 'nested_parameter']
                      if agent == 'dax' else ['dual_axis', 'heatmap', 'dynamic_measures', 'table_calc_visual', 'scatter'])
    chosen_advanced = [k for k in advanced_order if k in advanced][:min(2, budget)]
    chosen = [k for k in order if k in found][:budget - len(chosen_advanced)]
    if not chosen and not chosen_advanced:
        return ''
    lines = [complex_examples[k] for k in chosen_advanced] + [examples[k] for k in chosen]
    return '\nContext-matched decision examples (illustrative only; never copy field names):\n' + '\n'.join('- ' + line for line in lines) + '\n' 
