"""Conservative source-grain recovery for dimension-only Tableau text tables.

This is intentionally *not* a generic many-to-many relationship replacement:
only explicit, connected, single-key Tableau relationships are evaluated, and
no measures, action filters, calculated fields or row-grain aggregations are
allowed. The worksheet receives a dedicated, distinct categorical result table
so source model relationships remain unchanged.
"""
from __future__ import annotations

import copy
import csv
import hashlib
import itertools
from collections import defaultdict
from pathlib import Path
from typing import Any

MAX_INPUT_ROWS = 200_000
MAX_OUTPUT_ROWS = 100_000


def _flat_fields(visual: dict[str, Any]) -> list[dict[str, Any]] | None:
    if visual.get('status') != 'PLANNED' or visual.get('target_visual_type') != 'TABLE':
        return None
    ctx = visual.get('target_context') or {}
    if ctx.get('calculations') or ctx.get('unresolved_references'):
        return None
    evidence = visual.get('source_visual_evidence') or {}
    if set(map(str.lower, evidence.get('mark_classes') or [])) - {'automatic', 'text'}:
        return None
    if evidence.get('computed_sorts') or evidence.get('reference_lines'):
        return None
    fields = ctx.get('fields') or []
    if len({str(f.get('source_id')) for f in fields if isinstance(f, dict)}) != 1:
        return None
    if not fields or any(
        not isinstance(f, dict) or f.get('kind') != 'FIELD' or
        str(f.get('source_datatype') or '').lower() not in {'string', 'text'} or
        not f.get('target_table') or not f.get('target_column') or
        not f.get('source_field_id') or not f.get('source_id')
        for f in fields
    ):
        return None
    filters = evidence.get('filters') or []
    for flt in filters:
        if (not isinstance(flt, dict) or flt.get('action_filter') or
            flt.get('filter_class') != 'categorical' or
            not isinstance(flt.get('binding'), dict) or
            not flt['binding'].get('target_table') or
            not flt['binding'].get('target_column') or
            not (flt.get('members') or flt.get('included_values'))):
            return None
        if any(x.get('function') != 'member' for x in flt.get('group_filters') or []):
            return None
    return fields


def _equivalent_keys(relationships: list[dict[str, Any]], tables: set[str]) -> dict[str, str] | None:
    """Find one shared equality-key equivalence class spanning all tables."""
    groups: list[set[tuple[str, str]]] = []
    for rel in relationships:
        if (not isinstance(rel, dict) or rel.get('physical_resolution_status') != 'RESOLVED'
                or len(rel.get('column_pairs') or []) != 1):
            continue
        p = rel['column_pairs'][0]
        if p.get('operator') != '=' or p.get('resolution_status') != 'RESOLVED':
            continue
        a = (str(rel.get('target_first_table') or ''), str(p.get('first_object_column') or ''))
        b = (str(rel.get('target_second_table') or ''), str(p.get('second_object_column') or ''))
        if not a[0] or not a[1] or not b[0] or not b[1]:
            continue
        merged = {a, b}
        remaining = []
        for group in groups:
            if group & merged:
                merged |= group
            else:
                remaining.append(group)
        groups = remaining + [merged]
    candidates = []
    for group in groups:
        keymap = {t: {key for t2, key in group if t2 == t} for t in tables}
        if all(len(keys) == 1 for keys in keymap.values()):
            candidates.append({t: next(iter(keys)) for t, keys in keymap.items()})
    return candidates[0] if len(candidates) == 1 else None


def _read_rows(path: Path, columns: set[str], restrictions: dict[str, set[str]] | None = None) -> list[dict[str, str]] | None:
    with path.open(newline='', encoding='utf-8-sig') as stream:
        reader = csv.DictReader(stream)
        if not columns <= set(reader.fieldnames or []):
            return None
        rows = []
        for scanned, row in enumerate(reader):
            if scanned >= MAX_INPUT_ROWS:
                return None
            if restrictions and any(str(row.get(c) or '') not in allowed for c, allowed in restrictions.items()):
                continue
            rows.append({column: str(row.get(column) or '') for column in columns})
    return rows


def _tree_relationship_edges(relationships: list[dict[str, Any]], tables: set[str]) -> list[tuple[str, str, str, str]] | None:
    """Return a unique, connected, single-column equality tree for selected tables.

    Unlike a shared-key equivalence class, edges may use different keys on a
    bridge table (e.g. Orders.CustomerId and Orders.ProductId).  Refuse cycles,
    duplicated pairs, and relationships through tables absent from the visual.
    """
    edges = []
    for rel in relationships:
        if not isinstance(rel, dict):
            continue
        a = str(rel.get('target_first_table') or '')
        b = str(rel.get('target_second_table') or '')
        if a not in tables or b not in tables:
            continue
        if rel.get('physical_resolution_status') != 'RESOLVED' or len(rel.get('column_pairs') or []) != 1:
            return None
        pair = rel['column_pairs'][0]
        if pair.get('operator') != '=' or pair.get('resolution_status') != 'RESOLVED':
            return None
        ak = str(pair.get('first_object_column') or '')
        bk = str(pair.get('second_object_column') or '')
        if not ak or not bk or a == b:
            return None
        edges.append((a, ak, b, bk))
    if len(edges) != len(tables) - 1:
        return None
    reached = {next(iter(tables))}
    while True:
        expanded = reached | {b for a, _, b, _ in edges if a in reached} | {a for a, _, b, _ in edges if b in reached}
        if expanded == reached:
            break
        reached = expanded
    return edges if reached == tables else None


