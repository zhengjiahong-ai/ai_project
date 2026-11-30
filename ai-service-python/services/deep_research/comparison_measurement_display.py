"""Visible exact-cell context for newly opted-in comparison drafts.

Copies coordinates already selected by the model from the server registry. It
does not select evidence, infer units, translate metrics or approve a fact.
"""
from collections import Counter
from copy import deepcopy
import re


CONDITION = '原表测量'
ISOLATED_INPUT_BYTES = 24000
COMPACTION_GUIDANCE = ('“原表测量”由应用保留并计入字数。保留对应结果和必要的评测设置，'
                       '不要在改写的 conditions 或正文里重复原表标签。')


def enabled(record):
    return (record.get('state', {}).get('outputKind') == 'paper_comparison'
            and type(record.get('comparisonAuthoringContractVersion')) is int
            and record['comparisonAuthoringContractVersion'] in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16)
            and type(record.get('comparisonPlanningContractVersion')) is int
            and record['comparisonPlanningContractVersion'] == 6
            and type(record.get('comparisonReviewBatchContractVersion')) is int
            and record['comparisonReviewBatchContractVersion'] in (2, 3, 4))


def isolated(record):
    """New runs physically separate paper evidence from cross-paper drafting."""
    return enabled(record) and record['comparisonAuthoringContractVersion'] in (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16)


def local_contributions(record):
    """New snapshots separate global goals from per-paper assignments."""
    return enabled(record) and record['comparisonAuthoringContractVersion'] in (3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16)


def direct_scope_review(record):
    return enabled(record) and record['comparisonAuthoringContractVersion'] in (4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16)


def repair_profile(record):
    if not enabled(record):
        return False
    return {5: 2, 6: 3, 7: 3, 8: 3, 9: 3, 10: 3, 11: 4, 12: 4, 13: 4, 14: 4, 15: 4, 16: 4}.get(record['comparisonAuthoringContractVersion'], True)


def compact_stage_prompt(record):
    return enabled(record) and record['comparisonAuthoringContractVersion'] in (7, 8, 9, 10, 11, 12, 13, 14, 15, 16)


def explicit_stage_schema(record):
    return enabled(record) and record['comparisonAuthoringContractVersion'] in (8, 9, 10, 11, 12, 13, 14, 15, 16)


def compact_factual_review(record):
    return enabled(record) and record['comparisonAuthoringContractVersion'] in (9, 10, 11, 12, 13, 14, 15, 16)


def compact_coverage_checks(record):
    return enabled(record) and record['comparisonAuthoringContractVersion'] in (10, 11, 12, 13, 14, 15, 16)


def isolate_paper_assignment(record):
    return enabled(record) and record['comparisonAuthoringContractVersion'] in (11, 12, 13, 14, 15, 16)


def fit_compact_audit_budget(record):
    return enabled(record) and record['comparisonAuthoringContractVersion'] in (12, 13, 14, 15, 16)


def joint_comparison_delivery(record):
    return enabled(record) and record['comparisonAuthoringContractVersion'] in (13, 14, 15, 16)


def separate_joint_deliverables(record):
    return enabled(record) and record['comparisonAuthoringContractVersion'] in (14, 15, 16)


def paired_protocol_notes(record):
    return enabled(record) and record['comparisonAuthoringContractVersion'] in (15, 16)


def preserve_numeric_example(record):
    return enabled(record) and record['comparisonAuthoringContractVersion'] == 16


def preserve_imagenet_score_spelling(report, evidence):
    """Use the exact bound score's spelling in an unverified paper draft."""
    from services.deep_research.repair_premises import comparison_scope
    from services.deep_research.table_bindings import bound_table_context

    audit = []
    for claim in report['claims']:
        body = claim.get('body')
        if claim['kind'] != 'reported' or claim.get('scopeExpression'):
            continue
        prose = body.get('prose') if isinstance(body, dict) and set(body) == {'prose'} else claim
        if not isinstance(prose.get('text'), str):
            continue
        bindings = claim.get('tableBindings', [])
        score_cells = [b for b in bindings if b['metric'] == 'Top-1 accuracy']
        if len(score_cells) != 1 or len({(b['evidenceId'], b['rowNumber']) for b in bindings}) != 1:
            continue
        binding, = score_cells
        cited = [row for row in evidence if row['evidenceId'] in claim['evidenceRefs']]
        if any(row.get('accessLevel') != 'fulltext'
               or row.get('verification', {}).get('literal') != 'passed' for row in cited):
            continue
        try:
            scope = comparison_scope(claim, report['comparisonCells'], cited)
        except ValueError:
            continue
        cells = bound_table_context(claim, cited)
        if scope is None or len(cells) != len(bindings):
            continue
        score = binding['value']
        cell = cells[bindings.index(binding)]
        if cell['group'] != 'ImageNet-1K' or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', score):
            continue
        percent = re.escape(score) + r'\s*[%％]'
        if any(re.search(r'(?<![\d.])' + percent, row['quote']) for row in cited):
            continue
        pattern = re.compile(r'(?<![A-Za-z0-9_])(?P<literal>top-1\s*(?:accuracy|准确率)\s*'
                             r'(?:为|是|is|[:：])?\s*' + re.escape(score)
                             + r')\s*[%％](?=\s*(?:[；;。。，,）)]|$))', re.I)
        matches = list(pattern.finditer(prose['text']))
        if len(matches) != 1:
            continue
        match, = matches
        prose['text'] = prose['text'][:match.start()] + match['literal'] + prose['text'][match.end():]
        audit.append({'claimId': claim['claimId'], 'original': match[0], 'replacement': match['literal'],
                      'tableBinding': dict(binding), 'scientificApproval': False})
    return audit


