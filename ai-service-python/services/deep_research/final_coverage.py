"""A bounded final-answer audit, distinct from retrieval and factual verification."""
import json

from services.deep_research.contracts import BudgetExhaustedError


MIN_COVERAGE_OUTPUT_TOKENS = 3500
DEFAULT_COVERAGE_INPUT_BYTES = 24000
SHORT_COMPARISON_OUTPUT_TOKENS = 1200
SMALL_COMPARISON_PROCESS_OUTPUT_TOKENS = 2500


def coverage_output_tokens(plan, claims):
    """Allow a bounded structured audit to grow with the frozen answer contract.

    This is capacity planning, never a completion verdict. Small audits keep
    their old allowance; long ones do not share a fixed 3500-token response.
    """
    obligations = [o for p in plan for o in p.get('obligations', [])]
    criteria = sum(len(o.get('completionCriteria', [])) for o in obligations)
    return min(8192, max(MIN_COVERAGE_OUTPUT_TOKENS, 512 + 450 * len(obligations) + 240 * criteria + 120 * len(claims)))


def coverage_prompt_byte_limit(budget, output_tokens=3500, *, max_input_bytes=DEFAULT_COVERAGE_INPUT_BYTES):
    """Fit to currently available finalization capacity; admission stays atomic."""
    if not budget or 'maxTokens' not in budget:
        return max_input_bytes
    from services.deep_research.finalization_pool import prepare_finalization_budget, released_reserve_tokens
    budget = prepare_finalization_budget(budget, {'modelCalls': 1}, True, 'verify_answer_coverage')
    keys = ('maxTokens', 'tokens', 'reserveTokens', 'normalTokens',
            'maxModelCalls', 'modelCalls', 'reserveModelCalls', 'reservedModelCalls')
    if any(type(budget.get(k, 0)) is not int or budget.get(k, 0) < 0 for k in keys):
        return 0
    maximum, used, reserve, normal, calls, ordinary, reserved, final = [budget.get(k, 0) for k in keys]
    if reserve > maximum or reserved > calls or ordinary + final >= calls:
        return 0
    remaining = maximum - used
    if final >= reserved:
        if ordinary >= calls - reserved:
            return 0
        remaining = min(remaining, maximum - reserve - normal + released_reserve_tokens(budget))
    return max(0, min(max_input_bytes, remaining - output_tokens - 1024))


