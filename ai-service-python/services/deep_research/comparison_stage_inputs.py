"""Build complete source-local comparison inputs before any model dispatch.

New comparison planning version6 selects this module. Preparation grants no coverage,
scientific approval, provider token estimate or end-to-end latency guarantee.
"""
from copy import deepcopy
from math import ceil
import re

from services.deep_research.contracts import BudgetExhaustedError, DeepResearchError, digest
from services.deep_research.comparison_cells import plan_cells
from services.deep_research.comparison_cross_paper_boundary import scopes as paper_scopes
from services.deep_research.comparison_joint_reports import TRADEOFF_REQUEST, asks_comparability
from services.deep_research.comparison_layout import requires_speed_explanation_prose, short_prose_enabled
from services.deep_research.comparison_wire import (
    beginner_mechanism_targets, example_pairs, render, targets, table_catalog, stage_table_catalog,
)
from services.deep_research.request_context import effective_question
from services.deep_research.synthesis_evidence import fit_premises


JOINT_DRAFT_CONTEXT_BYTES = 1450
_PRINTED_TABLE_LABEL = re.compile(
    r'^\s*(?:Table caption:\s*)?(?:T\s*able\s+|表\s*)(\d{1,3}[a-z]?)[ \t]*[.:：]', re.I | re.M)


def _requested_table_passages(rows, targets, requirements, original_evidence):
    """Prefer a requested caption and its contiguous, cited page passages."""
    from services.deep_research.named_table_scope import requested_number

    requested = {requirement['obligationId']: requested_number(
                     requirement.get('requestExcerpt') or requirement['question'])
                 for requirement in requirements}
    bundles = []
    for target in targets:
        if target['role'] != 'paper_cell':
            continue
        for obligation in target['allowedObligationIds']:
            number = requested.get(obligation)
            if not number:
                continue
            fragments = {}
            for row in rows:
                eid = row['evidenceId']
                original = original_evidence.get(eid, {})
                location = original.get('location', {})
                span = location.get('sourcePassageStart'), location.get('sourcePassageEnd')
                if (row['source'] != target['source'] or eid not in target['evidenceIds']
                        or obligation not in original.get('obligationIds', ())
                        or not original.get('sourceId') or not original.get('sourceVersionId')
                        or not original.get('sourceWorkId')
                        or original.get('ownerMaterialId') != original['sourceWorkId']
                        or original.get('accessLevel') != 'fulltext'
                        or original.get('verification', {}).get('literal') != 'passed'
                        or location.get('pageResolution') != 'exact' or type(location.get('page')) is not int
                        or any(type(offset) is not int for offset in span) or not 0 <= span[0] < span[1]):
                    continue
                identity = (original['sourceWorkId'], original['sourceVersionId'], original['sourceId'],
                            location['page'])
                labels = {match.casefold() for match in _PRINTED_TABLE_LABEL.findall(row['quote'])}
                fragments.setdefault(identity, {})[span[0]] = (eid, span[1], labels)
            for page in fragments.values():
                for eid, end, labels in page.values():
                    if labels != {number}:
                        continue
                    group = [eid]
                    # Split captions can precede a protocol note and the rows.
                    for _ in range(2):
                        following = page.get(end)
                        if not following or following[2]:
                            break
                        next_eid, end, _ = following
                        group.append(next_eid)
                    bundle = tuple(group)
                    if bundle not in bundles:
                        bundles.append(bundle)
    return bundles


def _paper_result_table(rows, targets, plan_queries, question):
    from services.deep_research.local_sources import _requested_metrics
    from services.deep_research.measurement_table_navigation import requested_threshold_benchmarks, row_priority, score

    ranked = []
    for target in targets:
        for obligation in target['allowedObligationIds']:
            query = plan_queries.get(obligation) or target['question']
            if 'FPS' not in _requested_metrics(query):
                continue
            request = {'role': 'result', 'query': query}
            benchmarks = requested_threshold_benchmarks(question, query)
            for row in rows:
                if row['evidenceId'] not in target['evidenceIds']:
                    continue
                source = {**row, 'text': row['quote']}
                matched = score(source, request)
                if matched:
                    caption = row['quote'].split('\n', 1)[0] if row['quote'].startswith('Table caption:') else ''
                    names = {name.casefold() for name in re.findall(r'[A-Za-z][A-Za-z0-9-]+', caption)}
                    ranked.append((len(names & benchmarks), matched, row_priority(source, request), row['evidenceId']))
    return max(ranked, key=lambda item: item[:3])[3] if ranked else None