def _nonuniform_tree_rows(
    edges: list[tuple[str, str, str, str]],
    tables: set[str],
    selected: list[tuple[str, str]],
    column_map: dict[tuple[str, str], str],
    source_paths: dict[str, Path],
    restrictions: dict[str, dict[str, set[str]]],
) -> set[tuple[str, ...]] | None:
    """Join only proven tree edges; never infer global cross-filter behavior."""
    key_columns: dict[str, set[str]] = defaultdict(set)
    for a, ak, b, bk in edges:
        key_columns[a].add(column_map[(a, ak)])
        key_columns[b].add(column_map[(b, bk)])
    source_rows = {}
    for table in tables:
        cols = {column_map[(t, c)] for t, c in selected if t == table} | key_columns[table]
        read = _read_rows(Path(source_paths[table]), cols, restrictions.get(table))
        if read is None:
            return None
        # Blank keys are ambiguous in CSV materializations (empty string or
        # SQL NULL). Reject the whole recovery rather than matching NULLs.
        if any(any(not str(row[c]).strip() for c in key_columns[table]) for row in read):
            return None
        source_rows[table] = list({tuple(row[c] for c in sorted(cols)): row for row in read}.values())
    root = sorted(tables)[0]
    joined = [{root: row} for row in source_rows[root]]
    reached = {root}
    while reached != tables:
        options = []
        for a, ak, b, bk in edges:
            if (a in reached) != (b in reached):
                if a in reached:
                    options.append((a, column_map[(a, ak)], b, column_map[(b, bk)]))
                else:
                    options.append((b, column_map[(b, bk)], a, column_map[(a, ak)]))
        if not options:
            return None
        existing, existing_key, incoming, incoming_key = sorted(options)[0]
        index: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in source_rows[incoming]:
            index[row[incoming_key]].append(row)
        new_joined = []
        for group in joined:
            for other in index.get(group[existing][existing_key], []):
                new_joined.append({**group, incoming: other})
                if len(new_joined) > MAX_OUTPUT_ROWS:
                    return None
        if not new_joined:
            return None
        joined = new_joined
        reached.add(incoming)
    ordered = sorted(set(selected))
    return {tuple(group[t][column_map[(t, c)]] for t, c in ordered) for group in joined}