def audit_final_answer(run_id, question, plan, claims, evidence, invoke, parse, *, budget=None,literal_dimensions=False,diagnostics=False,request_contract=False,claim_check=False,task_sources=False,request_semantics=0,binding_catalog=False,scoped_catalog=False,identification_locators=False,coherence=False,shared_evidence_context=False,shared_decision_inputs=False,consolidated_instructions=False,literal_limits=False,correct_process_bindings=False,reasoned_process_bindings=False,comparison_cells=None,comparison_audit_envelope=False,empty_missing_limits=False,compact_comparison_layout=False,compact_comparison_checks=False,fit_compact_comparison_budget=False,require_joint_conclusions=False,compact_comparison_instructions=False,comparison_coherence_excerpts=False,comparison_source_labels=False,empty_missing_process=False,inline_comparison_paper_labels=False,scoped_comparison_coherence=False,bounded_comparison_packet=False,rendered_comparison_packet=False,local_comparison_check_fields=False,label_comparison_checks=False,inline_comparison_limits=False,measure_reservation=False,
                       transformation_processes=False,require_covered_bindings=False,root_coherence=False,
                       share_comparison_evidence_sentences=False, checked_comparison_scope_expressions=None,
                       extend_comparison_audit_window=False, localize_comparison_gap=False,
                       explain_comparison_gap=False, shared_experiment_phrases=None, rendered_citation_links=False,
                       requested_endpoint=False, share_comparison_evidence_overlaps=False, compact_rendered_citations=False,
                       counted_comparison_audit=False, counted_experiment_audit=False,
                       larger_counted_comparison_window=False, pinned_method_access=False, compiled_experiment_roles=(),
                       reservation_counter=None):
    shared_experiment_packet = shared_experiment_phrases is not None
    if shared_experiment_packet:
        from services.deep_research import shared_experiment_answer_packet as experiment_packet
        if not (consolidated_instructions and shared_decision_inputs and shared_evidence_context and diagnostics
                and coherence and scoped_catalog and literal_limits and request_contract == 5
                and comparison_cells is None and not root_coherence):
            raise ValueError('Shared experiment audit requires complete fixed checks and original evidence')
    if measure_reservation and not (claims and plan and invoke):
        return 0
    if rendered_comparison_packet and not bounded_comparison_packet:
        raise ValueError('Rendered comparison audit requires a bounded packet')
    if type(bounded_comparison_packet) is not bool or bounded_comparison_packet and not compact_comparison_instructions:
        raise ValueError('Bounded comparison packets require compact audit instructions')
    if type(comparison_coherence_excerpts) is not bool or comparison_coherence_excerpts and not compact_comparison_instructions:
        raise ValueError('Coherence excerpts require the compact comparison audit')
    if type(compact_comparison_instructions) is not bool or compact_comparison_instructions and not compact_comparison_checks:
        raise ValueError('Compact audit instructions require compact comparison checks')
    if type(require_joint_conclusions) is not bool or require_joint_conclusions and not comparison_audit_envelope:
        raise ValueError('Joint conclusion validation requires typed comparison presentation')
    if type(fit_compact_comparison_budget) is not bool or fit_compact_comparison_budget and not compact_comparison_checks:
        raise ValueError('Adaptive audit capacity requires compact comparison checks')
    if type(extend_comparison_audit_window) is not bool or extend_comparison_audit_window and not fit_compact_comparison_budget:
        raise ValueError('Extended comparison audit requires adaptive capacity')
    if type(counted_comparison_audit) is not bool or counted_comparison_audit and not (
            extend_comparison_audit_window and rendered_comparison_packet and diagnostics):
        raise ValueError('Counted audit requires the complete rendered comparison packet')
    if type(larger_counted_comparison_window) is not bool or (
            larger_counted_comparison_window and not counted_comparison_audit):
        raise ValueError('Larger comparison window requires counted audit transport')
    if type(counted_experiment_audit) is not bool or counted_experiment_audit and not shared_experiment_packet:
        raise ValueError('Counted experiment audit requires the complete rendered proposal packet')
    if type(compact_comparison_checks) is not bool or compact_comparison_checks and not comparison_audit_envelope:
        raise ValueError('Compact comparison checks require the comparison audit envelope')
    if type(empty_missing_limits) is not bool or empty_missing_limits and not literal_limits:
        raise ValueError('Empty missing limits require literal limit validation')
    if type(reasoned_process_bindings) is not bool or reasoned_process_bindings and not correct_process_bindings:
        raise ValueError('Reasoned binding correction requires active correction policy')
    if (type(correct_process_bindings) is not bool or correct_process_bindings
            and not (type(request_contract) is int and request_contract==5 and consolidated_instructions and diagnostics and literal_limits)):
        raise ValueError('Process binding correction requires complete version5 coverage checks')
    correction_note=None
    if type(literal_limits) is not bool or literal_limits and not consolidated_instructions:
        raise ValueError('Literal limits require consolidated coverage instructions')
    if type(consolidated_instructions) is not bool or consolidated_instructions and not (type(request_contract) is int and request_contract in (3,4,5)):
        raise ValueError('Consolidated instructions require fixed request coverage')
    if type(requested_endpoint) is not bool or requested_endpoint and not consolidated_instructions:
        raise ValueError('Requested process endpoints require consolidated coverage instructions')
    if type(shared_decision_inputs) is not bool or shared_decision_inputs and not (type(request_contract) is int and request_contract in (3,4,5)):
        raise ValueError('Shared decision inputs require fixed request coverage')
    if type(shared_evidence_context) is not bool or shared_evidence_context and not diagnostics:
        raise ValueError('Shared coverage evidence requires complete-context admission')
    if type(coherence) is not bool:raise ValueError('Invalid answer coherence policy')
    if (type(comparison_audit_envelope) is not bool or comparison_audit_envelope and not
            (coherence and comparison_cells is not None and comparison_cells.get('version')==3
             and consolidated_instructions and request_contract==5 and shared_decision_inputs
             and shared_evidence_context and diagnostics and (not binding_catalog or scoped_catalog))):
        raise ValueError('Invalid comparison audit envelope policy')
    if type(binding_catalog) is not bool:raise ValueError('Invalid binding catalog policy')
    if type(scoped_catalog) is not bool or scoped_catalog and not (binding_catalog and request_contract):raise ValueError('Invalid scoped catalog policy')
    if type(identification_locators) is not bool:raise ValueError('Invalid identification locator policy')
    if type(request_semantics) is not int or request_semantics not in (0,2):raise ValueError('Invalid coverage semantics policy')
    if type(task_sources) is not bool:raise ValueError('Invalid task source disclosure policy')
    from services.deep_research.answer_coverage import answer_coverage_gaps
    from services.deep_research.selection import balanced_sample, surrounding_context

    # A plan can itself omit part of the request. Audit the original question as
    # well as each planned obligation, without changing the stored research plan.
    from services.deep_research.obligation_purpose import normalize_obligation_purposes, nonblocking_research_obligations
    audit_plan = normalize_obligation_purposes(plan, question)
    from services.deep_research.display_metadata import answer_display_metadata, display_metadata_digest
    from services.deep_research.access_disclosure import access_requirements
    display_metadata = answer_display_metadata(claims, evidence, **({"task_sources":True} if task_sources else {}), **({"request_semantics":2} if request_semantics==2 else {}),identification_locators=identification_locators,
                                              **({'pinned_method_access':pinned_method_access} if pinned_method_access else {}))
    if binding_catalog:display_metadata={**display_metadata,'answerBindingCatalogVersion':1}
    identity = None
    if plan and question:
        known = {o['obligationId'] for p in plan for o in p.get('obligations', [])}
        identity = 'answer_scope'
        while identity in known:
            identity += '_'
        audit_plan.append({'obligations': [{'obligationId': identity, 'question': question}]})
    verdicts = []
    status = 'not_checked'
    invalid_aspects = []
    criterion_gaps = {}
    invalid_criteria = []
    nonblocking = []
    budget_limit = None
    diagnostic_errors, gap_details = [], {}
    request_response_errors = []
    missing_request_excerpt = None
    missing_answer_element = None
    coherence_result=None
    if claims and plan and invoke:
        cited = {ref for claim in claims for ref in claim.get('evidenceRefs', [])}
        selected = balanced_sample(sorted(evidence, key=lambda e: e.get('evidenceId') not in cited),
            lambda e: (e.get('sourceWorkId'), tuple(e.get('obligationIds', []))), 20)
        if diagnostics:
            selected = ([e for e in evidence if e.get('evidenceId') in cited]
                        + [e for e in selected if e.get('evidenceId') not in cited])
        from uuid import uuid4
        from services.deep_research.prompt_budget import fit_evidence_prompt
        from services.deep_research.verification_aliases import (
            encode_verification_inputs, restore_visible_evidence, restore_coverage_evidence)
        # The audit can inspect uncited passages for omitted conditions; these
        # aliases shorten identities without changing any claim's citations.
        wire_claims, selected, reverse_aliases = encode_verification_inputs(
            [*claims, {'evidenceRefs': [e['evidenceId'] for e in selected]}], selected)
        wire_claims = wire_claims[:-1]
        evidence_marker = uuid4().hex
        rows = [{
            'evidenceId': e['evidenceId'], 'quote': e.get('quote', ''),
            'sourceContext': surrounding_context(e), 'source': e.get('sourceWorkId'),
            'conditions': e.get('conditions', {}),
            'accessLevel': e.get('accessLevel'),
        } for e in selected]
        from services.deep_research.execution_materialization import verification_claim_view
        # Remove only the exact generated suffix, retaining original prose,
        # conditions and all typed values. The audit still sees the full answer;
        # duplicated display text is reproducible from executionSpec.
        wire_claims = [verification_claim_view(c) for c in wire_claims]
        wire_obligations = []
        for item in audit_plan:
            for obligation in item.get('obligations', []):
                # Queries guide acquisition, not final-answer requirements.
                # Exact repeated user text is referenced, never abbreviated.
                row = {key: value for key, value in obligation.items() if key != 'searchQuery'}
                for field in ('question', 'requestExcerpt'):
                    if row.get(field) == question:
                        row[field + 'Ref'] = 'userQuestion'
                        del row[field]
                wire_obligations.append(row)
        if consolidated_instructions:
            from services.deep_research.request_coverage import contract,focus_answer
            from services.deep_research.coverage_instructions import prompt as instruction_prompt
            fixed_requirements=contract(audit_plan,question,whole_question_id=identity,
                literal_request_dimensions=request_contract in (2,3,4,5),
                process_explanations=request_contract in (4,5), transformation_processes=transformation_processes)
            catalog=None
            if binding_catalog:
                from services.deep_research.coverage_binding_catalog import build,build_scoped
                permissions=access_requirements(audit_plan,joint=request_semantics==2,citation_access=True,
                                                pinned_method_access=pinned_method_access) if task_sources else {}
                catalog=(build_scoped(claims,display_metadata,fixed_requirements,permissions) if scoped_catalog
                    else build(claims,display_metadata))
            if shared_experiment_packet:
                prompt = experiment_packet.prompt(question, fixed_requirements, wire_claims, display_metadata,
                                                  catalog, evidence_marker, shared_experiment_phrases)
            else:
                prompt=instruction_prompt(question,fixed_requirements,wire_claims,display_metadata,evidence_marker,
                    shared_inputs=shared_decision_inputs,task_sources=task_sources,binding_catalog=catalog,
                    scoped_catalog=scoped_catalog,coherence=coherence,request_semantics=request_semantics,
                    process_explanations=request_contract in (4,5),distinct_roles=request_contract==5,
                    **({'root_coherence':True} if root_coherence else {}),
                    **({'literal_limits':True} if literal_limits else {}),
                    **({'requested_endpoint':True} if requested_endpoint else {}))
                prompt=focus_answer(prompt,question,fixed_requirements,wire_claims,display_metadata,
                    **({'shared_inputs':True} if shared_decision_inputs else {}))
        else:
            from services.deep_research.coverage_policy import FINAL_COVERAGE_POLICY
            prompt = f'''Audit whether the FINAL ACCEPTED ANSWER fully answers the user's question.
Question: {question}
Research and answer obligations (including the original question): {json.dumps(wire_obligations, ensure_ascii=False, separators=(',', ':'))}
Accepted final claims: {json.dumps(wire_claims, ensure_ascii=False, sort_keys=True, separators=(',', ':'))}
Server-rendered answer metadata: {json.dumps(display_metadata, ensure_ascii=False, separators=(',', ':'))}
Available evidence for detecting omitted conditions: {evidence_marker}

{FINAL_COVERAGE_POLICY}
In input obligations, questionRef/requestExcerptRef="userQuestion" resolves to the
EXACT full Question above. Return literal excerpts, never the reference label.
Return only a JSON array, exactly one entry for each of these obligationIds,
including the original-question scope: {json.dumps([o['obligationId'] for p in audit_plan for o in p.get('obligations', [])])}'''
            criterion_shape = {o['obligationId']: [
                {'criterionId': c['criterionId'], 'responseType': c['responseType'],
                 'status': 'covered|partial|missing', 'bindings': []} for c in o['completionCriteria']]
                for item in audit_plan for o in item.get('obligations', []) if o.get('completionCriteria')}
            if criterion_shape:
                prompt += '\nReturn BOTH aspects and criteria. Copy the following fixed criterion identities into each corresponding obligation object. '
                prompt += 'Replace each status with one actual verdict and supply only valid answer bindings; do not omit or rename criterionIds. '
                prompt += 'Obligations absent from this map do not require criteria.\nRequired criterion fields by obligation: '
                prompt += json.dumps(criterion_shape, ensure_ascii=False, separators=(',', ':'))
            if literal_dimensions:
                from services.deep_research.request_dimensions import FINAL_DIMENSION_POLICY
                prompt+='\n'+FINAL_DIMENSION_POLICY
            if diagnostics:
                from services.deep_research.coverage_diagnostics import GUIDANCE
                prompt += '\n' + GUIDANCE
            if request_contract:
                from services.deep_research.request_coverage import contract, prompt as request_prompt
                fixed_requirements=contract(audit_plan,question,whole_question_id=identity,
                    literal_request_dimensions=type(request_contract) is int and request_contract in (2,3,4,5),
                    process_explanations=type(request_contract) is int and request_contract in (4,5),
                    transformation_processes=transformation_processes)
                prompt=request_prompt(question,fixed_requirements,wire_claims,display_metadata,evidence_marker,FINAL_COVERAGE_POLICY,
                    **({'shared_inputs':True} if shared_decision_inputs else {}),
                    **({'process_explanations':True,**({'distinct_roles':True} if request_contract==5 else {})} if type(request_contract) is int and request_contract in (4,5) else {}))
                if literal_dimensions:
                    prompt+='\n'+FINAL_DIMENSION_POLICY
            if claim_check:
                from services.deep_research.claim_check import AUDIT_GUIDANCE
                prompt+='\n'+AUDIT_GUIDANCE
            if type(request_contract) is int and request_contract in (3,4,5):
                from services.deep_research.request_coverage import focus_answer
                prompt=focus_answer(prompt,question,fixed_requirements,wire_claims,display_metadata,
                    **({'shared_inputs':True} if shared_decision_inputs else {}))
            if task_sources:
                from services.deep_research.access_disclosure import COVERAGE_GUIDANCE
                prompt=prompt.replace('Overall/criterion/scientific\nbindings still require text/conditions.','Scientific or mixed bindings still require text/conditions.')
                prompt+='\n'+COVERAGE_GUIDANCE
            if request_semantics==2:
                from services.deep_research.joint_answer_bindings import GUIDANCE
                prompt+='\n'+GUIDANCE
            if binding_catalog:
                from services.deep_research.coverage_binding_catalog import build,GUIDANCE as binding_guidance
                if scoped_catalog:
                    from services.deep_research.coverage_binding_catalog import build_scoped,SCOPED_GUIDANCE
                    permissions=access_requirements(audit_plan,joint=request_semantics==2,citation_access=True,
                                                    pinned_method_access=pinned_method_access) if task_sources else {}
                    prompt+='\n'+binding_guidance+'\n'+SCOPED_GUIDANCE+'\nAvailable answer bindings by check: '+json.dumps(build_scoped(claims,display_metadata,fixed_requirements,permissions),ensure_ascii=False,separators=(',',':'))
                else:
                    prompt+='\n'+binding_guidance+'\nAvailable answer bindings: '+json.dumps(build(claims,display_metadata),ensure_ascii=False,separators=(',',':'))
            if coherence:
                from services.deep_research.answer_coherence import GUIDANCE
                prompt+='\n'+GUIDANCE
        if comparison_cells is not None:
            from services.deep_research.comparison_presentation import audit_view
            prompt += ('\nServer-rendered comparison presentation (display metadata, not scientific evidence): '
                       + json.dumps(audit_view(comparison_cells, claims), ensure_ascii=False, separators=(',', ':'))
                       + '\nThe table contains only accepted claims. Assess their scientific content against the evidence '
                         'and the full question as usual. Empty cells are unresolved, not proof of absence in a paper. '
                         'The server supplies the table format; layout alone cannot establish factual support or coverage. '
                         'Bind scientific verdicts to accepted claim text/conditions, not to layout metadata.')
        if pinned_method_access and task_sources and binding_catalog and scoped_catalog:
            prompt += ('\nFor a check asking for both the access level and a method citation from a specified version, '
                       'bind text and sourceAccessSummary on the same accepted claim if it cites that method passage '
                       'and the check catalog permits both fields. The label can answer access without repeating it in the prose.')
            if pinned_method_access == 2:
                prompt += ('\nFor a check requiring the edition, physical pages and access disclosure, '
                           'bind text and sourceAccessSummary on the same accepted claim only when the catalog permits both. '
                           'The claim text must identify its cited edition and physical pages.')
        template = prompt
        try:
            output_tokens = coverage_output_tokens(audit_plan, claims)
            from services.deep_research.shared_strings import input_text
            render = lambda selected_rows: template.replace(evidence_marker,
                input_text(selected_rows) if shared_evidence_context else json.dumps(selected_rows, ensure_ascii=False, separators=(',', ':')), 1)
            check_labels = None
            inline_limits = frozenset()
            if (comparison_cells is not None and type(comparison_cells.get('version')) is int
                    and comparison_cells['version'] == 3 and consolidated_instructions
                    and type(request_contract) is int and request_contract == 5
                    and shared_decision_inputs and shared_evidence_context and diagnostics
                    and (catalog is None or scoped_catalog)):
                from services.deep_research.comparison_audit import renderer
                if label_comparison_checks:
                    from services.deep_research.comparison_audit_labels import labels, limit_ids
                    check_labels = labels(fixed_requirements)
                    if inline_comparison_limits and literal_limits:
                        inline_limits = limit_ids(fixed_requirements)
                renderer_metadata = display_metadata
                if rendered_comparison_packet and 'sourceAccessRecords' in display_metadata:
                    access = {reverse_aliases[row['evidenceId']]: row['accessLevel'] for row in rows
                              if row['evidenceId'] in reverse_aliases}
                    records = display_metadata['sourceAccessRecords']
                    if all(key in access and access[key] == level for key, level in records.items()):
                        renderer_metadata = {k: v for k, v in display_metadata.items() if k != 'sourceAccessRecords'}
                render = renderer(question, fixed_requirements, wire_claims, renderer_metadata,
                    comparison_cells, catalog=catalog, task_sources=task_sources,
                    request_semantics=request_semantics, process_explanations=True,
                    literal_limits=literal_limits, coherence=coherence, object_envelope=comparison_audit_envelope,
                    compact_layout=compact_comparison_layout, compact_checks=compact_comparison_checks,
                    compact_instructions=compact_comparison_instructions, coherence_excerpts=comparison_coherence_excerpts,
                    source_labels=comparison_source_labels, inline_paper_labels=inline_comparison_paper_labels, scoped_coherence=scoped_comparison_coherence, bounded_packet=bounded_comparison_packet, rendered_packet=rendered_comparison_packet, local_check_fields=local_comparison_check_fields, check_labels=check_labels, inline_limit_bindings=bool(inline_limits), require_covered_bindings=require_covered_bindings,
                    share_evidence_sentences=share_comparison_evidence_sentences,
                    share_evidence_overlaps=share_comparison_evidence_overlaps,
                    compact_rendered_citations=compact_rendered_citations)
                if localize_comparison_gap and check_labels and identity in check_labels:
                    from services.deep_research.comparison_gap_excerpt import guidance
                    original_render = render
                    request_code = check_labels[identity][1].get('request')
                    if request_code:
                        render = lambda rows: original_render(rows) + guidance(request_code, explain=explain_comparison_gap)
            if rendered_citation_links:
                from services.deep_research.coverage_instructions import citation_display_note
                note = citation_display_note(wire_claims, selected, compact=compact_rendered_citations)
                prior_render = render
                render = lambda rows: prior_render(rows) + note
            fixed_bytes = len(render([]).encode('utf-8'))
            def fit(byte_limit, *, cited_only=False):
                if byte_limit <= 0 or fixed_bytes > byte_limit:
                    raise BudgetExhaustedError('coveragePromptBytes', byte_limit, fixed_bytes)
                if diagnostics:
                    from services.deep_research.coverage_diagnostics import fit_complete_context
                    required = {ref for c in wire_claims for ref in c.get('evidenceRefs', [])}
                    selected = [row for row in rows if row['evidenceId'] in required] if cited_only else rows
                    return fit_complete_context(selected, render, byte_limit, required)
                return fit_evidence_prompt(rows, render, max_bytes=byte_limit)

            attempts = [output_tokens]
            if fit_compact_comparison_budget and output_tokens > MIN_COVERAGE_OUTPUT_TOKENS:
                attempts.append(MIN_COVERAGE_OUTPUT_TOKENS)
            if fit_compact_comparison_budget and rendered_comparison_packet:
                checks = [check for row in fixed_requirements for check in row['checks']]
                if (share_comparison_evidence_sentences and len(checks) <= 8
                        and sum(bool(check.get('processRequired')) for check in checks) == 1
                        and not any(check.get('responseType') == 'limitation' for check in checks)):
                    attempts.append(SMALL_COMPARISON_PROCESS_OUTPUT_TOKENS)
                if len(checks) <= 12 and not any(
                        check.get('processRequired') or check.get('responseType') == 'limitation' for check in checks):
                    attempts.append(SHORT_COMPARISON_OUTPUT_TOKENS)
            if shared_experiment_packet and experiment_packet.permits_short_output(fixed_requirements):
                attempts.append(experiment_packet.SHORT_OUTPUT_TOKENS)
            if measure_reservation:
                # Use the same renderer and minimum admissible output envelope.
                # This path only sizes the accepted answer and all cited rows.
                required_ids = {ref for claim in wire_claims for ref in claim.get('evidenceRefs', [])}
                required_rows = [row for row in rows if row['evidenceId'] in required_ids]
                from services.deep_research.repair_budget import FRAMING_TOKENS
                counted_prompt = render(required_rows)
                estimate = len(counted_prompt.encode('utf-8')) + min(attempts) + FRAMING_TOKENS
                if reservation_counter is not None:
                    measured = reservation_counter(counted_prompt, MIN_COVERAGE_OUTPUT_TOKENS)
                    if type(measured) is int and measured > 0:
                        return min(estimate, measured)
                return estimate
            previous_limit = -1
            counted = False
            windows = [DEFAULT_COVERAGE_INPUT_BYTES]
            if extend_comparison_audit_window:
                from services.deep_research.comparison_audit_envelope import EXTENDED_INPUT_BYTES
                windows.append(EXTENDED_INPUT_BYTES)
            if shared_experiment_packet:
                windows.append(experiment_packet.MAX_INPUT_BYTES)
            for window, allowance in ((window, allowance) for window in windows for allowance in attempts):
                limit = coverage_prompt_byte_limit(budget, allowance, max_input_bytes=window)
                if limit <= previous_limit:
                    continue
                previous_limit = limit
                try:
                    prompt, rows = fit(limit, cited_only=shared_experiment_packet
                                       and allowance == experiment_packet.SHORT_OUTPUT_TOKENS)
                except BudgetExhaustedError as exc:
                    admission_error = exc
                    continue
                output_tokens = allowance
                if allowance in (SHORT_COMPARISON_OUTPUT_TOKENS, SMALL_COMPARISON_PROCESS_OUTPUT_TOKENS):
                    # All checks and cited rows fit. Give unused capacity back
                    # to the response; truncated verdicts still fail closed.
                    spare = limit - len(prompt.encode('utf8'))
                    extra = min(MIN_COVERAGE_OUTPUT_TOKENS - output_tokens, spare)
                    output_tokens += extra
                    limit -= extra
                break
            else:
                if not (counted_comparison_audit or counted_experiment_audit) or previous_limit <= 0:
                    raise admission_error
                # The first attempt used a worst-case byte bound. Count the
                # same complete audit with all cited context and skip optional
                # uncited excerpts. Hard transport and ledger limits still apply.
                counted_window = (experiment_packet.COUNTED_MAX_INPUT_BYTES
                                  if counted_experiment_audit else max(windows))
                if larger_counted_comparison_window:
                    from services.deep_research.comparison_audit_envelope import COUNTED_INPUT_BYTES
                    counted_window = COUNTED_INPUT_BYTES
                prompt, rows = fit(counted_window, cited_only=True)
                output_tokens = min(attempts) if counted_experiment_audit else MIN_COVERAGE_OUTPUT_TOKENS
                counted = True
            result = invoke(run_id, 'verify_answer_coverage', prompt,
                            {'max_tokens': output_tokens, 'temperature': 0.0}, use_reserve=True,
                            **({'counted_audit': True} if counted else {}))
            content = result.get('content', '') if isinstance(result, dict) else getattr(result, 'content', '')
            finish = result.get('finishReason', result.get('finish_reason')) if isinstance(result, dict) else getattr(result, 'finish_reason', None)
            try:
                verdicts = parse(content) if finish != 'length' else None
                if coherence:
                    from services.deep_research.answer_coherence import extract
                    verdicts,coherence_result=extract(verdicts, question, claims, require_excerpts=comparison_coherence_excerpts)
                if request_contract:
                    from services.deep_research.request_coverage import normalize
                    if check_labels is not None and verdicts is not None:
                        from services.deep_research.comparison_audit_labels import restore
                        verdicts = restore(verdicts, check_labels, inline_limits=inline_limits)
                    if localize_comparison_gap:
                        from services.deep_research.comparison_gap_excerpt import extract
                        verdicts, missing_request_excerpt, missing_answer_element = extract(
                            verdicts, identity, question, explain=explain_comparison_gap)
                    raw_review=verdicts
                    verdicts=normalize(verdicts,fixed_requirements,claims=wire_claims,
                        compact_checks=compact_comparison_checks,
                        require_covered_bindings=require_covered_bindings,
                        **({'empty_missing_limits':True} if empty_missing_limits else {}),
                        **({'empty_missing_process':True} if empty_missing_process else {}),
                        **({'response_errors':request_response_errors} if diagnostics else {}),
                        **({'diagnose_unanchored_limits':True} if local_comparison_check_fields and diagnostics and literal_limits else {}),
                        **({'literal_limits':True} if literal_limits else {}),**({'process_explanations':True,**({'distinct_roles':True} if request_contract==5 else {})} if type(request_contract) is int and request_contract in (4,5) else {}))
            except (ValueError, TypeError):
                verdicts = None
            if (correct_process_bindings and isinstance(verdicts,list)
                    and not any(error['code'] == 'unbound_covered_check' for error in request_response_errors)):
                from services.deep_research.coverage_binding_correction import correct
                raw_review,verdicts,correction_note=correct(run_id,raw_review,verdicts,fixed_requirements,wire_claims,invoke,parse,max_bytes=limit,output_tokens=output_tokens,**({'reasoning':True} if reasoned_process_bindings else {}),**({'compact_checks':True,'empty_missing_limits':empty_missing_limits} if compact_comparison_checks else {}),
                    **({'empty_missing_process':True} if empty_missing_process else {}))
            status = 'checked' if isinstance(verdicts, list) and not request_response_errors else 'invalid_response'
            if isinstance(verdicts, list):
                verdicts = restore_coverage_evidence(verdicts, reverse_aliases)
                rows = restore_visible_evidence(rows, reverse_aliases)
                from services.deep_research.coverage_references import resolve_coverage_references
                verdicts = resolve_coverage_references(verdicts, claims, rows, display_metadata=display_metadata, **({"access_requirements":access_requirements(audit_plan, **({"joint":True} if request_semantics==2 else {}), **({"citation_access":True} if binding_catalog else {}), pinned_method_access=pinned_method_access)} if task_sources else {}))
                from services.deep_research.completion_criteria import completion_criteria_gaps, invalid_criterion_reviews
                invalid_criteria = invalid_criterion_reviews(audit_plan, claims, verdicts, **({"display_metadata":display_metadata} if task_sources else {}))
                if invalid_criteria:
                    status = 'invalid_response'
                from services.deep_research.experiment_deliverable import enforce_experiment_coverage
                verdicts = enforce_experiment_coverage(audit_plan, question, claims, verdicts,
                                                       whole_question_id=identity, compiled_roles=compiled_experiment_roles)
                criterion_gaps = completion_criteria_gaps(audit_plan, claims, verdicts, **({"display_metadata":display_metadata} if task_sources else {}))
                if request_contract and diagnostics and criterion_gaps:
                    from services.deep_research.coverage_diagnostics import bind_local_criterion_gaps
                    fixed_criteria = {o['obligationId']: o.get('completionCriteria', [])
                                      for item in audit_plan for o in item.get('obligations', [])}
                    verdicts = [bind_local_criterion_gaps(v, fixed_criteria[v['obligationId']],
                                criterion_gaps[v['obligationId']]) if isinstance(v, dict)
                                and v.get('obligationId') in criterion_gaps else v for v in verdicts]
                else:
                    verdicts = [{**v, 'status': 'partial'} if isinstance(v, dict)
                        and v.get('obligationId') in criterion_gaps else v for v in verdicts]
                # Explicitly reported missing subrequirements override an
                # inconsistent overall "covered", and remain repairable gaps.
                verdicts = [{**v, 'status': 'partial'} if isinstance(v, dict)
                    and v.get('status') == 'covered' and isinstance(v.get('aspects'), list)
                    and any(isinstance(a, dict) and a.get('status') in {'partial', 'missing'}
                            for a in v['aspects']) else v for v in verdicts]
                from services.deep_research.coverage_aspects import invalid_coverage_aspects
                invalid_aspects = invalid_coverage_aspects(verdicts, claims, rows,
                    [question, *[o.get('question', '') for p in audit_plan for o in p.get('obligations', [])]],
                    request_only_obligations=([o['obligationId'] for o in fixed_requirements]
                        if request_contract else [identity] if identity else []), display_metadata=display_metadata,
                    **({'pinned_method_plan':audit_plan} if pinned_method_access else {}))
                if invalid_aspects:
                    verdicts = [{**v, 'status': 'partial'} if isinstance(v, dict)
                        and v.get('obligationId') in invalid_aspects else v for v in verdicts]
                    status = 'invalid_response'
                if diagnostics:
                    from services.deep_research.coverage_diagnostics import validate
                    diagnostic_errors, gap_details = validate(verdicts,
                        [o['obligationId'] for p in audit_plan for o in p.get('obligations',[])])
                    if diagnostic_errors: status = 'invalid_response'
        except ValueError as exc:
            if not diagnostics or str(exc) != 'coverage_required_evidence_missing_or_ambiguous': raise
            status = 'invalid_response'
            diagnostic_errors = [str(exc)]
        except BudgetExhaustedError as exc:
            # Publish only supported text with an explicit coverage gap. Never
            # promote budget exhaustion to a complete answer or add a retry.
            status = 'budget_exhausted'
            budget_limit = exc.details
    if status == 'checked' and identity:
        nonblocking = nonblocking_research_obligations(plan, question, claims, verdicts,
                                                     identity, invalid_aspects)
    excluded = {row['obligationId'] for row in nonblocking}
    effective_plan = [{**item, 'obligations': [o for o in item.get('obligations', [])
                      if o.get('obligationId') not in excluded]} for item in audit_plan]
    gaps = answer_coverage_gaps(effective_plan, claims, verdicts, **({"display_metadata":display_metadata} if task_sources else {}))
    for gap in gaps:
        matching = [v for v in verdicts if isinstance(v, dict)
                    and v.get('obligationId') == gap.get('obligationId')] if isinstance(verdicts, list) else []
        if len(matching) == 1 and isinstance(matching[0].get('aspects'), list):
            gap['missingAspects'] = list(dict.fromkeys(a['requirement'].strip()
                for a in matching[0]['aspects'] if isinstance(a, dict)
                and a.get('status') in {'partial', 'missing'}
                and isinstance(a.get('requirement'), str) and a['requirement'].strip()))
            gap['aspectEvidenceRefs'] = list(dict.fromkeys(a['basis']['evidenceId']
                for a in matching[0]['aspects'] if isinstance(a, dict)
                and a.get('status') in {'partial', 'missing'}
                and isinstance(a.get('basis'), dict) and a['basis'].get('kind') == 'source'
                and isinstance(a['basis'].get('evidenceId'), str)))
            if (status == 'checked' and gap.get('obligationId') == identity and missing_request_excerpt
                    and any(isinstance(a, dict) and a.get('aspectId') == 'request'
                            and a.get('status') in ('partial', 'missing') for a in matching[0]['aspects'])):
                full_request = audit_plan[-1]['obligations'][0]['question'].strip()
                gap['missingAspects'] = list(dict.fromkeys(
                    missing_request_excerpt if part == full_request else part for part in gap['missingAspects']))
                gap['missingRequestExcerpt'] = missing_request_excerpt
        if len(matching) == 1 and isinstance(matching[0].get('missingDesignRoles'), list):
            from services.deep_research.experimental_reasoning import DESIGN_ROLE_LABELS
            gap['missingDesignRoles'] = matching[0]['missingDesignRoles']
            gap['missingAspects'] = list(dict.fromkeys([
                *gap.get('missingAspects', []), *['缺少已核实的' + DESIGN_ROLE_LABELS[role]
                    for role in gap['missingDesignRoles'] if role in DESIGN_ROLE_LABELS]]))
        if gap.get('obligationId') in criterion_gaps:
            gap['missingAspects'] = list(dict.fromkeys([
                *gap.get('missingAspects', []), *criterion_gaps[gap['obligationId']]]))
        if gap.get('obligationId') in gap_details:
            gap['gapDetail'] = gap_details[gap['obligationId']]
        if status in {'budget_exhausted', 'invalid_response'}:
            gap['missingEvidence'] = '回答完整性尚未核验'
            gap['auditStatus'] = status
        if correct_process_bindings:
            from services.deep_research.coverage_repair import review_binding_only
            preview={'status':status,'requestCoverageContractVersion':5,'verdicts':verdicts,
                'invalidAspectObligations':invalid_aspects,'invalidCriterionObligations':invalid_criteria,
                'diagnosticErrors':diagnostic_errors,'criterionGaps':criterion_gaps}
            if review_binding_only(preview,gap,invalid_process_reviews=True):
                gap.update(auditStatus='binding_unresolved',missingEvidence='回答完整性尚未核验：审核定位无效')
        if identity and gap.get('obligationId') == identity:
            gap['wholeQuestion'] = True
    if require_joint_conclusions:
        from services.deep_research.comparison_presentation import missing_joint_conclusions
        gap_by_id = {gap['obligationId']: gap for gap in gaps}
        for goal in missing_joint_conclusions(comparison_cells, claims,
                                              checked_scope_expressions=checked_comparison_scope_expressions):
            oid = goal['obligationId']
            if oid not in gap_by_id:
                gap_by_id[oid] = {'obligationId': oid, 'question': goal['question'], 'stage': 'answer'}
                gaps.append(gap_by_id[oid])
            gap_by_id[oid].update(missingJointConclusion=True,
                                  missingEvidence='尚未形成通过核验的联合比较结论')
            if goal.get('missingDeliverables'):
                gap_by_id[oid]['missingAspects'] = list(dict.fromkeys([
                    *gap_by_id[oid].get('missingAspects', []), *goal['missingDeliverables']]))
    from services.deep_research.completion_criteria import completion_contract_digest
    audit={'status': status, **({'coverageLimitContractVersion':1} if literal_limits else {}), **({'coverageInstructionsContractVersion':3 if requested_endpoint else 2 if rendered_citation_links else 1} if consolidated_instructions else {}), **({'coverageInputContractVersion':1} if shared_decision_inputs else {}), 'verdicts': verdicts if isinstance(verdicts, list) else [],
            **({'coverageEvidenceTransportVersion':1} if shared_evidence_context else {}),
            'completionContractDigest': completion_contract_digest(plan, claims),
            'displayMetadataDigest': display_metadata_digest(claims, evidence, **({"task_sources":True} if task_sources else {}), **({"request_semantics":2} if request_semantics==2 else {}),identification_locators=identification_locators,
                                                              **({'pinned_method_access':pinned_method_access} if pinned_method_access else {})),
            'gaps': gaps, 'invalidAspectObligations': invalid_aspects,
            **({'requestCoverageContractVersion':request_contract if type(request_contract) is int and request_contract in (2,3,4,5) else 1} if request_contract else {}),
            'wholeQuestionId': identity, 'nonblockingResearch': nonblocking,
            'criterionGaps': criterion_gaps,
            'invalidCriterionObligations': invalid_criteria,
            'budgetLimit': budget_limit,
            **({'diagnosticErrors':diagnostic_errors} if diagnostics else {})}
    if request_response_errors:
        audit['requestResponseErrors'] = request_response_errors
    if missing_answer_element and any(gap.get('missingRequestExcerpt') == missing_request_excerpt for gap in gaps):
        audit['wholeQuestionDiagnostic'] = {'requestExcerpt': missing_request_excerpt,
                                            'missingAnswerElement': missing_answer_element}
    if transformation_processes:
        audit['processExplanationVocabularyVersion'] = 1
    if comparison_cells is not None:
        from services.deep_research.comparison_presentation import audit_digest
        audit['comparisonPresentationDigest'] = audit_digest(comparison_cells, claims)
    if correct_process_bindings:
        audit['coverageBindingCorrectionContractVersion']=2 if reasoned_process_bindings else 1
        audit['processBindingCorrection']=correction_note or {'version':1,'status':'not_started','targets':[]}
    if coherence:
        from services.deep_research.answer_coherence import revalidate
        if coherence_result is not None:audit['answerCoherence']=coherence_result
        audit=revalidate(audit,question,claims)
    return audit