def attach(point, selected):
    """Add visible conditions only to an explicit prose branch, without edits.

    Other authored branches keep their own rendering and ordinary gates. A
    reserved condition collision is rejected, never overwritten or trusted.
    Raw model responses remain unchanged in the invocation journal.
    """
    result = deepcopy(point)
    body = result.get('body')
    if not selected or not isinstance(body, dict) or set(body) != {'prose'}:
        return result
    prose = body['prose']
    if not isinstance(prose, dict) or not isinstance(prose.get('conditions'), dict):
        return result  # Ordinary authored-body validation rejects malformed data.
    conditions = prose['conditions']
    if CONDITION in conditions:
        raise ValueError('reserved_measurement_condition')
    groups = {}
    for cell in selected:
        identity = (cell['source'], cell['group'], cell['method'])
        groups.setdefault(identity, []).append(f"{cell['binding']['metric']} {cell['binding']['value']}")
    # Do not add source titles (which may contain unrelated quantities), private
    # aliases, conversions or assumed disk/GPU-memory labels to public prose.
    conditions[CONDITION] = '；'.join(
        f"{group} / {method}：" + '，'.join(values)
        for (_, group, method), values in groups.items())
    return result


def refresh(claim, evidence):
    """Rebuild a repaired prose condition from its own exact retained bindings.

    This verifies display identity only. Invalid bindings remain for ordinary
    rejection; they never acquire generated conditions. A forged display field
    is not overwritten into apparently valid output.
    """
    from services.deep_research.table_bindings import bound_table_context
    if isinstance(claim.get('scopeExpression'), dict):
        return deepcopy(claim)
    bindings = claim.get('tableBindings') or []
    cells = bound_table_context(claim, evidence)
    if len(cells) != len(bindings):
        return deepcopy(claim)
    by_id = {e['evidenceId']: e for e in evidence if e['evidenceId'] in claim.get('evidenceRefs', [])}
    selected = [{**cell, 'binding': binding,
                 'source': (by_id[binding['evidenceId']].get('sourceWorkId'),
                            by_id[binding['evidenceId']].get('sourceVersionId'))}
                for cell, binding in zip(cells, bindings)]
    conditions = deepcopy(claim.get('conditions') or {})
    declared = conditions.pop(CONDITION, None)
    point = attach({'body': {'prose': {'text': claim['text'], 'conditions': conditions}}}, selected)
    new = point['body']['prose']['conditions']
    if declared is not None and declared != new.get(CONDITION):
        raise ValueError('Conflicting repaired measurement display')
    return {**deepcopy(claim), 'conditions': new}


def fixed_conditions(claims, evidence):
    """Keep only fields the application can reproduce from the original cells."""
    result = {}
    for claim in claims:
        declared = claim.get('conditions', {}).get(CONDITION)
        if not declared or not claim.get('tableBindings') or claim.get('scopeExpression'):
            continue
        try:
            rebuilt = refresh(claim, evidence)['conditions'].get(CONDITION)
        except ValueError:
            continue
        if declared == rebuilt:
            result[claim['claimId']] = {CONDITION: declared}
    return result