def enabled(record):
    from services.deep_research.comparison_generation import enabled as comparison_enabled
    return (type(record.get('comparisonPlanningContractVersion')) is int
            and record['comparisonPlanningContractVersion'] == 6
            and type(record.get('comparisonReviewBatchContractVersion')) is int
            and record['comparisonReviewBatchContractVersion'] in (2, 3, 4)
            and comparison_enabled(record))


def minimum_completion_calls(stage_count, target_count):
    # Generation, factual-review batches, a whole-answer audit, and one
    # edit/recheck/re-audit cycle. Additional advice or review may need more.
    return stage_count + ceil(target_count / 3) + 1 + 3


def exploration_completion_calls(record):
    """Estimate the stage admission floor from the full plan, before acquiring more evidence."""
    from services.deep_research.comparison_generation import planning_options
    from services.deep_research.comparison_measurement_display import isolated
    from services.deep_research.design_drafting import synthesis_obligations

    version = record.get('comparisonExplorationContractVersion')
    if type(version) is not int or version != 1:
        return 0
    if not enabled(record) or not isolated(record):
        return 0
    state = record.get('state', {})
    requirements = synthesis_obligations(state.get('plan', []))
    if not requirements:
        return 0
    identities = {}
    for material in record.get('materials', []):
        work = material.get('workId') or material.get('materialId')
        if work:
            identities[(work, material.get('versionId', ''))] = material.get('title', '')
    if record.get('sourcePolicy', {}).get('mode') in ('academic_external', 'external_only'):
        for source in state.get('evidence', []):
            work = source.get('sourceWorkId')
            if work:
                identities.setdefault((work, source.get('sourceVersionId', '')), source.get('sourceTitle', ''))
    if not identities:
        return 0
    sources = {f'P{i}': {'workId': work, 'versionId': version, 'title': title}
               for i, ((work, version), title) in enumerate(identities.items(), start=1)}
    question = effective_question(record)
    planned = targets(plan_cells(requirements, sources, [], **planning_options(record, question)))
    paper_stages = {target['source'] for target in planned if target['role'] == 'paper_cell'}
    joint_stage = any(target['role'] == 'joint' for target in planned)
    return minimum_completion_calls(len(paper_stages) + joint_stage, len(planned)) if planned else 0


def representation_definition(rows, targets, literal_evidence):
    """Prefer an exact source passage that says what a parameter represents."""
    from services.deep_research.mechanism_sources import representation_requested, representation_sentences

    goals = {goal for target in targets
             if representation_requested(target['question'])
             for goal in target['allowedObligationIds']}
    if not goals:
        return None
    best = None
    for row in rows:
        original = literal_evidence.get(row['evidenceId'], {})
        if (original.get('accessLevel') != 'fulltext' or original.get('verification', {}).get('literal') != 'passed'
                or not goals.intersection(original.get('obligationIds', ()))
                or original.get('quote') != row.get('quote') or original.get('tableData')):
            continue
        for score, start, end in representation_sentences(row['quote']):
            priority = (score, -(end - start))
            if best is None or priority > best[0]:
                best = (priority, row['evidenceId'])
    return best[1] if best is not None else None