def _closure_source_ids(evidence,versioned):
    work=evidence.get('sourceWorkId');identities={work} if isinstance(work,str) and work else set()
    version=evidence.get('sourceVersionId')
    if versioned and isinstance(version,str) and version.startswith('arxiv:'):
        from services.deep_research.source_revisions import explicit_revisions
        if explicit_revisions(version)=={work:[version]}:identities.add(version)
    return identities


def _remove_reviewed_comparison_dependency_gaps(gaps, plan, audited_sources):
    from services.deep_research.dependencies import UNFINISHED_DEPENDENCY

    def pending_dependency(gap):
        return (isinstance(gap, dict) and gap.get('checked') is False
                and 'sourceWorkId' not in gap and gap.get('missingEvidence') == UNFINISHED_DEPENDENCY)

    blocking = {gap.get('obligationId') for gap in gaps
                if isinstance(gap, dict) and not pending_dependency(gap)}
    supported = {}
    eligible = {}
    for item in plan:
        obligations = item.get('obligations', [])
        checked = {o['obligationId'] for o in obligations
                   if o['obligationId'] not in blocking and o.get('requiredSources')
                   and set(o['requiredSources']).issubset(audited_sources.get(o['obligationId'], ()))}
        eligible[item['itemId']] = checked
        if obligations and len(checked) == len(obligations):
            supported[item['itemId']] = item

    resolved = set()
    while True:
        ready = {key for key, item in supported.items()
                 if set(item.get('dependencies', [])).issubset(resolved)} - resolved
        if not ready:
            break
        resolved.update(ready)
    # A verified obligation can clear its own stale dependency gap even if
    # another obligation in the same item still blocks downstream work.
    resolved_dependents = {oid for item in plan
                           if item.get('dependencies') and set(item['dependencies']).issubset(resolved)
                           for oid in eligible[item['itemId']]}
    return [gap for gap in gaps
            if not (pending_dependency(gap) and gap.get('obligationId') in resolved_dependents)]