def recover_visual_grain(
    visual: dict[str, Any], relationships: list[dict[str, Any]],
    source_paths: dict[str, Path], planned_fields: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[list[str]]] | None:
    """Return remapped visual, materialized field descriptions, CSV data rows."""
    fields = _flat_fields(visual)
    if fields is None:
        return None
    evidence = visual['source_visual_evidence']
    filters = evidence.get('filters') or []
    selected = [(str(f['target_table']), str(f['target_column'])) for f in fields]
    selected += [(str(f['binding']['target_table']), str(f['binding']['target_column'])) for f in filters]
    tables = {t for t, _ in selected}
    if len(tables) < 2 or len(tables) > 4 or not tables <= set(source_paths):
        return None
    keymap = _equivalent_keys(relationships, tables)
    tree_edges = None if keymap else _tree_relationship_edges(relationships, tables)
    if not keymap and not tree_edges:
        return None
    physical = {}
    for f in planned_fields:
        if not isinstance(f, dict):
            continue
        key = (str(f.get('target_table')), str(f.get('target_field_name')))
        if f.get('source_physical_column'):
            physical.setdefault(key, set()).add(str(f['source_physical_column']))
    column_map = {}
    relationship_columns = (list(keymap.items()) if keymap else
                            [(a, ak) for a, ak, _, _ in tree_edges] +
                            [(b, bk) for _, _, b, bk in tree_edges])
    for table, column in selected + relationship_columns:
        source = physical.get((table, column)) or set()
        if len(source) != 1:
            return None
        column_map[(table, column)] = next(iter(source))
    restrictions: dict[str, dict[str, set[str]]] = defaultdict(dict)
    for flt in filters:
        b = flt['binding']
        table = str(b['target_table'])
        column = column_map[(table, str(b['target_column']))]
        values = flt.get('members') or flt.get('included_values') or []
        if any(not isinstance(v, (str, int, float, bool)) for v in values):
            return None
        selected_members = {str(v) for v in values}
        if not selected_members:
            return None
        old = restrictions[table].get(column)
        restrictions[table][column] = (old & selected_members if old is not None else selected_members)
    if tree_edges:
        outputs = _nonuniform_tree_rows(tree_edges, tables, selected, column_map,
                                        source_paths, restrictions)
        if not outputs:
            return None
    else:
        outputs = None
    table_data: dict[str, dict[str, list[dict[str, str]]]] = {}
    ambiguous_blanks = 0
    ordered = sorted(set(selected))
    if not tree_edges:
        for table in sorted(tables):
            cols = {column_map[(t, c)] for t, c in selected if t == table}
            key_column = column_map[(table, keymap[table])]
            read = _read_rows(Path(source_paths[table]), cols | {key_column}, restrictions.get(table))
            if read is None:
                return None
            # The output is a DISTINCT categorical table. Duplicate input rows
            # cannot change it, but multiplying them across related tables can
            # create millions of redundant join combinations. Deduplicate only
            # after applying the original Tableau filters, and only on fields
            # actually projected into the result (plus the relationship key).
            projection = sorted(cols)
            by_key_unique: dict[str, set[tuple[str, ...]]] = defaultdict(set)
            if any(not row[key_column].strip() for row in read):
                ambiguous_blanks += 1
            for row in read:
                key = row[key_column]
                # Tableau equality relationships do not equate NULL and NULL.
                if not key.strip():
                    continue
                by_key_unique[key].add(tuple(row[c] for c in projection))
            table_data[table] = {
                key: [dict(zip(projection, values)) for values in sorted(unique_rows)]
                for key, unique_rows in by_key_unique.items()
            }
        # Materialized CSVs may encode both SQL NULL and empty strings as blanks.
        # If two endpoints contain blanks we cannot prove whether equality should
        # match them, so preserve the worksheet's review gate.
        if ambiguous_blanks > 1:
            return None
        common = set.intersection(*(set(x) for x in table_data.values()))
        if not common:
            return None
        ordered = sorted(set(selected))
        labels = {(table, column): f'{table}__{column}' for table, column in ordered}
        # Distinct dimension combinations, not an arbitrarily aggregated measure.
        outputs: set[tuple[str, ...]] = set()
        source_order = sorted(tables)
        for key in sorted(common):
            combinations = [table_data[t][key] for t in source_order]
            # Every combination of distinct per-table projections at a single
            # key produces a distinct result row, since the output includes all
            # those projected fields. Reject an oversized result *before* forming
            # the Cartesian product; never enumerate unbounded joins.
            projected_rows = 1
            for rows_for_table in combinations:
                projected_rows *= len(rows_for_table)
                if projected_rows > MAX_OUTPUT_ROWS:
                    return None
            for joined in itertools.product(*combinations):
                values = {table: row for table, row in zip(source_order, joined)}
                outputs.add(tuple(values[t][column_map[(t, c)]] for t, c in ordered))
                if len(outputs) > MAX_OUTPUT_ROWS:
                    return None
        if not outputs:
            return None
    labels = {(table, column): f'{table}__{column}' for table, column in ordered}
    original_names = {(str(f['target_table']), str(f['target_column'])): str(f.get('source_field_name') or f['target_column']).strip('[]') for f in fields}
    mapped = copy.deepcopy(visual)
    table_name = 'VisualGrain_' + hashlib.sha1(
        ('\0'.join(f'{t}.{c}' for t, c in ordered) + '\0' + str(visual.get('visual_key'))).encode()
    ).hexdigest()[:12]
    def change(binding: dict[str, Any]) -> None:
        key = (str(binding.get('target_table') or ''), str(binding.get('target_column') or ''))
        if key in labels:
            binding['target_table'] = table_name
            binding['target_column'] = labels[key]
            binding['target_reference'] = f"'{table_name}'[{labels[key]}]"
    for field in mapped['target_context']['fields']:
        change(field)
    ev = mapped['source_visual_evidence']
    for name in ('row_axis', 'column_axis'):
        if isinstance(ev.get(name), dict):
            change(ev[name])
    for name in ('row_axis_components', 'column_axis_components'):
        for comp in ev.get(name) or []:
            change(comp)
    for flt in ev.get('filters') or []:
        change(flt['binding'])
    for name in ('mark_bindings',):
        for comp in ev.get(name) or []:
            if isinstance(comp, dict):
                change(comp)
    mapped['_visual_grain_table'] = table_name
    mapped['_visual_grain_labels'] = {
        labels[key]: value for key, value in original_names.items()
    }
    fields_out = [{'target_table': table_name, 'target_field_name': labels[p],
                   'source_physical_column': labels[p], 'datatype': 'string', 'status': 'PLANNED'}
                  for p in ordered]
    return mapped, fields_out, [list(row) for row in sorted(outputs)]