def prepare(record, requirements, sources, rows, tables, bundles, aliases, *,
            max_input_bytes=32000, character_limit=None, merge_joint=True):
    """Retain all candidates until separate <=20-row stage allocations finish.

    Every frozen premise bundle belongs to exactly one stage. A missing bundle
    refuses preparation rather than dispatching a knowingly incomplete input.
    """
    if type(max_input_bytes) is not int or not 1 <= max_input_bytes <= 32000:
        raise ValueError('Invalid comparison stage input window')
    if type(merge_joint) is not bool:
        raise ValueError('Invalid comparison stage merge policy')
    from services.deep_research.comparison_measurement_display import (
        isolated, ISOLATED_INPUT_BYTES, joint_comparison_delivery, paired_protocol_notes,
        preserve_numeric_example, separate_joint_deliverables)
    if isolated(record):
        # Fixed at creation by the frozen authoring profile, never shrunk with
        # current usage. Mandatory bundles/context must still fit in full.
        merge_joint = False
        max_input_bytes = min(max_input_bytes, ISOLATED_INPUT_BYTES)
    question = effective_question(record)
    reverse = {value: key for key, value in aliases.items()}
    if (len(reverse) != len(aliases) or len({r['evidenceId'] for r in rows}) != len(rows)
            or any(r['evidenceId'] not in aliases for r in rows)):
        raise ValueError('Invalid comparison stage evidence aliases')
    plan_options = dict(shared_axes=True, typed_roles=True, joint_reports=True,
                        question=question, literal_axes=True, fixed_slots=True,
                        unified_answers=True, local_goal_refs=True,
                        literal_goal_bindings=record.get('comparisonLiteralAxisGoalVersion') == 1)
    from services.deep_research.comparison_measurement_display import enabled as measurement_display
    from services.deep_research.comparison_joint_reports import benchmark_example_owner, scoped_example_presentation
    from services.deep_research.measurement_table_navigation import benchmark_metric
    if measurement_display(record):
        plan_options['measurement_display'] = True
    if separate_joint_deliverables(record):
        plan_options['separate_joint_deliverables'] = True
    if paired_protocol_notes(record):
        plan_options['paired_protocol_notes'] = True
    if record.get('comparisonJointReportsContractVersion') in (11, 12, 13, 14, 15, 16):
        plan_options['structured_test_first'] = True
    if record.get('recommendationReviewContractVersion') == 5:
        plan_options['direct_device_memory'] = True
    if record.get('comparisonJointReportsContractVersion') in (12, 13, 14, 15, 16):
        plan_options['structured_table_example'] = True
    if record.get('comparisonJointReportsContractVersion') in (13, 14, 15, 16):
        plan_options['separate_example_boundary'] = True
    if record.get('comparisonJointReportsContractVersion') in (14, 15, 16):
        plan_options['group_example_criteria'] = True
    if record.get('comparisonJointReportsContractVersion') == 16:
        plan_options['scoped_example_text'] = scoped_example_presentation(record)
    if record.get('comparisonCrossPaperBoundaryContractVersion') in (2, 3, 4, 5, 6, 7, 8, 9, 10, 11):
        plan_options['split_speed_and_advice'] = True
    if record.get('comparisonCrossPaperBoundaryContractVersion') in (6, 7, 8, 9, 10, 11):
        plan_options['preserve_mixed_speed_criteria'] = True
    if preserve_numeric_example(record):
        plan_options['classify_standalone_joint'] = True
    if record.get('comparisonEvaluationProtocolVersion') in (8, 9, 10, 11):
        plan_options['literal_memory_advice_scope'] = True
    if record.get('comparisonEvaluationProtocolVersion') in (7, 8, 9, 10, 11):
        plan_options['standalone_memory_scope'] = True
    full_plan = plan_cells(requirements, sources, rows, **plan_options)
    all_targets = targets(full_plan)
    timing_ids = {}
    if record.get('comparisonIterationTimingContractVersion') in (1, 2):
        from services.deep_research.processing_cost_sources import iteration_timing_assignments
        timing_ids = iteration_timing_assignments(full_plan)
    paper_subjects = paper_scopes(record, full_plan, all_targets, question=question)
    example_owner = benchmark_example_owner(record, full_plan)
    by_id = {r['evidenceId']: r for r in rows}
    wire_bundles = []
    for original in bundles:
        bundle = deepcopy(original)
        bundle['evidenceIds'] = [reverse.get(eid, eid) for eid in bundle['evidenceIds']]
        if not bundle['evidenceIds'] or any(eid not in by_id for eid in bundle['evidenceIds']):
            raise DeepResearchError('comparison_stage_evidence_missing', '必要比较证据不完整，尚未发送。')
        if bundle['obligationId'] not in full_plan['roles']:
            raise ValueError('Unknown comparison stage obligation')
        if 'requiredContextByEvidenceId' in bundle:
            bundle['requiredContextByEvidenceId'] = {
                reverse.get(eid, eid): context for eid, context in bundle['requiredContextByEvidenceId'].items()}
        wire_bundles.append(bundle)
    paper_targets = {alias: [t['targetId'] for t in all_targets
                            if t['role'] == 'paper_cell' and t['source'] == alias]
                     for alias in sources}
    stage_ids = [alias for alias in sources if paper_targets[alias]]
    joint_targets = [t['targetId'] for t in all_targets if t['role'] == 'joint']
    if joint_targets:
        stage_ids.append('joint')
    assigned = {key: [] for key in stage_ids}
    version = record.get('comparisonJointReportsContractVersion')
    known_protocols = None
    if version in (10, 11, 12, 13, 14, 15, 16) and joint_targets and paired_protocol_notes(record):
        _, catalog = table_catalog(full_plan, tables)
        known_protocols = {table['evidenceId']: table['matchedProtocol'] for table in catalog
                           if 'matchedProtocol' in table}
    for bundle in wire_bundles:
        role = full_plan['roles'][bundle['obligationId']]['kind']
        owners = {by_id[eid]['source'] for eid in bundle['evidenceIds']}
        if role == 'joint':
            scope = 'joint'
        elif len(owners) != 1:
            raise DeepResearchError('comparison_stage_bundle_ownership', '单论文必要证据混合来源，尚未发送。')
        else:
            scope = next(iter(owners))
            if scope not in assigned and role == 'supporting':
                scope = 'joint'
        if scope not in assigned:
            raise DeepResearchError('comparison_stage_target_missing', '必要比较目标未能分配，尚未发送。')
        assigned[scope].append(bundle)
    contexts = {eid: context for b in wire_bundles
                for eid, context in b.get('requiredContextByEvidenceId', {}).items()}
    wording_version = record.get('comparisonPaperWordingContractVersion')
    requested_table_anchor = type(record.get('comparisonRequestedTableAnchorVersion')) is int and (
        record['comparisonRequestedTableAnchorVersion'] == 1)
    original_evidence = ({reverse[row['evidenceId']]: row for row in record.get('state', {}).get('evidence', [])
                          if row['evidenceId'] in reverse}
                         if requested_table_anchor or (type(wording_version) is int
                             and wording_version in (2, 3, 4, 5, 6)) else {})
    def build_stage(scope, members):
        include_joint = 'joint' in members
        context_sources = []
        if scope == 'joint' and record.get('comparisonJointDraftContextVersion') == 1:
            joint = [target for target in all_targets if target['targetId'] in joint_targets]
            if len(joint) == 1 or record.get('comparisonDirectJudgmentPlanningVersion') in (4, 5):
                comparability = [target for target in joint if target.get('deliverable') == 'comparability'
                                 or not target.get('deliverable') and asks_comparability(target['question'])]
                if len(comparability) == 1:
                    selected = comparability[0]['sources']
                    if len(selected) == 2 and all(set(target['sources']) == set(selected) for target in joint):
                        context_sources = selected
        own = rows if include_joint else [r for r in rows if r['source'] in members]
        context_protocols = ()
        if include_joint and joint_comparison_delivery(record):
            from services.deep_research.comparison_joint_reports import (
                comparison_protocol_priority, evaluation_protocols_enabled, joint_numeric_example,
                deployment_memory_context_enabled, deployment_memory_priority,
            )
            examples = joint_numeric_example(full_plan['roles'], question)
            protocols = (comparison_protocol_priority(own, all_targets, reported_platform=evaluation_protocols_enabled(record),
                         explicit_targets=record.get('comparisonEvaluationProtocolVersion') in (3, 4, 5, 6, 7, 8, 9, 10, 11),
                         local_comparability_sources=context_sources)
                         if version in (4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16) else set())
            if context_sources:
                context_protocols = tuple(row['evidenceId'] for row in own if row['evidenceId'] in protocols)
            if deployment_memory_context_enabled(record):
                protocols.update(deployment_memory_priority(own, all_targets))
            if examples or protocols:
                # Mandatory premises are fitted first. Offer the narrow
                # protocol passages before optional table inventories.
                own = sorted(own, key=lambda row: (
                    row['evidenceId'] not in protocols,
                    examples and not (row.get('tableData') or row.get('tableDataRef')),
                ))
        target_ids = [key for member in members
                      for key in (joint_targets if member == 'joint' else paper_targets[member])]
        required = [bundle for member in members for bundle in assigned[member]]
        visible_protocols = known_protocols if include_joint else None
        optional_pairs = [(protocol['noteEvidenceId'], table_id)
                          for table_id, protocol in (visible_protocols or {}).items()]
        if not include_joint:
            optional_pairs.extend((timing_ids[target_id],) for target_id in target_ids if target_id in timing_ids)
        if not include_joint and wording_version in (5, 6) and example_owner:
            own_ids = {row['evidenceId'] for row in own}
            optional_pairs.extend((protocol['noteEvidenceId'], table_id)
                                  for table_id, protocol in (known_protocols or {}).items()
                                  if {table_id, protocol['noteEvidenceId']} <= own_ids)
        if record.get('comparisonNamedBenchmarkProtocolVersion') == 2:
            from services.deep_research.pdf_benchmark_protocol import synthesis_metric_bundles
            optional_pairs = [*synthesis_metric_bundles(record.get('state', {}).get('evidence', []), own, aliases),
                              *optional_pairs]
        if not include_joint and record.get('comparisonPdfTableFallbackVersion') in (4, 5, 6):
            from services.deep_research.comparison_joint_reports import comparison_protocol_priority
            settings = comparison_protocol_priority(own, all_targets, reported_platform=True,
                                                     local_comparability_sources=members)
            setting_ids = tuple(row['evidenceId'] for row in own if row['evidenceId'] in settings)
            local_targets = [target for target in all_targets if target['targetId'] in target_ids]
            table_rows = [{**row, 'tableData': tables[row['tableDataRef']]['tableData']}
                          if row.get('tableDataRef') in tables and not row.get('tableDataOmitted') else row
                          for row in own]
            queries = {goal['obligationId']: goal.get('searchQuery') for step in record.get('state', {}).get('plan', [])
                       for goal in step['obligations']}
            table_id = _paper_result_table(table_rows, local_targets, queries, question)
            if table_id:
                optional_pairs = [tuple(dict.fromkeys((table_id, *setting_ids))), (table_id,), *optional_pairs]
            optional_pairs = [(eid,) for eid in setting_ids] + optional_pairs
        if record.get('comparisonPdfTableFallbackVersion') in (5, 6):
            from services.deep_research.comparison_joint_reports import detection_latency_protocol

            detection_sources = {row['evidenceId']: row for row in record.get('state', {}).get('evidence', [])
                                 if row.get('location', {}).get('detectionResultRows')}
            packets = []
            for row in own:
                original = detection_sources.get(aliases[row['evidenceId']])
                if not original or not (row.get('tableData') or row.get('tableDataRef')):
                    continue
                page = original['location']['page']
                setting = next((candidate['evidenceId'] for candidate in own
                                if candidate['source'] == row['source']
                                and (evidence := original_evidence.get(candidate['evidenceId'], {}))
                                .get('location', {}).get('page') in (page - 1, page)
                                and detection_latency_protocol(evidence.get('quote', ''))), None)
                packets.append((row['evidenceId'], setting) if setting else (row['evidenceId'],))
            if packets:
                combined = tuple(dict.fromkeys(eid for packet in packets for eid in packet))
                optional_pairs = [combined, *packets, *optional_pairs]
        if record.get('comparisonPdfTableFallbackVersion') == 6:
            classification_tables = tuple(row['evidenceId'] for row in own
                                          if (row.get('tableData') or row.get('tableDataRef'))
                                          and original_evidence.get(row['evidenceId'], {}).get('location', {})
                                          .get('classificationResultRows'))
            if classification_tables:
                optional_pairs = [(eid,) for eid in classification_tables] + optional_pairs
        if not include_joint and record.get('comparisonPdfPassageBoundaryVersion') == 2:
            from services.deep_research.comparison_joint_reports import preferred_speed_result
            needs_timing = (record.get('comparisonIterationTimingContractVersion') == 2
                            and any(target_id in timing_ids for target_id in target_ids))
            speed_result = preferred_speed_result(own, all_targets, scope,
                direct_results=record.get('comparisonEvaluationProtocolVersion') in (10, 11),
                keep_reported_protocol=needs_timing)
            if speed_result:
                optional_pairs.append(speed_result)
                if len(speed_result) > 1:
                    optional_pairs.append(speed_result[:1])
        if not include_joint and original_evidence:
            local_targets = [target for target in all_targets if target['targetId'] in target_ids]
            definition = representation_definition(own, local_targets, original_evidence)
            if definition:
                optional_pairs.append((definition,))
            if record.get('comparisonBeginnerMechanismGuidanceVersion') == 5:
                from services.deep_research.mechanism_sources import compression_mapping_requested, pruning_recovery_score
                goals = {goal for t in local_targets if compression_mapping_requested(t['question'], include_operations=True)
                         for goal in t['allowedObligationIds']}
                recovery = next((row['evidenceId'] for row in own
                                 if (original := original_evidence.get(row['evidenceId'], {}))
                                 and original.get('accessLevel') == 'fulltext'
                                 and original.get('verification', {}).get('literal') == 'passed'
                                 and not original.get('tableData')
                                 and original.get('quote') == row.get('quote')
                                 and goals.intersection(original.get('obligationIds', ()))
                                 and pruning_recovery_score(row['quote'], row.get('section', ''))), None)
                if recovery:
                    optional_pairs.append((recovery,))
        if not include_joint and record.get('comparisonFigureCountSynthesisVersion') in (1, 2):
            from services.deep_research.comparison_joint_reports import paper_figure_count_evidence
            counts = paper_figure_count_evidence(record, question, all_targets, requirements, own)
            optional_pairs.extend((eid,) for eid in dict.fromkeys(counts.values()))
        from services.deep_research import comparison_context_passages as comparison_context
        if comparison_context.enabled(record):
            context_by_source = {}
            table_ids = []
            for row in own:
                eid = row['evidenceId']
                original = original_evidence.get(eid, {})
                location = original.get('location', {})
                role = location.get(comparison_context.LOCATION)
                if (role and original.get('verification', {}).get('literal') == 'passed'
                        and original.get('accessLevel') == 'fulltext'):
                    context_by_source.setdefault((row['source'], role), eid)
                glue_context = (include_joint and record.get(comparison_context.MARKER) == 3
                                and 'GLUE' in location.get('requestedBenchmarkGroups', ()))
                if (location.get('detectionResultRows') or glue_context) and (row.get('tableData') or row.get('tableDataRef')):
                    table_ids.append(eid)
            if context_by_source or table_ids and record.get('comparisonProtocolColumnsVersion') == 2:
                context_ids = tuple(context_by_source.values())
                optional_pairs[:0] = [(*table_ids, *context_ids), *((eid,) for eid in context_ids)]
                if table_ids and record.get('comparisonProtocolColumnsVersion') == 2:
                    optional_pairs.insert(1, tuple(table_ids))
        def render_stage(selected):
            plan = plan_cells(requirements, sources, selected, **plan_options)
            return render(record, question, plan, tables, character_limit, len(target_ids),
                          source_scope=tuple(members), known_protocols=visible_protocols)
        if context_protocols:
            optional_pairs.insert(0, context_protocols)
        if scope == 'joint' and record.get('comparisonDirectJudgmentPlanningVersion') in (4, 5):
            from services.deep_research.measurement_table_navigation import tradeoff_table_score
            tradeoffs = [target for target in all_targets
                         if target['targetId'] in joint_targets and TRADEOFF_REQUEST.search(target['question'])]
            if tradeoffs:
                _, tradeoff_catalog = table_catalog(full_plan, tables)
                preferred = {}
                for target in tradeoffs:
                    for source in target['sources']:
                        options = [(tradeoff_table_score(table, target['question']), len(table['rows']), table['evidenceId'])
                                   for table in tradeoff_catalog if table['source'] == source
                                   and table['evidenceId'] in target['evidenceIds']]
                        score, rows_count, eid = max(options, key=lambda item: item[:2], default=(0, 0, None))
                        if score >= 2:
                            preferred[eid] = max(preferred.get(eid, (0, 0)), (score, rows_count))
                if preferred:
                    ranked = [(eid,) for eid in sorted(preferred, key=preferred.get, reverse=True)]
                    optional_pairs = ranked[:1] + optional_pairs + ranked[1:]
        if requested_table_anchor:
            named_passages = _requested_table_passages(own, all_targets, requirements, original_evidence)
            optional_pairs = [*named_passages, *optional_pairs]
        def fit(max_bytes):
            return fit_premises(own, render_stage, required, max_bytes=max_bytes,
                                omit_optional_table_data=False, required_contexts=contexts,
                                optional_bundles=optional_pairs)
        if context_sources and max_input_bytes > JOINT_DRAFT_CONTEXT_BYTES:
            try:
                prompt, selected, missing = fit(max_input_bytes - JOINT_DRAFT_CONTEXT_BYTES)
            except ValueError as exc:
                if str(exc) != 'prompt_fixed_content_too_large':
                    raise
                context_sources = []
            else:
                if missing or not selected:
                    context_sources = []
        else:
            context_sources = []
        if not context_sources:
            prompt, selected, missing = fit(max_input_bytes)
        if missing or not selected:
            raise DeepResearchError('comparison_stage_evidence_capacity',
                                    '完整比较阶段证据超出输入窗口，尚未发送。')
        supplied = [r['evidenceId'] for r in selected]
        selected_plan = plan_cells(requirements, sources, selected, **plan_options)
        visible_cells, catalog = table_catalog(selected_plan, tables)
        qualitative = {}
        if (record.get('comparisonQualitativeTableFallbackContractVersion') == 1
                and example_owner and not include_joint):
            from services.deep_research.comparison_qualitative_table import candidates
            qualitative = candidates(selected_plan, catalog, members)
        if version in (9, 10, 11, 12, 13, 14, 15, 16):
            projected = stage_table_catalog(catalog, joint=include_joint,
                reserved_benchmark=example_owner is not None, known_protocols=visible_protocols)
            visible_refs = {ref for table in projected for row in table['rows'] for ref, _ in row[2]}
            visible_cells = {ref: value for ref, value in visible_cells.items() if ref in visible_refs}
        permissions = {t['targetId']: t['evidenceIds'] for t in targets(selected_plan)
                       if t['targetId'] in target_ids}
        pairs = (example_pairs(projected, permissions[example_owner])
                 if version in (15, 16) and scope == 'joint' and example_owner in permissions else {})
        stage_papers = {key: paper_subjects[key] for key in target_ids if key in paper_subjects}
        prose_explanation = requires_speed_explanation_prose(record, question, character_limit,
            [target for target in all_targets if target['targetId'] in target_ids], stage_papers)
        setting_statements = (stage_papers and not pairs and not prose_explanation
                              and record.get('shortComparisonLayoutContractVersion') in (2, 3, 4, 5)
                              and short_prose_enabled(record, question, character_limit))
        glossary_targets = (beginner_mechanism_targets(record, [
            target for target in all_targets
            if target['role'] == 'paper_cell' and target['targetId'] in target_ids])
            if record.get('comparisonBeginnerMechanismGuidanceVersion') in (3, 4, 5) else [])
        memory_choices = {t['targetId']: t['sources'] for t in all_targets
                          if t['targetId'] in target_ids and len(t.get('sources', [])) == 2
                          and t.get('decisionMode') == 'measure_both_before_recommending_either'
                          and scope == 'joint' and record.get('comparisonBeginnerDeploymentGuidanceVersion') in (3, 4, 5)}
        stage = {'stageId': scope, 'targetIds': target_ids, 'maxPoints': len(target_ids),
                 'prompt': prompt, 'inputBytes': len(prompt.encode('utf-8')),
                 'requiredBundleCount': len(required), 'suppliedEvidenceIds': supplied,
                 'requiredEvidenceIds': sorted({eid for b in required for eid in b['evidenceIds']}),
                 'allowedEvidenceByTarget': permissions,
                 'allowedCellsByTarget': {key: [ref for ref, value in visible_cells.items()
                                               if value['binding']['evidenceId'] in allowed
                                               and (example_owner is None or key == example_owner
                                                    or not benchmark_metric(value['binding']['metric']))]
                                          for key, allowed in permissions.items()},
                 **({'examplePairsByTarget': {example_owner: pairs}} if pairs else {}),
                 **({'qualitativeFallbacks': qualitative} if qualitative else {}),
                 **({'paperSubjectsByTarget': stage_papers} if stage_papers else {}),
                 **({'paperSettingStatements': True} if setting_statements else {}),
                 **({'draftContextSources': context_sources} if context_sources else {}),
                 **({'speedExplanationProse': True} if prose_explanation else {}),
                 **({'beginnerGlossTargets': glossary_targets} if glossary_targets else {}),
                 **({'memoryChoiceTargets': memory_choices} if memory_choices else {}),
                 **({'partialBeginnerGlosses': True}
                    if glossary_targets and record.get('comparisonBeginnerMechanismGuidanceVersion') in (4, 5) else {}),
                 'scientificApproval': False}
        stage['inputDigest'] = digest(stage)
        return stage
    separate = {key: build_stage(key, [key]) for key in stage_ids}
    stages = list(separate.values())
    if merge_joint and 'joint' in separate:
        choices = []
        for source in sources:
            if source not in separate:
                continue
            try:
                merged = build_stage(source + '_joint', [source, 'joint'])
            except DeepResearchError as exc:
                if exc.code != 'comparison_stage_evidence_capacity':
                    raise
                continue
            except ValueError as exc:
                if str(exc) != 'prompt_fixed_content_too_large':
                    raise
                continue
            candidate = [value for key, value in separate.items() if key not in {source, 'joint'}] + [merged]
            choices.append(candidate)
        if choices:
            stages = min(choices, key=lambda group: sum(s['inputBytes'] for s in group))
    retained = {eid for stage in stages for eid in stage['suppliedEvidenceIds']}
    if not stages or sum(len(v) for v in assigned.values()) != len(wire_bundles):
        raise ValueError('Comparison stage allocation is incomplete')
    budget = record.get('budget', {})
    if any(type(budget.get(k)) is not int or budget[k] < 0
           for k in ('maxModelCalls', 'modelCalls', 'reservedModelCalls')):
        raise ValueError('Invalid comparison stage call budget')
    remaining = budget['maxModelCalls'] - budget['modelCalls'] - budget['reservedModelCalls']
    call_floor = minimum_completion_calls(len(stages), len(all_targets))
    snapshot = {'version': 1, 'maxInputBytes':max_input_bytes, 'question': str(question),
                'questionLayers': list(getattr(question,'instruction_layers',(str(question),))),
                'requirements': deepcopy(requirements),
                'sources': deepcopy(sources), 'aliases': {eid: aliases[eid] for eid in sorted(retained)},
                'rows': [deepcopy(row) for row in rows if row['evidenceId'] in retained],
                'tables': deepcopy(tables), 'stages': stages,
                'admission': {'remainingModelCalls': remaining, 'callLowerBound': call_floor,
                              'additionalAdviceOrRecheckCallsMayBeRequired': True,
                              'providerTokensAndWallClockFitEstablished': False,
                              'generationInputBytesTotal': sum(s['inputBytes'] for s in stages)},
                'sourcePolicy': deepcopy(record.get('sourcePolicy')),
                'contracts': {k: deepcopy(v) for k, v in record.items() if k.endswith('ContractVersion')},
                'budgetLimits': {k: budget.get(k) for k in ('maxModelCalls','maxTokens','maxWallClockSeconds')},
                'allFrozenPremiseBundlesRetained': True, 'scientificApproval': False}
    snapshot['inputDigest'] = digest({k: v for k, v in snapshot.items() if k != 'admission'})
    prior = record.get('state', {}).get('comparisonStageInput')
    if prior is not None:
        if (not isinstance(prior, dict) or prior.get('scientificApproval') is not False
                or prior.get('inputDigest') != snapshot['inputDigest']
                or digest({k: v for k, v in prior.items() if k not in {'admission','inputDigest'}})
                   != snapshot['inputDigest']):
            raise DeepResearchError('invalid_comparison_stage_input', '已保存比较输入或身份改变，不能重发。')
        return deepcopy(prior)
    if remaining < call_floor:
        raise BudgetExhaustedError('comparisonStageCalls', remaining, call_floor)
    return snapshot