def remaining_retrieval_gaps(gaps, audit, claims, evidence, *, plan=None, question="",versioned_sources=False,
                             comparison_draft=None, joint_coverage=(), reconcile_comparison_dependencies=False,
                             display_metadata=None, reconcile_conditional_advice=False, reconcile_deployment_review=False,
                             reconcile_scoped_example_companions=False, reconcile_physical_table_companions=False):
    """Return source gaps that still block the actual answer.

    Required research keeps the source-specific closure rule: a bounded factual
    answer may close it, never another paper's answer or an unchecked proposal.
    Separately audited unnecessary support questions are nonblocking, not solved;
    callers retain the untouched original gap list in the run's research history.
    """
    if type(versioned_sources) is not bool:raise ValueError('Invalid source gap closure policy')
    if audit.get('status') != 'checked':
        return list(gaps)
    # Revalidate against current accepted claims; a stored exemption list alone
    # is never enough, and the original source gaps remain in run history.
    from services.deep_research.obligation_purpose import nonblocking_research_obligations
    optional = nonblocking_research_obligations(plan, question, claims,
        audit.get('verdicts'), audit.get('wholeQuestionId'), audit.get('invalidAspectObligations', []))
    optional_ids = {row['obligationId'] for row in optional}
    gaps = [gap for gap in gaps if not isinstance(gap, dict) or gap.get('obligationId') not in optional_ids]
    missing = {g.get('obligationId') for g in audit.get('gaps', [])}
    from services.deep_research.answer_coverage import answer_coverage_gaps
    pending = [g for g in gaps if isinstance(g, dict) and g.get('obligationId')]
    if display_metadata:
        # Retrieval gaps are diagnostic rows and omit the criterion and version
        # constraints that authorized the final answer's display bindings.
        obligations = {o['obligationId']: o for item in plan or [] for o in item.get('obligations', [])
                       if o.get('obligationId')}
        pending = [obligations.get(g['obligationId'], g) for g in pending]
    check_plan = [{'obligations': pending}]
    missing.update(g.get('obligationId') for g in answer_coverage_gaps(
        check_plan, claims, audit.get('verdicts'), display_metadata=display_metadata))
    resolved_joint = set()
    if comparison_draft:
        from services.deep_research.comparison_joint_reports import resolved_benchmark_gap_keys
        resolved_joint = resolved_benchmark_gap_keys(comparison_draft, audit, claims, evidence, joint_coverage, missing,
            scoped_companions=reconcile_scoped_example_companions,
            physical_table_companions=reconcile_physical_table_companions)
    accepted = {c.get('claimId'): c for c in claims
                if c.get('verification') == 'semantic_passed' and c.get('kind') in {'reported', 'inference'}}
    origins = {e.get('evidenceId'): _closure_source_ids(e,versioned_sources) for e in evidence
               if e.get('verification', {}).get('literal') == 'passed'}
    covered = {}
    exact_covered = {}
    exact_origins = {}
    if reconcile_comparison_dependencies and comparison_draft and plan:
        from services.deep_research.comparison_presentation import audit_digest, metadata

        if (audit.get('answerCoherence', {}).get('coherent') is True
                and audit.get('comparisonPresentationDigest') == audit_digest(metadata(comparison_draft), claims)):
            versions = {(row['workId'], row['versionId']) for row in comparison_draft['sources'].values()}
            exact_origins = {e['evidenceId']: e['sourceWorkId'] for e in evidence
                             if (e.get('sourceWorkId'), e.get('sourceVersionId')) in versions
                             and e.get('accessLevel') == 'fulltext' and e['evidenceId'] in origins}
    for verdict in audit.get('verdicts', []):
        oid = verdict.get('obligationId')
        if verdict.get('status') != 'covered' or oid in missing:
            continue
        works = set()
        exact_works = set()
        for binding in verdict.get('bindings', []):
            claim = accepted.get(binding.get('claimId'), {})
            for ref in claim.get('evidenceRefs', []):
                works.update(origins.get(ref, set()))
                if ref in exact_origins:
                    exact_works.add(exact_origins[ref])
        covered[oid] = works
        if (oid not in audit.get('invalidAspectObligations', ())
                and oid not in audit.get('invalidCriterionObligations', ())):
            exact_covered[oid] = exact_works
    if reconcile_conditional_advice and exact_origins:
        _add_reviewed_advice_sources(exact_covered, comparison_draft, audit, claims, accepted, exact_origins)
    if reconcile_deployment_review and exact_origins:
        resolved_joint.update(_reviewed_deployment_gap_keys(
            comparison_draft, audit, claims, evidence, joint_coverage, exact_covered, exact_origins))
    remaining = [gap for gap in gaps if not isinstance(gap, dict)
                 or ((gap.get('obligationId'), gap.get('sourceWorkId'), gap.get('missingEvidence')) not in resolved_joint
                     and gap.get('sourceWorkId') not in covered.get(gap.get('obligationId'), set()))]
    return (_remove_reviewed_comparison_dependency_gaps(remaining, plan, exact_covered)
            if exact_origins else remaining)