def shorten_repeated_measurements(claim, evidence, *, omit_repeated_coordinates=False, shared_units=False):
    """Keep table coordinates in the answer when its measurements are already visible."""
    from services.deep_research.table_bindings import bound_table_context, dataset_label

    conditions = claim.get('conditions', {})
    original = conditions.get(CONDITION) if isinstance(conditions, dict) else None
    bindings = claim.get('tableBindings')
    if (claim.get('kind') != 'reported' or not isinstance(original, str) or not original
            or not isinstance(bindings, list) or not bindings
            or any(not isinstance(b, dict) or not isinstance(b.get('evidenceId'), str) for b in bindings)
            or claim.get('scopeExpression')):
        return None
    # Different citations can carry different benchmark settings, even when the
    # printed dataset label is identical. Leave these comparisons fully explicit.
    if len({b.get('evidenceId') for b in bindings}) != 1:
        return None
    try:
        rebuilt = refresh(claim, evidence)['conditions'].get(CONDITION)
    except ValueError:
        return None
    if rebuilt != original:
        return None
    cells = bound_table_context(claim, evidence)
    if len(cells) != len(bindings) or len({c['group'] for c in cells}) != 1:
        return None
    text = claim['text']
    def named(value, *, exclude_markers=False):
        suffix = r'(?![A-Za-z0-9_-]|\s*[*∗†‡])' if exclude_markers else r'(?![A-Za-z0-9_-])'
        return re.search(r'(?<![A-Za-z0-9_-])' + re.escape(value) + suffix, text, re.I)

    by_method = {}
    values = Counter()
    measured = {}
    for cell in cells:
        by_method.setdefault(cell['method'], []).append(cell['metric'])
        match = re.fullmatch(r'(\d+(?:\.\d+)?)\s*([A-Za-z]*)', cell['value'])
        if not match:
            return None
        metric = cell['metric'].rstrip('↑↓').strip()
        if (not match[2] and metric.casefold() not in text.casefold()
                and not (metric.upper() == 'FPS' and re.search(r'帧\s*/\s*秒|帧每秒', text))):
            return None
        values[match.groups()] += 1
        measured.setdefault(cell['metric'], []).append(match.groups())
    metric_orders = {tuple(order) for order in by_method.values()}
    if len(metric_orders) != 1:
        return None
    printed_methods = list(by_method)
    method_labels = [re.sub(r'\s*\[\d+\]$', '', method) for method in printed_methods]
    repeated_shared = set()
    measured_in_prose = set()
    if (shared_units and len(method_labels) == 2 and len(set(method_labels)) == 2
            and all(named(label, exclude_markers=True) for label in method_labels)):
        for metric, pair in measured.items():
            if len(pair) != 2:
                continue
            (before, unit), (after, second_unit) = pair
            if not unit or unit.casefold() != second_unit.casefold() or before == after:
                continue
            first, second = map(re.escape, (before, after))
            suffix = re.escape(unit)
            explicit = (r'(?:从|由)\s*' + first
                        + r'\s*(?:降至|降低至|升至|提升至|增至|减至|提高到|降到|升到|到|至)\s*'
                        + second + r'\s*' + suffix + r'(?![A-Za-z0-9%％])')
            match = re.search(explicit, text, re.I)
            if not match:
                continue
            repeated_shared.add((before, unit))
            if (metric.rstrip('↑↓').strip().casefold() == 'size'
                    and unit.casefold() in {'kb', 'mb', 'gb', 'tb'}
                    and re.search(r'(?:存储|模型大小|文件大小)\s*$', text[max(0, match.start() - 12):match.start()])):
                measured_in_prose.add(metric)
    # Match each full value, including its printed unit. A value embedded in
    # a longer number, range or method name does not count as a repeated result.
    for (number, unit), needed in values.items():
        token = re.escape(number) + (r'\s*' + re.escape(unit) if unit else '')
        pattern = r'(?<![A-Za-z0-9.+\-/−–×])' + token + r'(?![A-Za-z0-9/–×-]|\.\d|%|％)'
        if len(re.findall(pattern, text)) < needed and not (needed == 1 and (number, unit) in repeated_shared):
            return None
    label = dataset_label(cells[0]['group'])
    bare_label = r'\s*'.join(re.escape(char) for char in label if not char.isspace())
    visible_dataset = re.search(r'(?<![a-z0-9])' + bare_label + r'(?![a-z0-9_+\-])', text, re.I)
    metrics, = metric_orders
    methods = list(by_method)
    if omit_repeated_coordinates:
        metrics = [metric for metric in metrics if metric not in measured_in_prose
                   and not named(metric.rstrip('↑↓').strip())]
        methods = [method for method, label in zip(methods, method_labels, strict=True)
                   if not named(label if repeated_shared else method)]
    context = ' · '.join(filter(None, [*([label] if not visible_dataset else []),
                                       ' / '.join(metrics), '、'.join(methods)]))
    if len(context) >= len(original):
        return None
    return context


def restore_conditions(conditions, fixed):
    if any(key in conditions and conditions[key] != value for key, value in fixed.items()):
        raise ValueError('Editor changed the original measurement display')
    return {**conditions, **fixed}