def _add_reviewed_advice_sources(exact_covered, draft, audit, claims, factual_claims, exact_origins):
    """Resolve scheduling gaps for audited advice whose cited facts were checked separately."""
    verdicts = {v['obligationId']: v for v in audit['verdicts'] if v.get('obligationId') in exact_covered}
    factual_refs = {ref for verdict in verdicts.values() for binding in verdict.get('bindings', [])
                    for ref in factual_claims.get(binding.get('claimId'), {}).get('evidenceRefs', [])}
    advice = {claim['claimId']: claim for claim in claims if claim.get('verification') == 'proposal'
              and claim.get('kind') in ('proposal', 'suggestion') and not claim.get('executionSpec')}
    for oid, deliverables in draft.get('jointDeliverables', {}).items():
        if len(deliverables) != 1 or deliverables[0].get('kind') != 'conditional_advice' or oid not in verdicts:
            continue
        for binding in verdicts[oid].get('bindings', []):
            claim = advice.get(binding.get('claimId'), {})
            if oid in claim.get('obligationIds', []):
                exact_covered[oid].update(exact_origins[ref] for ref in claim.get('evidenceRefs', [])
                                          if ref in factual_refs and ref in exact_origins)


def _reviewed_deployment_gap_keys(draft, audit, claims, evidence, coverage, exact_covered, exact_origins):
    """Resolve only a joint retrieval gap matched by an accepted deployment receipt."""
    from services.deep_research.general_advice import deployment_review_refs

    supported = {}
    by_id = {c['claimId']: c for c in claims}
    for goal in draft.get('jointGoals', []):
        oid = goal['obligationId']
        if oid not in exact_covered or [d['kind'] for d in draft.get('jointDeliverables', {}).get(oid, [])] != ['conditional_advice']:
            continue
        works = {draft['sources'][alias]['workId'] for alias in goal['sourceAliases'] if alias in draft['sources']}
        rows = [v for v in audit.get('verdicts', []) if v.get('obligationId') == oid]
        if len(works) != 2 or len(rows) != 1 or rows[0].get('status') != 'covered':
            continue
        for binding in rows[0].get('bindings', []):
            claim = by_id.get(binding.get('claimId'), {})
            if oid not in claim.get('obligationIds', []):
                continue
            refs = deployment_review_refs(claim, evidence)
            sources = {exact_origins[ref] for ref in refs if ref in exact_origins}
            if sources == works:
                supported[oid] = works
                exact_covered[oid].update(works)
                break
    return {(row['obligationId'], row['sourceWorkId'], row['missingEvidence']) for row in coverage
            if row.get('sourceWorkId') in supported.get(row.get('obligationId'), ())
            and row.get('supportKind') == 'joint' and row.get('state') == 'unchecked'
            and row.get('checked') is True and row.get('missingEvidence')}
