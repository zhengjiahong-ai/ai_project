from copy import deepcopy
import json
from unittest.mock import Mock

import pytest


def test_dataset_name_neither_requires_nor_supplies_a_reported_number():
    from services.deep_research.verification import make_evidence, precheck_claims

    source = {'workId': 'paper', 'versionId': 'v1', 'contentHash': 'hash', 'accessLevel': 'fulltext'}
    quote = 'We used alpha = 1.0 on GLUE. CIFAR-10 and CIFAR-100 are dataset names.'
    evidence = make_evidence(source, quote, quote, location={'page': 17}, obligation_ids=[])
    claim = {'claimId': 'fact', 'kind': 'reported', 'detailLevel': 'fulltext',
             'text': '在 GLUE 上 α = 1.0，这不代表 CIFAR-10 上最优。',
             'evidenceRefs': [evidence['evidenceId']]}
    narrow_quote = quote.split('. CIFAR')[0] + '.'
    narrow = make_evidence(source, narrow_quote, quote, location={'page': 17}, obligation_ids=[])
    narrow_claim = {**claim, 'evidenceRefs': [narrow['evidenceId']]}
    assert precheck_claims([narrow_claim], [narrow])['rejected'][0]['reason'] == 'numeric_mismatch'
    assert not precheck_claims([narrow_claim], [narrow], named_dataset_numbers=True)['rejected']

    for text in ('在 CIFAR-10 上 α = 10。', '在 CIFAR-100 上 α = 100。', '在 CIFAR-10.5 上 α = 1.0。'):
        result = precheck_claims([{**claim, 'text': text}], [evidence], named_dataset_numbers=True)
        assert result['rejected'][0]['reason'] == 'numeric_mismatch'


def test_owned_pdf_dimensions_and_assigned_decimal_keep_exact_values():
    from services.deep_research.verification import make_evidence, precheck_claims

    source = {'workId': 'paper', 'versionId': 'v1', 'contentHash': 'hash', 'accessLevel': 'fulltext'}
    quote = 'We use 32-by-64 color images. The chosen survival probability is p = 0 .5.'
    evidence = make_evidence(source, quote, quote, location={'page': 5}, obligation_ids=[])
    claim = {'claimId': 'fact', 'kind': 'reported', 'detailLevel': 'fulltext',
             'text': '图像为 32×64，存活率 p = 0.5。', 'evidenceRefs': [evidence['evidenceId']]}
    def checked(text, *, revised=True, source_row=evidence):
        return precheck_claims([{**claim, 'text': text, 'evidenceRefs': [source_row['evidenceId']]}],
                               [source_row], quantity_spelling_version=24, pdf_numeric_spelling=revised)['rejected']

    assert checked(claim['text'], revised=False)
    assert not checked(claim['text'])
    for text in ('图像为 64×32。', '图像为 32×63。', '存活率 p = 0.6。'):
        assert checked(text)[0]['reason'] == 'numeric_mismatch'
    unbound = 'We measured 0 .5 units for two entries.'
    other = make_evidence(source, unbound, unbound, location={'page': 6}, obligation_ids=[])
    assert checked('论文报告测量值 0.5。', source_row=other)[0]['reason'] == 'numeric_mismatch'


@pytest.mark.parametrize('quote, supported, unsupported', [
    ('The dataset is split into 50k training images and 10k testing images. The last 5k images are held out.',
     '训练集 50000 张，测试集 10000 张，最后 5000 张留作验证。',
     '训练集 50000 张，测试集 11000 张，最后 5000 张留作验证。'),
    ('The learning rate was reduced by\na factor of 10 at 150 and 225 epochs.',
     '第 150、225 epoch 后各降低十倍。', '第 150、220 epoch 后各降低十倍。'),
    ('The error is the empirical risk with respect to 𝓁01 over the test data.',
     '测试错误率是 0-1 风险。', '0-1 风险的测试错误率为 1%。'),
])
def test_training_fact_spellings_preserve_reported_quantities(quote, supported, unsupported):
    from services.deep_research.verification import make_evidence, precheck_claims

    source = {'workId': 'paper', 'versionId': 'v1', 'contentHash': 'hash', 'accessLevel': 'fulltext'}
    evidence = make_evidence(source, quote, quote, location={'page': 5}, obligation_ids=[])
    claim = {'claimId': 'fact', 'kind': 'reported', 'detailLevel': 'fulltext',
             'text': supported, 'evidenceRefs': [evidence['evidenceId']]}
    assert precheck_claims([claim], [evidence], quantity_spelling_version=24)['rejected']
    assert not precheck_claims([claim], [evidence], quantity_spelling_version=24,
                               training_measurement_spelling=True)['rejected']
    assert precheck_claims([{**claim, 'text': unsupported}], [evidence], quantity_spelling_version=24,
                           training_measurement_spelling=True)['rejected'][0]['reason'] == 'numeric_mismatch'


def test_fact_packet_explains_its_scope_and_binding_limit():
    from services.deep_research.shared_experiment_review import (
        FACT_PACKET_SCOPE_MARKER, REFERENCE_MARKER, SCOPED_PACKET_MARKER, _scoped_packet_policy,
    )
    record = {REFERENCE_MARKER: 4, SCOPED_PACKET_MARKER: 6}
    facts = _scoped_packet_policy(record, {'factChecks': [['fact_0']]})
    sections = _scoped_packet_policy(record, {'factChecks': [], 'sectionChecks': [['section_0']]})
    assert 'omits the design' in facts
    assert 'sourceFacts only' in facts
    assert 'omits the design' not in sections
    assert 'at most 16' in facts and 'at most 16' in sections
    assert 'omits the design' not in _scoped_packet_policy(
        {**record, SCOPED_PACKET_MARKER: 5}, {'factChecks': [['fact_0']]})
    fact_only = _scoped_packet_policy(
        {**record, FACT_PACKET_SCOPE_MARKER: 1}, {'factChecks': [['fact_0']]})
    assert 'coherence among assigned facts only' in fact_only
    assert 'Bind issues to the text pointers supplied for those facts' in fact_only


def test_scoped_fact_prompt_names_the_exact_context_field_for_each_check():
    from services.deep_research.shared_experiment_review import FACT_CONTEXT_MARKER, SCOPED_PACKET_MARKER, _scoped_packet_policy

    packet = {'factChecks': [
        ['fact_0', 'figure', '/sourceFacts/0/text', [{'evidenceId': 'E4', 'field': 'before'}]],
        ['fact_1', 'measure', '/sourceFacts/1/text'],
    ]}
    policy = {SCOPED_PACKET_MARKER: 7, FACT_CONTEXT_MARKER: 5}
    prompt = _scoped_packet_policy(policy, packet)
    assert 'include them in evidenceBindings' in prompt
    assert 'fact_0 = E4.before' in prompt and 'fact_1 =' not in prompt
    assert 'fact_0 = E4.before' not in _scoped_packet_policy({**policy, FACT_CONTEXT_MARKER: 4}, packet)


def test_lifecycle_array_binding_proves_absence_without_approving_a_check():
    from services.deep_research.shared_experiment_review import _binding_findings

    proposal = {'steps': [{'reads': ['split'], 'creates': ['checkpoint'], 'updates': [],
                           'operation': {'action': 'Create checkpoint after registration'}}]}
    check = {'checkId': 'setup', 'status': 'failed', 'planBindings': ['/steps/0/reads'],
             'evidenceBindings': [], 'reason': 'No accepted camera update'}
    verdict = {'checks': [check], 'coherent': False, 'issues': [
        {'reason': 'Missing update', 'planBindings': ['/steps/0/updates']},
    ]}
    target = {'kind': 'initialization', 'pathPrefixes': ['/steps']}
    with pytest.raises(ValueError, match='scalar'):
        _binding_findings(verdict, proposal, {'setup': target}, {}, {}, references=True)
    args = verdict, proposal, {'setup': target}, {}, {}
    assert _binding_findings(*args, references=True, state_arrays=True) == ([], {})
    check['status'] = 'passed'
    assert _binding_findings(*args, references=True, state_arrays=True)[0] == ['missing_target_binding']
    check['planBindings'].append('/steps/0/operation/action')
    assert _binding_findings(*args, references=True, state_arrays=True) == ([], {})
    verdict['issues'][0]['planBindings'] = ['/steps']
    with pytest.raises(ValueError, match='scalar'):
        _binding_findings(*args, references=True, state_arrays=True)


def test_verified_pairing_lists_do_not_replace_a_substantive_plan_binding():
    from services.deep_research.shared_experiment_review import _binding_findings

    plan = {'pairing': {'sharedStateIds': ['raw'], 'cloneStepIds': ['copy'],
                        'identityChecks': 'Verify the checkpoint hash before cloning.'}}
    check = {'checkId': 'pairing', 'status': 'passed', 'planBindings': ['/pairing/sharedStateIds'],
             'evidenceBindings': []}
    targets = {'pairing': {'kind': 'pairing', 'pathPrefixes': ['/pairing']}}
    args = ({'checks': [check], 'issues': []}, plan, targets, {}, {})
    with pytest.raises(ValueError, match='scalar'):
        _binding_findings(*args, references=True, state_arrays=True)
    assert _binding_findings(*args, references=True, state_arrays=True, pairing_arrays=True)[0] == [
        'missing_target_binding',
    ]
    check['planBindings'].append('/pairing/identityChecks')
    assert _binding_findings(*args, references=True, state_arrays=True, pairing_arrays=True) == ([], {})


@pytest.mark.parametrize('pointer,expected', [
    ('/steps/@fit/operation/action', '/steps/1/operation/action'),
    ('/states/@checkpoint/representation', '/states/0/representation'),
    ('/steps/7/operation/action', '/steps/7/operation/action'),
    ('/steps/@missing/operation/action', None),
    ('/steps/@fit', None),
])
def test_named_review_binding_resolves_only_exact_proposal_ids(pointer, expected):
    from jsonschema import Draft202012Validator
    from services.deep_research.shared_experiment_review import _decode_batch

    plan = {'steps': [{'id': 'prepare'}, {'id': 'fit'}], 'states': [{'id': 'checkpoint'}]}
    result = {'checks': [{'checkId': 'section_0', 'planBindings': [pointer]}],
              'coherent': False, 'issues': [{'planBindings': [pointer]}]}
    reply = {'content': json.dumps(result), 'finishReason': 'stop'}
    validator = Draft202012Validator({'type': 'object'})
    if expected is None:
        with pytest.raises(ValueError, match='unknown ID or lacks a field'):
            _decode_batch(reply, ['section_0'], validator, named_plan=plan)
    else:
        checked = _decode_batch(reply, ['section_0'], validator, named_plan=plan)
        assert checked['checks'][0]['planBindings'] == [expected]
        assert checked['issues'][0]['planBindings'] == [expected]
    assert _decode_batch(reply, ['section_0'], validator) == result


def test_wrapped_proposal_path_resolves_once_without_weakening_exact_ids():
    from jsonschema import Draft202012Validator
    from services.deep_research.shared_experiment_review import _decode_batch, _pointer

    plan = {'steps': [{'id': 'fit', 'operation': {'action': 'Fit only on the training samples'}}]}
    raw = {'checks': [{'checkId': 'section_2', 'planBindings': ['/proposal/steps/@fit/operation/action']}],
           'coherent': True, 'issues': []}
    response = {'content': json.dumps(raw), 'finishReason': 'stop'}
    validator = Draft202012Validator({'type': 'object'})
    before = _decode_batch(response, ['section_2'], validator, named_plan=plan, named_id_version=5)
    assert before == raw
    after = _decode_batch(response, ['section_2'], validator, named_plan=plan, named_id_version=6)
    assert after['checks'][0]['planBindings'] == ['/steps/0/operation/action']
    assert json.loads(response['content']) == raw
    raw['checks'][0]['planBindings'] = ['/proposal/proposal/steps/@fit/operation/action']
    nested = _decode_batch({**response, 'content': json.dumps(raw)}, ['section_2'], validator,
                           named_plan=plan, named_id_version=6)
    with pytest.raises(KeyError):
        _pointer(plan, nested['checks'][0]['planBindings'][0])
    raw['checks'][0]['planBindings'] = ['/proposal/steps/@foreign/operation/action']
    with pytest.raises(ValueError, match='unknown ID'):
        _decode_batch({**response, 'content': json.dumps(raw)}, ['section_2'], validator,
                      named_plan=plan, named_id_version=6)


def test_action_only_operation_reference_preserves_typed_parameter_boundary():
    from jsonschema import Draft202012Validator
    from services.deep_research.shared_experiment_review import _decode_batch

    operation = {'action': 'Use the fixed update budget.', 'parameters': []}
    plan = {'steps': [{'id': 'fit', 'operation': operation}]}
    payload = {'checks': [{'checkId': 'section_5', 'planBindings': ['/proposal/steps/@fit/operation']}],
               'coherent': True, 'issues': []}
    response = {'content': json.dumps(payload), 'finishReason': 'stop'}
    validator = Draft202012Validator({'type': 'object'})
    assert _decode_batch(response, ['section_5'], validator, named_plan=plan, named_id_version=6)[
        'checks'][0]['planBindings'] == ['/steps/0/operation']
    assert _decode_batch(response, ['section_5'], validator, named_plan=plan, named_id_version=7)[
        'checks'][0]['planBindings'] == ['/steps/0/operation/action']
    operation['parameters'].append({'name': 'steps', 'value': 1000})
    assert _decode_batch(response, ['section_5'], validator, named_plan=plan, named_id_version=7)[
        'checks'][0]['planBindings'] == ['/steps/0/operation']
    assert json.loads(response['content']) == payload


def test_human_only_packet_accepts_more_evidence_without_widening_fact_packets():
    from services.deep_research import shared_experiment_review as review

    record, _, _ = ready()
    record[review.REFERENCE_MARKER] = 4
    human_ids = [row['checkId'] for row in targets(record) if row['kind'] == 'human_requirement']
    fact_ids = [row['checkId'] for row in targets(record) if row['kind'] == 'source_fact']

    def maximum(ids):
        schema = descriptor(record, ids)['schema']
        return schema['properties']['checks']['items']['properties']['evidenceBindings']['maxItems']

    assert human_ids and fact_ids and maximum(human_ids) == 8
    record[review.HUMAN_EVIDENCE_LIMIT_MARKER] = 1
    assert maximum(human_ids) == 12
    assert maximum(fact_ids) == maximum(human_ids + fact_ids) == 8


def test_versioned_metric_ids_preserve_the_original_review_response():
    from jsonschema import Draft202012Validator
    from services.deep_research.shared_experiment_review import _decode_batch

    plan = {'metrics': [{'id': 'fps'}, {'id': 'psnr', 'procedure': 'Measure held-out images.'}]}
    result = {'checks': [{'checkId': 'section_6', 'planBindings': ['/metrics/@psnr/procedure']}],
              'coherent': True, 'issues': []}
    reply = {'rawContent': json.dumps(result), 'finishReason': 'stop'}
    args = (reply, ['section_6'], Draft202012Validator({'type': 'object'}))
    assert _decode_batch(*args, named_plan=plan) == result
    decoded = _decode_batch(*args, named_plan=plan, named_id_version=3)
    assert decoded['checks'][0]['planBindings'] == ['/metrics/1/procedure']
    assert json.loads(reply['rawContent']) == result
    with pytest.raises(ValueError, match='unknown ID or lacks a field'):
        _decode_batch(*args, named_plan={'metrics': [{'id': 'not_psnr'}]}, named_id_version=3)


@pytest.mark.parametrize('pointer,expected', [
    ('/factors/@A/onOperation/action', '/factors/0/onOperation/action'),
    ('/budgets/@prep/stopRule', '/budgets/1/stopRule'),
    ('/groups/@00/levels', '/groups/0/levels'),
    ('/data/inputs/@images/preparation', '/data/inputs/0/preparation'),
])
def test_named_plan_collections_resolve_only_under_the_new_review_contract(pointer, expected):
    from jsonschema import Draft202012Validator
    from services.deep_research.shared_experiment_review import _decode_batch

    plan = {'factors': [{'id': 'A'}], 'budgets': [{'id': 'fit'}, {'id': 'prep'}],
            'groups': [{'id': '00'}], 'data': {'inputs': [{'id': 'images'}]}}
    payload = {'checks': [{'checkId': 'section_0', 'planBindings': [pointer]}], 'coherent': True, 'issues': []}
    args = ({'content': json.dumps(payload), 'finishReason': 'stop'}, ['section_0'],
            Draft202012Validator({'type': 'object'}))
    assert _decode_batch(*args, named_plan=plan, named_id_version=3) == payload
    assert _decode_batch(*args, named_plan=plan, named_id_version=4)['checks'][0]['planBindings'] == [expected]


@pytest.mark.parametrize('pointer,expected', [
    ('/steps/fit/operation/action', '/steps/1/operation/action'),
    ('/steps/0/operation/action', '/steps/0/operation/action'),
    ('/steps/unknown/operation/action', '/steps/unknown/operation/action'),
    ('/groups/00/levels', '/groups/00/levels'),
    ('/groups/@00/levels', '/groups/0/levels'),
])
def test_bare_review_ids_resolve_only_when_exact_and_not_numeric(pointer, expected):
    from jsonschema import Draft202012Validator
    from services.deep_research.shared_experiment_review import _decode_batch

    plan = {'steps': [{'id': 'setup'}, {'id': 'fit'}], 'groups': [{'id': '00'}]}
    answer = {'checks': [{'checkId': 'section_0', 'planBindings': [pointer]}], 'coherent': True, 'issues': []}
    args = ({'content': json.dumps(answer), 'finishReason': 'stop'}, ['section_0'],
            Draft202012Validator({'type': 'object'}))
    assert _decode_batch(*args, named_plan=plan, named_id_version=5)['checks'][0]['planBindings'] == [expected]


@pytest.mark.parametrize('token,index', [('00', '0'), ('10', '1'), ('01', '2'), ('11', '3'),
                                        ('1', '1'), ('99', '99')])
def test_factorial_group_ids_do_not_shadow_valid_indices(token, index):
    from jsonschema import Draft202012Validator
    from services.deep_research.shared_experiment_review import _decode_batch

    plan = {'groups': [{'id': key} for key in ('00', '10', '01', '11')]}
    payload = {'checks': [{'checkId': 'section_0', 'planBindings': [f'/groups/{token}/levels']}],
               'coherent': True, 'issues': []}
    response = {'content': json.dumps(payload), 'finishReason': 'stop'}
    decoded = _decode_batch(response, ['section_0'], Draft202012Validator({'type': 'object'}),
                            named_plan=plan, named_id_version=8)
    assert decoded['checks'][0]['planBindings'] == [f'/groups/{index}/levels']


from services.deep_research.contracts import BudgetExhaustedError, DeepResearchError, UnknownCallError, digest
from services.deep_research.shared_experiment_generation import prepare as generate
from services.deep_research.shared_experiment_review import targets, prepare, assess, descriptor, NODE, _pointer
from services.deep_research.shared_experiment_result import compile_candidate, validate_candidate
from test_deep_research_shared_experiment_generation import context, response as generation_response
from test_deep_research_shared_experiment_plan import proposal


def ready(value=None):
    r, data, aliases = context()
    def checkpoint(v): r['state']['sharedExperimentGeneration'] = deepcopy(v)
    generate(r,data,aliases,invoke=Mock(return_value=generation_response(value)),checkpoint=checkpoint)
    return r,data,aliases


def test_effect_review_keeps_lower_better_values_and_frozen_legacy_prompt():
    from services.deep_research.shared_experiment_plan import BRANCH_AND_EFFECT_MARKER, EXPLICIT_SEMANTICS_MARKER
    from services.deep_research import shared_experiment_review as review

    record, data, aliases = ready()
    record[EXPLICIT_SEMANTICS_MARKER] = 4
    record['state'].pop('sharedExperimentGeneration')
    generate(record, data, aliases, invoke=Mock(return_value=generation_response(None)),
             checkpoint=lambda state: record['state'].update(sharedExperimentGeneration=state))
    legacy = review.build(record, data, aliases)
    assert 'L=value for lower_better' not in legacy['request']['prompt']

    for contract in (1, 2):
        record[BRANCH_AND_EFFECT_MARKER] = contract
        record['state'].pop('sharedExperimentGeneration')
        generate(record, data, aliases, invoke=Mock(return_value=generation_response(None)),
                 checkpoint=lambda state: record['state'].update(sharedExperimentGeneration=state))
        current = review.build(record, data, aliases)
        assert 'L=-value for higher_better; L=value for lower_better' in current['request']['prompt']


def test_review_preserves_explicit_request_and_does_not_promote_research_leads():
    from services.deep_research.experiment_deliverable import ensure_experiment_deliverable
    from services.deep_research.shared_experiment_review import DELIVERABLE_SCOPE_MARKER

    record, _, _ = ready()
    question = 'Design a paired experiment and report the original paper’s test set size.'
    record['question'] = question
    plan = record['state']['plan']
    plan[0]['obligations'][0]['question'] = 'Find all intermediate split sizes and tuning settings.'
    record['state']['plan'] = ensure_experiment_deliverable(plan, question, ['owned'])
    old = [target for target in targets(record) if target['kind'] == 'human_requirement']
    assert any(target['obligationId'] == 'G1' for target in old)

    record[DELIVERABLE_SCOPE_MARKER] = 1
    checks = [target for target in targets(record) if target['kind'] == 'human_requirement']
    assert [target['criterionId'] for target in checks] == [
        'requested_scope', 'configuration', 'execution_analysis', 'limits',
    ]
    assert record['state']['plan'][0]['obligations'][0]['question'] == question

    # A bad support label or a damaged primary contract cannot waive a check.
    lead = record['state']['plan'][0]['obligations'][1]
    lead['requestExcerpt'] = 'Invented request scope for the historical split sizes.'
    assert any(target.get('obligationId') == 'G1' for target in targets(record))
    lead['requestExcerpt'] = question
    record['state']['plan'][0]['obligations'][0]['completionCriteria'].pop()
    assert any(target.get('obligationId') == 'G1' for target in targets(record))


@pytest.mark.parametrize('packet_version', [1, 2, 3, 4])
def test_scoped_review_stops_before_sending_if_a_later_packet_cannot_fit(monkeypatch, packet_version):
    from services.deep_research import shared_experiment_review as review

    record, data, aliases = ready()
    record[review.SCOPED_PACKET_MARKER] = packet_version
    record['budget'] = {'maxTokens': 100000, 'tokens': 67740}
    batches = [
        {'inputBytes': size, 'request': {'extra': {'max_tokens': 4096}}}
        for size in (14845, 31913, 31746)
    ]
    built = {'inputBytes': 31913, 'hardIssues': [], 'targets': [], 'batches': batches}
    monkeypatch.setattr(review, 'build', lambda *args, **kwargs: built)
    invoke, checkpoint = Mock(), Mock()

    with pytest.raises(BudgetExhaustedError) as caught:
        prepare(record, data, aliases, invoke=invoke, checkpoint=checkpoint)
    assert caught.value.details == {'kind': 'tokens', 'limit': 100000, 'used': 104773}
    saved = checkpoint.call_args.args[0]
    assert saved['status'] == 'not_started_budget'
    assert saved['budgetStop'] == {
        'batchIndex': 1, 'limit': 100000, 'spent': 67740, 'reservation': 37033,
    }
    assert review._initial_batch_budget_stop(record, built, can_count_input=True) is None
    record['state'][review.review_slot(record)] = saved
    checkpoint.reset_mock()
    with pytest.raises(BudgetExhaustedError):
        prepare(record, data, aliases, invoke=invoke, checkpoint=checkpoint)
    invoke.assert_not_called()
    checkpoint.assert_not_called()

    record['budget']['tokens'] = 62967
    assert review._initial_batch_budget_stop(record, built) is None


def test_scoped_review_checks_calls_in_both_pools_before_first_packet(monkeypatch):
    from services.deep_research import shared_experiment_review as review

    record, data, aliases = ready()
    record[review.SCOPED_PACKET_MARKER] = 1
    record['budget'] = {'maxModelCalls': 12, 'modelCalls': 5, 'reservedModelCalls': 5,
                        'maxTokens': 100000, 'tokens': 20000}
    batches = [
        {'inputBytes': size, 'request': {'extra': {'max_tokens': 4096}}}
        for size in (14845, 31913, 31746)
    ]
    built = {'inputBytes': 31913, 'hardIssues': [], 'targets': [], 'batches': batches}
    monkeypatch.setattr(review, 'build', lambda *args, **kwargs: built)
    invoke, checkpoint = Mock(), Mock()

    with pytest.raises(BudgetExhaustedError) as caught:
        prepare(record, data, aliases, invoke=invoke, checkpoint=checkpoint)
    assert caught.value.details == {'kind': 'modelCalls', 'limit': 12, 'used': 13}
    assert review._initial_batch_budget_stop(record, built, can_count_input=True)['kind'] == 'modelCalls'
    assert checkpoint.call_args.args[0]['status'] == 'not_started_budget'
    invoke.assert_not_called()

    record['budget']['maxModelCalls'] = 13
    assert review._initial_batch_budget_stop(record, built) is None


@pytest.mark.parametrize('change', [
    None, 'design_issue', 'fact_issue', 'fact', 'context', 'response', 'evidence_scope',
    'valid_prefix', 'incoherent_prefix', 'tampered_prefix', 'legacy_prefix',
])
def test_revision_reuses_only_the_original_checked_fact_packet(monkeypatch, change):
    from services.deep_research import shared_experiment_review as review

    record, data, aliases = ready()
    original = record['state']['sharedExperimentGeneration']
    bound = deepcopy(original['boundProposal'])
    binding = original['bindingDigest']
    expected = [target for target in targets(record) if target['kind'] == 'source_fact']
    ids = [target['checkId'] for target in expected]
    assert ids == ['fact_0']
    response = reply({'checks': [{'checkId': ids[0], 'status': 'passed',
        'planBindings': ['/sourceFacts/0/text'], 'evidenceBindings': [{'evidenceId': 'E1', 'field': 'quote'}],
        'reason': 'Checked against the cited source.'}], 'coherent': True, 'issues': []})
    if change in ('design_issue', 'fact_issue', 'incoherent_prefix'):
        content = json.loads(response['content'])
        content.update(coherent=False, issues=[{'reason': 'Prior issue', 'planBindings': [
            '/sourceFacts/0/text' if change == 'fact_issue' else '/data/trainingSplit']}])
        response = reply(content)
    prior_batch = {'checkIds': ids, 'suppliedEvidenceAliases': ['E1']}
    original_responses = [response]
    record['state'].update(sharedExperimentRevision={}, sharedExperimentReview={
        'status': 'checked', 'generationBindingDigest': binding, 'batches': [prior_batch],
        'response': original_responses, 'responseDigest': digest(original_responses),
        'assessment': {'valid': True, 'generationBindingDigest': binding,
                       'reviewDigest': digest({'generation': binding, 'response': original_responses})},
    })
    record[review.SCOPED_PACKET_MARKER] = 3
    record[review.REFERENCE_MARKER] = 3
    record[review.COMPACT_REVIEW_MARKER] = 2
    monkeypatch.setattr(review, '_generation', lambda _: original)
    if change and change.endswith('_prefix'):
        record[review.SCOPED_PACKET_MARKER] = 6 if change == 'legacy_prefix' else 7
        responses = [response, reply({})]
        record['state']['sharedExperimentReview'].update(
            status='invalid_response', stoppedAfterInvalidBatch=1, assessment={'valid': False},
            batches=[prior_batch, {'checkIds': ['section_0']}], response=deepcopy(responses),
            responseDigest=digest(responses), batchResponses=deepcopy(responses), batchResponsesDigest=digest(responses),
        )
        if change == 'tampered_prefix':
            record['state']['sharedExperimentReview']['batchResponses'][0]['content'] += ' '
    current = deepcopy(prior_batch)
    if change == 'fact':
        bound['proposal']['sourceFacts'][0]['text'] += ' A new detail.'
    elif change == 'context':
        bound['contextDigest'] = 'changed'
    elif change == 'response':
        response['content'] += ' '
    elif change == 'evidence_scope':
        current['suppliedEvidenceAliases'] = []
    replayed = review._reviewed_fact_batch(record, [current], bound, data, aliases)
    if change in (None, 'design_issue', 'valid_prefix'):
        assert replayed['reusedFactSourceDigest'] == digest(response)
        assert json.loads(replayed['reusedFactBatch']['content']) == {
            'checks': json.loads(response['content'])['checks'], 'coherent': True, 'issues': []}
    else:
        assert replayed == {}


def test_preparation_clock_review_includes_nested_fits_and_excludes_later_steps():
    from services.deep_research.shared_experiment_review import _preparation_clock_guidance

    proposal = {
        'budgets': [{'id': 'wall', 'allocation': 'shared_preparation_total'}],
        'steps': [
            {'id': 'assets', 'kind': 'prepare', 'budgetId': 'wall'},
            {'id': 'fit_a', 'kind': 'fit', 'budgetId': 'a_budget'},
            {'id': 'fit_b', 'kind': 'fit', 'budgetId': 'b_budget'},
            {'id': 'seal', 'kind': 'prepare', 'budgetId': 'wall'},
            {'id': 'clone', 'kind': 'clone', 'budgetId': None},
            {'id': 'outside', 'kind': 'fit', 'budgetId': 'outside_budget'},
        ],
    }
    text = _preparation_clock_guidance(proposal)
    assert 'from assets through seal, including fits fit_a, fit_b' in text
    assert 'outside' not in text
    assert 'Check the declared stop rule' in text
    assert 'aborts any covered step' not in text
    current = _preparation_clock_guidance(proposal, check_deadline=True)
    assert 'the final step seal' in current
    assert 'committed before expiry' in current
    assert 'outside' not in current


def test_revision_budget_counts_only_pending_packets():
    from services.deep_research import shared_experiment_review as review

    record = {review.SCOPED_PACKET_MARKER: 3, 'budget': {
        'maxModelCalls': 18, 'modelCalls': 12, 'reservedModelCalls': 4,
        'maxTokens': 100000, 'tokens': 70000}}
    batches = [{'inputBytes': size, 'request': {'extra': {'max_tokens': 4096}}}
               for size in (26000, 15000, 16000)]
    assert review._initial_batch_budget_stop(record, {'batches': batches})['reservation'] == 3
    assert review._initial_batch_budget_stop(record, {'batches': batches, 'reusedFactBatch': {}}) is None


def test_revision_review_sends_only_open_packets_and_reloads_same_response(monkeypatch):
    from services.deep_research import shared_experiment_review as review

    record, data, aliases = ready()
    record[review.SCOPED_PACKET_MARKER] = 3
    reused, design = reply({'check': 'fact fixture'}), reply({'check': 'design fixture'})
    batches = [{'inputBytes': 100, 'checkIds': [check], 'request': {'prompt': prompt, 'extra': {'max_tokens': 100}}}
               for check, prompt in [('fact_0', 'reused'), ('section_0', 'design')]]
    built = {'request': batches[0]['request'], 'inputBytes': 100, 'hardIssues': [],
             'targets': [], 'batches': batches, 'reusedFactBatch': reused}
    monkeypatch.setattr(review, 'build', lambda *args, **kwargs: built)
    assessment = Mock(return_value={'valid': True, 'complete': False, 'scientificApproval': False})
    monkeypatch.setattr(review, 'assess', assessment)
    invoke = Mock(return_value=design)

    def checkpoint(saved):
        record['state'][review.review_slot(record)] = deepcopy(saved)

    settled = prepare(record, data, aliases, invoke=invoke, checkpoint=checkpoint)
    assert invoke.call_count == 1 and invoke.call_args.args[:2] == (NODE, 'design')
    assert settled['response'] == [reused, design]
    assert assessment.call_args.args[-1] == [reused, design]
    assert prepare(record, data, aliases, invoke=invoke, checkpoint=checkpoint) == settled
    assert invoke.call_count == 1


def test_later_review_packet_budget_stop_preserves_settled_prefix(monkeypatch):
    from services.deep_research import shared_experiment_review as review
    from services.deep_research.contracts import BudgetExhaustedError

    record, data, aliases = ready()
    record[review.SCOPED_PACKET_MARKER] = 3
    batches = [{'inputBytes': 100, 'checkIds': [check],
                'request': {'prompt': check, 'extra': {'max_tokens': 100}}}
               for check in ('section_0', 'section_1')]
    built = {'request': batches[0]['request'], 'inputBytes': 100, 'hardIssues': [],
             'targets': [], 'batches': batches}
    monkeypatch.setattr(review, 'build', lambda *args, **kwargs: built)
    settled = reply({'check': 'settled fixture'})
    invoke = Mock(side_effect=[settled, BudgetExhaustedError('tokens', 100000, 103084)])
    slot = review.review_slot(record)

    def checkpoint(saved):
        record['state'][slot] = deepcopy(saved)

    for expected_calls in (2, 2):
        with pytest.raises(BudgetExhaustedError) as error:
            prepare(record, data, aliases, invoke=invoke, checkpoint=checkpoint)
        assert error.value.details == {'kind': 'tokens', 'limit': 100000, 'used': 103084}
        assert invoke.call_count == expected_calls
    saved = record['state'][slot]
    assert saved['status'] == 'stopped_budget'
    assert review._settled_review_prefix(saved) == ((batches[0], settled),)
    saved['batchResponses'][0]['content'] += ' '
    assert review._settled_review_prefix(saved) == ()


@pytest.mark.parametrize(('check_key', 'instruction'), [
    ('factChecks', '[checkId,factId,textPointer,optionalContextHints]'),
    ('sectionChecks', '[checkId,criterion,planPathPrefixes]'),
    ('humanChecks', '[checkId,obligationId,criterionId]'),
])
def test_scoped_packet_policy_explains_its_check_shape(check_key, instruction):
    from services.deep_research import shared_experiment_review as review

    packet = {key: [] for key in review.SCOPED_PACKET_CHECKS}
    packet[check_key] = [['example']]
    policy = review._scoped_packet_policy({review.SCOPED_PACKET_MARKER: 2}, packet)
    assert instruction in policy and policy.endswith('\nInput:\n')
    assert 'zero-based indices' in policy
    assert review._scoped_packet_policy({review.SCOPED_PACKET_MARKER: 1}, packet) == review.SCOPED_PACKET_INSTRUCTIONS


def verdict(r, data):
    p = r['state']['sharedExperimentGeneration']['boundProposal']['proposal']
    paths = {'attribution':'/sourceFacts/0/text', 'data':'/data/trainingSplit',
             'initialization':'/states/1/representation', 'interventions':'/factors/0/onOperation/action',
             'pairing_timeline':'/pairing/identityChecks', 'budgets':'/budgets/0/stopRule',
             'measurement':'/metrics/0/procedure', 'analysis':'/analysis/decisionRule',
             'human_requirement':'/hypothesis'}
    checks = []
    for target in targets(r):
        path = target['pathPrefixes'][0] if target['kind']=='source_fact' else paths[target['kind']]
        text = _pointer(p,path)
        checks.append({'checkId':target['checkId'],'status':'passed',
            'planBindings':[{'path':path,'text':text}],
            'evidenceBindings':[{'evidenceId':'E1','field':'quote','text':data['evidence'][0]['quote']}]
                if target['kind'] in ('source_fact','attribution') else [], 'reason':'人工接口夹具，不能计入真实科学验收。'})
    return {'checks':checks,'coherent':True,'issues':[]}


def reply(v): return {'content':json.dumps(v,ensure_ascii=False),'finishReason':'stop'}


def test_resource_review_window_keeps_frozen_premises_and_bound_feedback_evidence():
    from services.deep_research.shared_experiment_review_input import fit_accounted_evidence

    aliases = {'E1':'a', 'E2':'b', 'E3':'c', 'E4':'d'}
    allocation = {'requiredEvidenceIds':['b'], 'suppliedEvidenceIds':list(aliases.values()),
                  'allFrozenPremiseBundlesRetained':True}
    record = {'state':{'sharedExperimentMaterialAllocation':allocation}}
    data = {'evidence':[{'evidenceId':alias,'tableDataRef':alias} for alias in aliases],
            'tables':{alias:{'id':alias} for alias in aliases}, 'question':'Frozen request'}
    proposal = {'sourceFacts':[{'evidenceRefs':['E3']}], 'steps':[{'id':'original'}]}
    def measure(view):
        return view, len(view['evidence'])*10

    view, size, supplied = fit_accounted_evidence(record, data, aliases, proposal, measure, 30, feedback_refs=['E4'])
    assert supplied == ['E2','E3','E4'] and size == 30
    assert set(view['tables']) == set(supplied) and view['question'] == 'Frozen request'
    assert len(data['evidence']) == 4
    _, size, supplied = fit_accounted_evidence(record, data, aliases, proposal, measure, 20, feedback_refs=['E4'])
    assert supplied == ['E2','E3','E4'] and size == 30  # Explicit capacity rejection preserves all required evidence.
    allocation['allFrozenPremiseBundlesRetained'] = False
    _, size, supplied = fit_accounted_evidence(record, data, aliases, proposal, measure, 30)
    assert supplied == list(aliases) and size == 40


def test_partition_covers_each_check_with_original_support_and_keeps_full_proposal():
    from services.deep_research.shared_experiment_review_input import partition_review

    aliases = {'E1': 'a', 'E2': 'b', 'E3': 'c', 'E4': 'd'}
    allocation = {'requiredEvidenceIds': ['d'], 'suppliedEvidenceIds': list(aliases.values()),
                  'allFrozenPremiseBundlesRetained': True}
    record = {'state': {'sharedExperimentMaterialAllocation': allocation}}
    proposal = {'sourceFacts': [{'evidenceRefs': ['E1', 'E2']}], 'steps': [{'id': 'step'}]}
    data = {
        'question': 'Frozen request', 'proposal': proposal, 'requirements': [{'obligationId': 'o'}],
        'evidence': [{'evidenceId': alias, 'tableDataRef': alias} for alias in aliases],
        'tables': {alias: {'id': alias} for alias in aliases},
        'factChecks': [['fact', 'F']], 'sectionChecks': [['section', 'criterion', ['/steps']]],
        'humanChecks': [['user', 'o', 'whole']],
    }
    def measure(view):
        return view, len(view['evidence']) * 10

    facts, plan = partition_review(record, data, aliases, proposal, measure, 20)
    assert facts['checkIds'] == ['fact'] and facts['suppliedEvidenceAliases'] == ['E1', 'E2']
    assert plan['checkIds'] == ['section', 'user'] and 'E4' in plan['suppliedEvidenceAliases']
    assert all(part['request']['proposal'] == proposal and part['inputBytes'] <= 20 for part in (facts, plan))
    assert all(set(part['request']['tables']) == set(part['suppliedEvidenceAliases']) for part in (facts, plan))
    assert plan['request']['requirements'] == data['requirements']
    assert partition_review(record, data, aliases, proposal, measure, 10) == []


def test_output_bounded_review_partitions_even_when_input_fits():
    from services.deep_research.shared_experiment_review_input import partition_bounded_review

    aliases = {'E1': 'a', 'E2': 'b'}
    record = {'state': {'sharedExperimentMaterialAllocation': {
        'requiredEvidenceIds': ['b'], 'suppliedEvidenceIds': list(aliases.values()),
        'allFrozenPremiseBundlesRetained': True}}}
    proposal = {'sourceFacts': [{'id': 'F1', 'evidenceRefs': ['E1']}],
                'steps': [{'id': 'step'}]}
    data = {'proposal': proposal, 'requirements': [{'obligationId': 'o'}],
            'evidence': [{'evidenceId': alias} for alias in aliases], 'tables': {},
            'factChecks': [['fact', 'F1']], 'sectionChecks': [['section', 'criterion', ['/steps']]],
            'humanChecks': [[f'user_{i}', 'o', f'criterion_{i}'] for i in range(5)]}
    def measure(view):
        return view, len(view['evidence']) * 10

    parts = partition_bounded_review(record, data, aliases, proposal, measure, 24, 3)
    assert [part['checkIds'] for part in parts] == [
        ['fact'], ['section'], ['user_0', 'user_1', 'user_2'], ['user_3', 'user_4']]
    assert parts[0]['suppliedEvidenceAliases'] == ['E1']
    assert all(part['request']['proposal'] == proposal for part in parts)
    scoped = partition_bounded_review(record, data, aliases, proposal, measure, 24, 3, scoped=True)
    assert [part['checkIds'] for part in scoped] == [part['checkIds'] for part in parts]
    assert scoped[0]['request']['proposal'] == {'sourceFacts': proposal['sourceFacts']}
    assert scoped[1]['request']['requirements'] == []
    assert all(part['request']['proposal'] == proposal for part in scoped[1:])
    assert all(part['suppliedEvidenceAliases'] == ['E1', 'E2'] for part in parts[1:])
    assert all(part['request']['requirements'] == data['requirements'] for part in parts[1:])
    fact_only = partition_bounded_review(record, data, aliases, proposal, measure, 24, 3, scope_fact_packet=True)
    assert fact_only[0] == scoped[0]
    assert fact_only[1:] == parts[1:]

    def measured_with_checks(view):
        return view, len(view['evidence']) * 10 + len(view['humanChecks']) * 3

    assert partition_bounded_review(record, data, aliases, proposal, measured_with_checks, 26, 3) == []
    adaptive = partition_bounded_review(record, data, aliases, proposal, measured_with_checks, 26, 3,
                                       scoped=True, fit_check_count=True)
    assert [part['checkIds'] for part in adaptive] == [
        ['fact'], ['section'], ['user_0', 'user_1'], ['user_2', 'user_3'], ['user_4']]
    assert all(part['request']['proposal'] == proposal and part['suppliedEvidenceAliases'] == ['E1', 'E2']
               for part in adaptive[1:])
    assert all(part['inputBytes'] <= 26 for part in adaptive)
    assert partition_bounded_review(record, data, aliases, proposal, measured_with_checks, 22, 3,
                                   scoped=True, fit_check_count=True) == []


def test_packing_combines_a_user_check_without_duplicating_the_full_design():
    from services.deep_research.shared_experiment_review_input import partition_bounded_review

    aliases = {'E1': 'citation', 'E2': 'frozen_premise', 'E3': 'background'}
    record = {'state': {'sharedExperimentMaterialAllocation': {
        'requiredEvidenceIds': ['frozen_premise'], 'suppliedEvidenceIds': list(aliases.values()),
        'allFrozenPremiseBundlesRetained': True}}}
    proposal = {'sourceFacts': [{'id': 'F1', 'evidenceRefs': ['E1']}], 'steps': [{'id': 'fit'}]}
    criteria = [{'criterionId': name, 'requirement': f'Check {name}.'} for name in ('split', 'budget')]
    data = {'proposal': proposal, 'requirements': [{'obligationId': 'o', 'completionCriteria': criteria}],
            'evidence': [{'evidenceId': alias, 'tableDataRef': alias} for alias in aliases],
            'tables': {alias: {'source': alias} for alias in aliases},
            'factChecks': [['fact', 'F1']], 'sectionChecks': [['section', 'criterion', ['/steps']]],
            'humanChecks': [['human_split', 'o', 'split'], ['human_budget', 'o', 'budget']]}

    def measure(view):
        return view, len(view['evidence']) * 10 + len(view['humanChecks']) * 6

    without_packing = partition_bounded_review(record, data, aliases, proposal, measure, 30, 3,
                                               scoped=True, fit_check_count=True)
    packed = partition_bounded_review(record, data, aliases, proposal, measure, 30, 3,
                                      scoped=True, fit_check_count=True, pack_design_checks=True)
    assert len(without_packing) == 4
    assert [part['checkIds'] for part in packed] == [['fact'], ['section', 'human_split'], ['human_budget']]
    assert packed[0] == without_packing[0]
    for part, criterion in zip(packed[1:], criteria, strict=True):
        assert part['request']['proposal'] == proposal
        assert part['request']['requirements'] == [{'obligationId': 'o', 'completionCriteria': [criterion]}]
        assert part['suppliedEvidenceAliases'] == ['E1', 'E2']
        assert part['request']['evidence'] == data['evidence'][:2]
        assert part['request']['tables'] == {key: data['tables'][key] for key in ('E1', 'E2')}
        assert part['inputBytes'] <= 30


def test_revised_design_packets_can_omit_optional_evidence_without_losing_scope():
    from services.deep_research.shared_experiment_review_input import partition_bounded_review

    aliases = {'E1': 'citation', 'E2': 'frozen_premise', 'E3': 'background'}
    allocation = {'requiredEvidenceIds': ['frozen_premise'], 'suppliedEvidenceIds': list(aliases.values()),
                  'allFrozenPremiseBundlesRetained': True}
    record = {'state': {'sharedExperimentMaterialAllocation': allocation}}
    proposal = {'sourceFacts': [{'id': 'F1', 'evidenceRefs': ['E1']}],
                'steps': [{'id': 'fit', 'action': 'Keep the training split fixed.'}]}
    criterion = {'criterionId': 'criterion', 'requirement': 'Define the split.'}
    data = {'proposal': proposal, 'requirements': [{'obligationId': 'o', 'completionCriteria': [criterion]}],
            'evidence': [{'evidenceId': alias, 'tableDataRef': alias} for alias in aliases],
            'tables': {alias: {'source': alias} for alias in aliases},
            'factChecks': [['fact', 'F1']], 'sectionChecks': [['section', 'criterion', ['/steps']]],
            'humanChecks': [['human', 'o', 'criterion']]}

    def measure(view):
        return view, len(view['evidence']) * 10

    def build(policy):
        return partition_bounded_review(record, data, aliases, proposal, measure, 40, 3, scoped=True,
                                        required_design_evidence_only=policy)

    complete = build(False)
    reduced = build(True)
    assert reduced[0] == complete[0]
    for old, new in zip(complete[1:], reduced[1:], strict=True):
        assert new['checkIds'] == old['checkIds']
        assert new['request']['proposal'] == proposal
        assert new['request']['requirements'] == old['request']['requirements']
        assert new['suppliedEvidenceAliases'] == ['E1', 'E2']
        assert new['request']['evidence'] == data['evidence'][:2]
        assert set(new['request']['tables']) == {'E1', 'E2'}

    allocation['allFrozenPremiseBundlesRetained'] = False
    assert build(True) == complete


def test_numeric_source_context_requires_contiguous_frozen_fulltext():
    from services.deep_research.shared_experiment_review import _visible_numeric_context
    from services.deep_research.verification import precheck_claims

    before = 'The benchmark uses 13 scenes. '
    quote = 'The sensors recorded RGB images.'
    row = {'evidenceId': 'original', 'quote': quote, 'sourceContext': before + quote,
           'accessLevel': 'fulltext', 'verification': {'literal': 'passed'}}
    source = {'evidenceId': 'E1', 'quote': quote, 'accessLevel': 'fulltext',
              'sourceContext': {'before': before, 'after': ''}}
    claim = {'claimId': 'fact', 'kind': 'reported', 'text': 'The benchmark uses 13 scenes.',
             'evidenceRefs': ['original'], 'detailLevel': 'fulltext'}
    context = _visible_numeric_context({'evidence': [source]}, {'original': row}, {'E1': 'original'})
    assert precheck_claims([claim], [row])['rejected'][0]['reason'] == 'numeric_mismatch'
    assert precheck_claims([claim], [row], numeric_context={'original': list(context['original'].values())})['candidates']
    source['sourceContext']['before'] = 'Unrelated 13.'
    assert _visible_numeric_context({'evidence': [source]}, {'original': row}, {'E1': 'original'}) == {}


def test_gaussian_replacement_count_uses_only_explicit_cited_context():
    from services.deep_research.verification import precheck_claims

    passage = 'We replace such Gaussians\nby two new ones, and divide their scale by a factor of 1.6.'
    row = {'evidenceId':'source','quote':'Positions are sampled from the original Gaussian.',
           'accessLevel':'fulltext','verification':{'literal':'passed'}}
    claim = {'claimId':'fact','kind':'reported','text':'论文用2个新高斯替换原高斯，尺度除以1.6。',
             'evidenceRefs':['source'],'detailLevel':'fulltext'}
    options = {'numeric_context': {'source': [passage]}}
    assert precheck_claims([claim], [row], quantity_spelling_version=17, **options)['rejected']
    assert precheck_claims([claim], [row], quantity_spelling_version=18, **options)['candidates']
    assert precheck_claims([claim], [row], quantity_spelling_version=18)['rejected']
    for text in ('We replace such Gaussians by three new ones, with a scale factor of 1.6.',
                 'We inspect Gaussians and two new ones, with a scale factor of 1.6.'):
        assert precheck_claims([claim], [row], quantity_spelling_version=18,
                               numeric_context={'source': [text]})['rejected']


def test_context_hints_point_only_to_the_verified_field_owning_the_figure_number():
    from services.deep_research import shared_experiment_review as review
    from services.deep_research.selection import surrounding_context

    record, data, aliases = ready()
    record[review.FACT_CONTEXT_MARKER] = 3
    fact = record['state']['sharedExperimentGeneration']['boundProposal']['proposal']['sourceFacts'][0]
    local = record['state']['evidence'][0]
    visible = data['evidence'][0]
    local['sourceContext'] = 'Figure 5. ' + local['quote']
    visible['sourceContext'] = surrounding_context(local)
    assert review._fact_context_hints(record, aliases, data, [fact]) == {}

    # The bound proposal is immutable in production. Rebuild the test fixture
    # with a claim carrying the figure number before checking the hint.
    altered = proposal()
    altered['sourceFacts'][0]['text'] = 'Figure 5 reports the public source statement.'
    record, data, aliases = ready(altered)
    record[review.FACT_CONTEXT_MARKER] = 3
    local = record['state']['evidence'][0]
    local['sourceContext'] = 'Figure 5. ' + local['quote']
    data['evidence'][0]['sourceContext'] = surrounding_context(local)
    assert review._fact_context_hints(record, aliases, data, altered['sourceFacts']) == {
        'F1': [{'evidenceId':'E1','field':'before'}]}
    data['evidence'][0]['sourceContext']['before'] = 'Unverified Figure 5.'
    assert review._fact_context_hints(record, aliases, data, altered['sourceFacts']) == {}


def check(r,data,aliases,v=None):
    sent = Mock(return_value=reply(verdict(r,data) if v is None else v))
    states = []
    def checkpoint(value):
        r['state']['sharedExperimentReview'] = deepcopy(value); states.append(deepcopy(value))
    result = prepare(r,data,aliases,invoke=sent,checkpoint=checkpoint)
    return result,sent,states,checkpoint


def test_complete_review_covers_every_fact_section_and_frozen_criterion_then_reuses_receipt():
    r,data,aliases = ready(); before=deepcopy(r['state']['sharedExperimentGeneration'])
    result,sent,states,checkpoint = check(r,data,aliases)
    assert [s['status'] for s in states] == ['pending','response_received','checked']
    assert result['assessment']['valid'] and result['assessment']['complete']
    assert len(result['assessment']['verdict']['checks']) == len(targets(r))
    assert prepare(r,data,aliases,invoke=sent,checkpoint=checkpoint) == result
    assert sent.call_count == 1 and r['state']['sharedExperimentGeneration'] == before
    assert not r['state'].get('reportBody') and not r.get('publication')


@pytest.mark.parametrize('fault', [None, 'object_pointer', 'unknown_pointer', 'foreign_source',
                                 'empty_context', 'wrong_section', 'missing_check'])
def test_review_references_resolve_only_owned_scalar_fields(fault):
    from services.deep_research.shared_experiment_review import REFERENCE_MARKER

    record, data, aliases = ready()
    record[REFERENCE_MARKER] = 1
    body = verdict(record, data)
    for row in body['checks']:
        row['planBindings'] = [binding['path'] for binding in row['planBindings']]
        row['evidenceBindings'] = [{k: v for k, v in binding.items() if k != 'text'}
                                   for binding in row['evidenceBindings']]
    first = body['checks'][0]
    if fault == 'object_pointer':
        first['planBindings'] = ['/data']
    elif fault == 'unknown_pointer':
        first['planBindings'] = ['/missing']
    elif fault == 'foreign_source':
        first['evidenceBindings'][0]['evidenceId'] = 'E2'
    elif fault == 'empty_context':
        first['evidenceBindings'][0]['field'] = 'before'
    elif fault == 'wrong_section':
        first['planBindings'] = ['/hypothesis']
    elif fault == 'missing_check':
        body['checks'].pop()
    result = assess(record, data, aliases, reply(body))
    assert result['valid'] is (fault is None)
    if fault is None:
        assert result['verdict'] == body and result['complete']
        record.pop(REFERENCE_MARKER)
        assert not assess(record, data, aliases, reply(body))['valid']


def test_truncated_review_batch_stops_later_sends_and_restores_from_checkpoint(monkeypatch):
    from services.deep_research import shared_experiment_review as review

    record, data, aliases = ready()
    record[review.COMPACT_REVIEW_MARKER] = 2
    record[review.STOP_INVALID_BATCH_MARKER] = 1
    checks = verdict(record, data)['checks'][:3]
    batches = [{'checkIds': [check['checkId']], 'request': {'prompt': f'batch {i}', 'extra': {}}}
               for i, check in enumerate(checks)]
    monkeypatch.setattr(review, 'build', lambda *args, **kwargs: {
        'batches': batches, 'inputBytes': 100, 'hardIssues': [], 'targets': targets(record),
        review.STOP_INVALID_BATCH_MARKER: 1})
    first = reply({'checks': [checks[0]], 'coherent': True, 'issues': []})
    truncated = {'content': '', 'finishReason': 'length'}
    invoke = Mock(side_effect=[first, truncated])
    checkpoints = []
    def checkpoint(value):
        record['state']['sharedExperimentReview'] = deepcopy(value)
        checkpoints.append(deepcopy(value))

    result = prepare(record, data, aliases, invoke=invoke, checkpoint=checkpoint)
    assert invoke.call_count == 2
    assert result['batchResponses'] == [first, truncated]
    assert result['stoppedAfterInvalidBatch'] == 1
    assert result['status'] == 'invalid_response' and not result['assessment']['scientificApproval']
    record['state']['sharedExperimentReview'] = next(
        value for value in checkpoints if value['status'] == 'pending' and value.get('stoppedAfterInvalidBatch') == 1)
    assert prepare(record, data, aliases, invoke=invoke, checkpoint=checkpoint) == result
    assert invoke.call_count == 2


@pytest.mark.parametrize('version', [1, 2])
def test_reference_review_scope_reaches_the_provider_without_private_options(version):
    from jsonschema import Draft202012Validator
    from llm.responses_transport import payload
    from services.deep_research.planning_transport import options_for_record
    from services.deep_research.shared_experiment_review import CHECK_IDS_OPTION, REFERENCE_MARKER

    record, data, _ = ready()
    record[REFERENCE_MARKER] = version
    checks = verdict(record, data)['checks']
    selected = [checks[0]['checkId']]
    options = options_for_record(record, NODE, {CHECK_IDS_OPTION: selected, 'max_tokens': 4096})
    wire = payload([{'role': 'user', 'content': 'fixture'}], options, model='fixture', temperature=0)
    schema = wire['text']['format']['schema']
    assert CHECK_IDS_OPTION not in wire
    row = {**checks[0], 'planBindings': [], 'evidenceBindings': []}
    body = {'checks': [row], 'coherent': True, 'issues': []}
    validator = Draft202012Validator(schema)
    assert validator.is_valid(body)
    assert not validator.is_valid({**body, 'checks': [{**row, 'checkId': checks[1]['checkId']}]})
    assert not validator.is_valid({**body, 'checks': [row, row]})
    with pytest.raises(ValueError):
        options_for_record(record, NODE, {CHECK_IDS_OPTION: selected * 2})


def test_fact_review_wire_schema_limits_each_check_to_its_own_reference_and_text():
    from jsonschema import Draft202012Validator
    from llm.responses_transport import payload
    from services.deep_research.planning_transport import options_for_record
    from services.deep_research.shared_experiment_review import (
        CHECK_IDS_OPTION, FACT_CONTEXT_MARKER, REFERENCE_MARKER,
    )

    record, _, _ = ready()
    record.update({REFERENCE_MARKER: 2, FACT_CONTEXT_MARKER: 4})
    options = options_for_record(record, NODE, {CHECK_IDS_OPTION: ['fact_0'], 'max_tokens': 4096})
    wire = payload([{'role':'user','content':'fixture'}], options, model='fixture', temperature=0)
    assert wire['text']['format']['name'] == 'shared_experiment_review_bound_facts_v1'
    validator = Draft202012Validator(wire['text']['format']['schema'])
    row = {'checkId':'fact_0','status':'passed','planBindings':['/sourceFacts/0/text'],
           'evidenceBindings':[{'evidenceId':'E1','field':'before'}],'reason':'Fixture only'}
    def accept(check):
        return validator.is_valid({'checks':[check],'coherent':True,'issues':[]})
    assert accept(row)
    assert not accept({**row,'evidenceBindings':[{'evidenceId':'E2','field':'quote'}]})
    assert not accept({**row,'planBindings':['/sourceFacts/1/text']})


def test_reference_review_allows_bounded_multi_section_bindings_for_a_human_check():
    from jsonschema import Draft202012Validator
    from services.deep_research.shared_experiment_review import REFERENCE_MARKER

    record, _, _ = ready()
    target = next(t for t in targets(record) if t['kind'] == 'human_requirement')
    row = {'checkId':target['checkId'],'status':'passed','planBindings':[f'/steps/{i}/operation/action' for i in range(11)],
           'evidenceBindings':[],'reason':'Fixture for transport capacity only'}
    answer = {'checks':[row],'coherent':True,'issues':[]}
    record[REFERENCE_MARKER] = 2
    assert not Draft202012Validator(descriptor(record, [target['checkId']])['schema']).is_valid(answer)
    record[REFERENCE_MARKER] = 3
    validator = Draft202012Validator(descriptor(record, [target['checkId']])['schema'])
    assert validator.is_valid(answer)
    row['planBindings'].extend(f'/metrics/{i}/procedure' for i in range(6))
    assert not validator.is_valid(answer)


def test_reference_review_expands_only_a_complete_contrast_weight_vector():
    from services.deep_research.shared_experiment_review import _resolved_plan_bindings

    value = proposal()
    path = '/analysis/contrasts/0/weights'
    with pytest.raises(ValueError, match='scalar'):
        _resolved_plan_bindings([path], value, False)
    assert _resolved_plan_bindings([path], value, True) == [
        {'path':f'{path}/{index}', 'text':json.dumps(weight)}
        for index,weight in enumerate(value['analysis']['contrasts'][0]['weights'])
    ]
    with pytest.raises(ValueError, match='scalar'):
        _resolved_plan_bindings(['/groups'], value, True)


def test_group_review_binding_expands_only_the_two_declared_binary_levels():
    from services.deep_research.shared_experiment_review import _resolved_plan_bindings

    value = {'factors': [{'id': 'A'}, {'id': 'B'}],
             'groups': [{'id': '10', 'levels': {'A': 1, 'B': 0}}]}
    path = '/groups/0/levels'
    with pytest.raises(ValueError, match='scalar'):
        _resolved_plan_bindings([path], value, True)
    assert _resolved_plan_bindings([path], value, True, group_levels=True) == [
        {'path': f'{path}/A', 'text': '1'},
        {'path': f'{path}/B', 'text': '0'},
    ]
    for bad in ({'A': 1}, {'A': 1, 'B': 2}, {'A': 1, 'B': False}, {'A': 1, 'C': 0}):
        changed = {**value, 'groups': [{'id': '10', 'levels': bad}]}
        with pytest.raises(ValueError, match='binary factor levels'):
            _resolved_plan_bindings([path], changed, True, group_levels=True)
    with pytest.raises(ValueError, match='scalar'):
        _resolved_plan_bindings(['/groups/0'], value, True, group_levels=True)


@pytest.mark.parametrize('groups',[[], ['10','10'], ['unknown'], [0]])
def test_budget_group_review_binding_rejects_invalid_membership(groups):
    from services.deep_research.shared_experiment_review import _resolved_plan_bindings

    plan = {'budgets':[{'scope':'arm','groups':groups}]}
    with pytest.raises(ValueError, match='distinct experimental arms'):
        _resolved_plan_bindings(['/budgets/0/groups'], plan, True, group_levels=2)


def test_budget_membership_supports_review_but_cannot_pass_a_check_by_itself():
    from services.deep_research.shared_experiment_review import _binding_findings, _resolved_plan_bindings

    path = '/budgets/0/groups'
    plan = {'budgets':[{'scope':'arm','groups':['00','10','01','11'],'cap':5000}]}
    with pytest.raises(ValueError, match='scalar'):
        _resolved_plan_bindings([path], plan, True, group_levels=1)
    assert _resolved_plan_bindings([path], plan, True, group_levels=2) == [
        {'path': f'{path}/{index}', 'text': arm} for index, arm in enumerate(('00','10','01','11'))
    ]
    check = {'checkId':'budget','status':'passed','planBindings':[path],'evidenceBindings':[]}
    expected = {'budget':{'kind':'section','pathPrefixes':['/budgets']}}
    response = {'checks':[check],'issues':[]}
    assert _binding_findings(response, plan, expected, {}, {'budget':[]}, references=True,
                             group_levels=2)[0] == ['missing_target_binding']
    check['planBindings'].append('/budgets/0/cap')
    assert _binding_findings(response, plan, expected, {}, {'budget':[]}, references=True,
                             group_levels=2)[0] == []


def test_seed_review_binding_expands_only_unique_declared_integer_seeds():
    from services.deep_research.shared_experiment_review import _resolved_plan_bindings

    path = '/data/seeds'
    value = {'data': {'seeds': [0, 4294967295]}}
    with pytest.raises(ValueError, match='scalar'):
        _resolved_plan_bindings([path], value, True)
    assert _resolved_plan_bindings([path], value, True, seed_array=True) == [
        {'path': f'{path}/0', 'text': '0'},
        {'path': f'{path}/1', 'text': '4294967295'},
    ]
    for invalid in ([True], [3, 3], [4294967296], [], [-1]):
        with pytest.raises(ValueError, match='integer seeds'):
            _resolved_plan_bindings([path], {'data': {'seeds': invalid}}, True, seed_array=True)


def test_fit_capture_binding_expands_only_declared_records_and_needs_measurement_text():
    from services.deep_research.shared_experiment_review import _binding_findings, _resolved_plan_bindings

    path = '/metrics/0/fitMemoryCaptures'
    metric = {'fitMemoryCaptures': [{'stepId': 'fit', 'recordStateId': 'peak'}],
              'procedure': 'Synchronize the device and read the recorded allocator peak.'}
    proposal = {'metrics': [metric]}
    with pytest.raises(ValueError, match='scalar'):
        _resolved_plan_bindings([path], proposal, False)
    assert _resolved_plan_bindings([path], proposal, False, fit_capture_array=True) == [
        {'path': f'{path}/0/stepId', 'text': 'fit'},
        {'path': f'{path}/0/recordStateId', 'text': 'peak'},
    ]
    for invalid in ([], [{'stepId': 'fit'}], [{'stepId': 'fit', 'recordStateId': 3}]):
        with pytest.raises(ValueError, match='declared fit captures'):
            _resolved_plan_bindings([path], {'metrics': [{'fitMemoryCaptures': invalid}]},
                                    False, fit_capture_array=True)
    check = {'checkId': 'm', 'status': 'passed', 'planBindings': [path], 'evidenceBindings': []}
    expected = {'m': {'kind': 'section', 'pathPrefixes': ['/metrics']}}
    verdict = {'checks': [check], 'issues': []}
    assert _binding_findings(verdict, proposal, expected, {}, {'m': set()}, references=True,
                            fit_capture_array=True)[0] == ['missing_target_binding']
    check['planBindings'].append('/metrics/0/procedure')
    assert not _binding_findings(verdict, proposal, expected, {}, {'m': set()}, references=True,
                                fit_capture_array=True)[0]


def test_operation_parameter_list_resolves_to_exact_named_setting_values():
    from services.deep_research.shared_experiment_review import _resolved_plan_bindings

    path = '/steps/0/operation/parameters'
    parameters = [{'name': 'near_plane', 'type': 'number', 'value': 0.01},
                  {'name': 'background', 'type': 'choice', 'value': 'black'}]
    proposal = {'steps': [{'operation': {'parameters': parameters}}]}
    with pytest.raises(ValueError, match='scalar'):
        _resolved_plan_bindings([path], proposal, False)
    assert _resolved_plan_bindings([path], proposal, False, operation_parameters=True) == [
        {'path': f'{path}/0/value', 'text': '0.01'},
        {'path': f'{path}/1/value', 'text': 'black'},
    ]
    for invalid in ([], [parameters[0], parameters[0]], [{**parameters[0], 'value': True}]):
        proposal['steps'][0]['operation']['parameters'] = invalid
        with pytest.raises(ValueError, match='declared operation settings'):
            _resolved_plan_bindings([path], proposal, False, operation_parameters=True)


def test_structured_design_review_resolves_factor_operations_and_metric_states():
    from services.deep_research.shared_experiment_review import _binding_findings, _resolved_plan_bindings

    operation = '/factors/0/onOperation'
    metric_states = '/metrics/0/stateIds'
    proposal = {
        'factors': [{'onOperation': {'action': 'Mask inputs', 'parameters': [
            {'name': 'width', 'type': 'number', 'value': 16},
        ]}}],
        'metrics': [{'stateIds': ['test'], 'procedure': 'Evaluate clean test images'}],
        'states': [{'id': 'test'}],
    }
    options = {'state_arrays': True, 'structured_design_bindings': True}
    with pytest.raises(ValueError, match='scalar'):
        _resolved_plan_bindings([operation], proposal, False)
    assert _resolved_plan_bindings([operation], proposal, False, **options) == [
        {'path': operation + '/action', 'text': 'Mask inputs'},
        {'path': operation + '/parameters/0/value', 'text': '16'},
    ]
    check = {'checkId': 'metric', 'status': 'passed', 'planBindings': [metric_states], 'evidenceBindings': []}
    verdict = {'checks': [check], 'issues': []}
    targets = {'metric': {'kind': 'section', 'pathPrefixes': ['/metrics']}}
    assert _binding_findings(verdict, proposal, targets, {}, {'metric': set()},
                             references=True, **options)[0] == ['missing_target_binding']
    check['planBindings'].append('/metrics/0/procedure')
    assert not _binding_findings(verdict, proposal, targets, {}, {'metric': set()},
                                 references=True, **options)[0]
    proposal['metrics'][0]['stateIds'] = ['unknown']
    with pytest.raises(ValueError, match='declared states'):
        _resolved_plan_bindings([metric_states], proposal, False, **options)
    with pytest.raises((KeyError, ValueError)):
        _resolved_plan_bindings(['/factors/0'], proposal, False, **options)


def test_state_source_binding_accepts_exact_provenance_without_counting_as_design():
    from services.deep_research.shared_experiment_review import _binding_findings, _resolved_plan_bindings

    path = '/states/0/source'
    state = {'source': {'kind': 'step', 'id': 'acquire'},
             'representation': 'Renderer configuration and covariance convention.'}
    proposal = {'states': [state]}
    with pytest.raises(ValueError, match='scalar'):
        _resolved_plan_bindings([path], proposal, False)
    check = {'checkId': 'section_2', 'status': 'passed', 'planBindings': [path], 'evidenceBindings': []}
    verdict = {'checks': [check], 'issues': []}
    expected = {'section_2': {'kind': 'section', 'pathPrefixes': ['/states']}}
    scopes = {'section_2': set()}
    assert _binding_findings(verdict, proposal, expected, {}, scopes, references=True,
                            state_source=True)[0] == ['missing_target_binding']
    check['planBindings'] = [f'{path}/kind']
    assert _binding_findings(verdict, proposal, expected, {}, scopes, references=True,
                            state_source=True)[0] == ['missing_target_binding']
    check['planBindings'] = [path]
    check['planBindings'].append('/states/0/representation')
    assert not _binding_findings(verdict, proposal, expected, {}, scopes, references=True, state_source=True)[0]
    with pytest.raises(ValueError, match='declared input or step'):
        _resolved_plan_bindings([path], {'states': [{'source': {'kind': 'step'}}]}, False, state_source=True)


@pytest.mark.parametrize('path', ['/sourceFacts/F1/text', '/sourceFacts/0/text'])
def test_indexed_review_checks_saved_bindings_before_dispatching_next_batch(monkeypatch, path):
    from services.deep_research import shared_experiment_review as review

    record, data, aliases = ready()
    record[review.REFERENCE_MARKER] = 2
    record[review.COMPACT_REVIEW_MARKER] = 2
    checks = verdict(record, data)['checks'][:2]
    for row in checks:
        row['planBindings'] = [binding['path'] for binding in row['planBindings']]
        row['evidenceBindings'] = [{k: v for k, v in binding.items() if k != 'text'}
                                   for binding in row['evidenceBindings']]
    checks[0]['planBindings'] = [path]
    request_ids = [[row['checkId']] for row in checks]
    batches = [{'checkIds': ids, 'suppliedEvidenceAliases': list(aliases),
                'request': {'prompt': 'fixture', 'extra': {review.CHECK_IDS_OPTION: ids}}}
               for ids in request_ids]
    monkeypatch.setattr(review, 'build', lambda *args, **kwargs: {
        'batches': batches, 'inputBytes': 100, 'hardIssues': [], 'targets': targets(record),
        review.STOP_INVALID_BATCH_MARKER: 1, review.REFERENCE_MARKER: 2})
    monkeypatch.setattr('services.deep_research.planning_transport.dispatch_options', lambda *args: {})
    invoke = Mock(side_effect=[reply({'checks': [row], 'coherent': True, 'issues': []}) for row in checks])
    checkpoints = []

    def checkpoint(value):
        record['state']['sharedExperimentReview'] = deepcopy(value)
        checkpoints.append(deepcopy(value))

    result = prepare(record, data, aliases, invoke=invoke, checkpoint=checkpoint)
    invalid = path == '/sourceFacts/F1/text'
    assert invoke.call_count == (1 if invalid else 2)
    assert result.get('stoppedAfterInvalidBatch') == (0 if invalid else None)
    if invalid:
        assert result['status'] == 'invalid_response'
        saved = next(value for value in checkpoints if value['status'] == 'pending' and value.get('batchResponses'))
        record['state']['sharedExperimentReview'] = saved
        assert prepare(record, data, aliases, invoke=invoke, checkpoint=checkpoint) == result
        assert invoke.call_count == 1


@pytest.mark.parametrize('mutation', ['missing','duplicate','unknown','fake_plan','wrong_section','identifier_only',
                                    'missing_fact_evidence','foreign_evidence','nonliteral_evidence','coherence',
                                    'truncated','duplicate_json'])
def test_malformed_or_unbound_positive_verdict_never_grants_approval(mutation):
    r,data,aliases=ready(); v=verdict(r,data); response=None
    if mutation=='missing': v['checks'].pop()
    elif mutation=='duplicate': v['checks'][-1]=deepcopy(v['checks'][0])
    elif mutation=='unknown': v['checks'][0]['checkId']='unknown'
    elif mutation=='fake_plan': v['checks'][0]['planBindings'][0]['text']='invented'
    elif mutation=='wrong_section': v['checks'][2]['planBindings']=[{'path':'/hypothesis','text':_pointer(r['state']['sharedExperimentGeneration']['boundProposal']['proposal'],'/hypothesis')}]
    elif mutation=='identifier_only': v['checks'][0]['planBindings']=[{'path':'/sourceFacts/0/id','text':'F1'}]
    elif mutation=='missing_fact_evidence': v['checks'][0]['evidenceBindings']=[]
    elif mutation=='foreign_evidence': v['checks'][0]['evidenceBindings'][0]['evidenceId']='E2'
    elif mutation=='nonliteral_evidence': v['checks'][0]['evidenceBindings'][0]['text']='unsupported original quote'
    elif mutation=='coherence': v['coherent']=False
    elif mutation=='truncated': response={**reply(v),'finishReason':'length'}
    else: response={**reply(v),'content':reply(v)['content'].replace('"coherent": true','"coherent": true,"coherent":true')}
    result=assess(r,data,aliases,response or reply(v))
    assert result['valid'] is False and result['scientificApproval'] is False


def test_failed_scientific_check_remains_a_real_gap_and_cannot_compile_a_result():
    r,data,aliases=ready(); v=verdict(r,data)
    v['checks'][3].update(status='failed',reason='初始化操作与实际表示不兼容。')
    result,_,_,_=check(r,data,aliases,v)
    assert result['assessment']['valid'] and not result['assessment']['complete']
    with pytest.raises(DeepResearchError) as error: compile_candidate(r,data,aliases)
    assert error.value.code=='shared_experiment_incomplete'


def test_negative_review_may_bind_actual_availability_or_identity_without_becoming_invalid():
    r,data,aliases=ready();v=verdict(r,data)
    v['checks'][2].update(status='unresolved',reason='需要进一步确认实际准备步骤。',
        planBindings=[{'path':'/data/inputs/0/availability','text':'prepare'}])
    v.update(coherent=False,issues=[{'reason':'初始化依赖尚未解决。',
        'planBindings':[{'path':'/states/0/id','text':'raw'}]}])
    result=assess(r,data,aliases,reply(v))
    assert result['valid'] and not result['scientificApproval']


def test_unresolved_prerequisite_cannot_be_waived_by_all_passed_model_checks():
    p=proposal(); p['unresolved']=['Required initial asset has no preparation recipe.']
    r,data,aliases=ready(p); result,_,_,_=check(r,data,aliases)
    assert result['assessment']['valid'] and not result['assessment']['scientificApproval']


def test_existing_number_precheck_stops_before_independent_model_request():
    p=proposal(); p['sourceFacts'][0]['text']='The paper reports 999 MB of storage.'
    r,data,aliases=ready(p); sent=Mock(); saved=[]
    result=prepare(r,data,aliases,invoke=sent,checkpoint=saved.append)
    assert result['status']=='not_started_precheck' and result['hardIssues']
    sent.assert_not_called()
    assert assess(r,data,aliases,reply(verdict(r,data)))['scientificApproval'] is False


@pytest.mark.parametrize('fact_bytes', [18000, 32100])
def test_counted_review_recovers_empty_fallback_without_expanding_fact_packets(monkeypatch, fact_bytes):
    from services.deep_research import shared_experiment_review as review, shared_experiment_review_input as packets

    record, data, aliases = ready()
    generation = record['state']['sharedExperimentGeneration']
    generation['boundProposal']['proposal']['version'] = 3
    record.update({
        review.COMPACT_REVIEW_MARKER: 2, review.COUNTED_WINDOW_MARKER: 3,
        review.SCOPED_PACKET_MARKER: 7, review.REFERENCE_MARKER: 4,
        'openaiResearchModels': ['main', 'routine'], 'countedExperimentReviewContractVersion': 1,
    })
    monkeypatch.setattr(review, '_generation', lambda *_: generation)
    monkeypatch.setattr(review, 'prepare_generation', Mock())
    monkeypatch.setattr(review, '_prechecks', lambda *_: [])
    monkeypatch.setattr(packets, 'fit_accounted_evidence', lambda *a, **kw: ({}, 39933, list(aliases)))

    def partition(record, packet, aliases, proposal, build_request, limit, max_checks, **options):
        if limit < review.COUNTED_REPACK_MAX_INPUT:
            return []
        assert options['required_design_evidence_only']
        return [
            {'request': {}, 'inputBytes': size, 'checkIds': [entry[0] for entry in packet[key]],
             'suppliedEvidenceAliases': list(aliases)}
            for key, size in [('factChecks', fact_bytes), ('sectionChecks', 35600), ('humanChecks', 35800)]
        ]

    monkeypatch.setattr(packets, 'partition_bounded_review', partition)
    assert not review.build(record, data, aliases).get('batches')
    built = review.build({**record, review.COUNTED_WINDOW_MARKER: 4}, data, aliases)
    if fact_bytes > review.MAX_INPUT:
        assert not built.get('batches')
    else:
        assert built['inputBytes'] == 35800
        checked = [check for part in built['batches'] for check in part['checkIds']]
        assert sorted(checked) == sorted(target['checkId'] for target in built['targets'])


@pytest.mark.parametrize(('origin', 'formula', 'reason'), [
    ('', 'floor', 'split_index_origin_missing'),
    ('Use zero-based indices. ', 'floor', 'split_holdout_count_mismatch'),
    ('Use one-based indices. ', 'ceil', 'split_holdout_count_mismatch'),
    ('Use one-based indices. ', 'floor', None),
    ('Use zero-based indices. ', 'ceil', None),
    ('Use zero-based indices. If N is divisible by 8, ', 'floor', None),
])
def test_modulo_split_verifies_count_without_confusing_index_origins(origin, formula, reason):
    from services.deep_research.shared_experiment_protocol_checks import detect

    p = proposal()
    p['data']['splitPrecheck'] = f'{origin}Select i mod 8 = 0. Test count equals {formula}(N/8).'
    issues = detect(p)
    assert [issue['reason'] for issue in issues] == ([reason] if reason else [])
    if reason == 'split_holdout_count_mismatch':
        witness, = issues
        start = 0 if 'zero' in origin else 1
        n = witness['exampleImageCount']
        assert witness['selected'] == sum(i % 8 == 0 for i in range(start, start + n))
        assert witness['selected'] != witness['claimed']


def test_paired_arm_defect_reaches_precheck_without_reviewer_call():
    from services.deep_research.shared_experiment_protocol_checks import MARKER, detect

    p = proposal()
    p['data']['independentUnit'] = 'One trained arm on one selected scene is one independent unit.'
    record, data, aliases = ready(p)
    record[MARKER] = 1
    invoke = Mock()
    result = prepare(record, data, aliases, invoke=invoke, checkpoint=Mock())
    assert result['status'] == 'not_started_precheck'
    assert result['hardIssues'] == [
        {'path': '/data/independentUnit', 'reason': 'paired_arm_is_not_independent_replicate'}]
    invoke.assert_not_called()
    assert not assess(record, data, aliases, reply(verdict(record, data)))['valid']

    p['data']['independentUnit'] = 'Each arm is not an independent unit; the matched scene and seed is the block.'
    assert detect(p) == []


def test_protocol_checks_recognize_direct_chinese_assertions():
    from services.deep_research.shared_experiment_protocol_checks import detect

    p = proposal()
    p['data']['splitPrecheck'] = '索引从0开始。选 i % 8 == 0，测试图像数应等于 floor(N/8)。'
    p['data']['independentUnit'] = '每个实验组是一个独立重复单位。'
    assert [issue['reason'] for issue in detect(p)] == [
        'split_holdout_count_mismatch', 'paired_arm_is_not_independent_replicate']


@pytest.mark.parametrize('variant', [
    'missing', 'explicit', 'pinned', 'floating', 'unread', 'mutable', 'duplicate', 'initialized', 'renderer',
])
def test_training_fits_read_one_locked_recipe(variant):
    from services.deep_research.shared_experiment_protocol_checks import detect

    def choice(name, value):
        return {'name': name, 'type': 'choice', 'value': value}

    parameters = [choice('fit_recipe_state', 'recipe')]
    if variant in ('pinned', 'floating'):
        parameters.extend([choice('fit_implementation_pin', 'a' * 40 if variant == 'pinned' else 'main'),
                           choice('fit_entrypoint', 'train.py'), choice('fit_config', 'treatment-paired.json')])
    elif variant != 'missing':
        parameters.extend([choice('training_loss', 'Mean absolute per-pixel RGB error'),
                           choice('renderer_convention', 'Projection and ordered alpha-composition rule'),
                           choice('sh_convention', 'Fixed real basis and viewing-direction convention')])
    if variant == 'duplicate':
        parameters.append(choice('training_loss', 'Mean squared RGB error'))
    if variant in ('initialized', 'renderer'):
        parameters.append(choice('model_initialization', 'Fixed scales, covariance and opacity activation'))
    if variant == 'renderer':
        parameters.extend([
            choice('pixel_alpha_rule', 'Use the Gaussian kernel at pixel centers and stable ID on equal depth.'),
            choice('sh_rgb_mapping', 'Encode and decode the DC term with the same coefficient and RGB offset.'),
            choice('render_test_vector', 'A centered Gaussian of opacity 0.5 gives alpha 0.5 at the pixel center.'),
        ])
    p = proposal()
    p['states'] = [{'id': 'recipe', 'fixed': variant != 'mutable', 'persisted': True, 'scope': 'shared',
                    'source': {'kind': 'step', 'id': 'prep'}}]
    p['steps'] = [
        {'id': 'prep', 'kind': 'prepare', 'scope': 'shared', 'dataUse': 'training', 'creates': ['recipe'],
         'operation': {'parameters': parameters}},
        {'id': 'prefit', 'kind': 'fit', 'scope': 'shared', 'dataUse': 'training', 'reads': ['recipe']},
        {'id': 'arm_fit', 'kind': 'fit', 'scope': 'arm', 'dataUse': 'training',
         'reads': [] if variant == 'unread' else ['recipe']},
    ]
    assert detect(p) == []
    issues = detect(p, require_fit_recipe=True)
    if variant in ('explicit', 'pinned', 'initialized', 'renderer'):
        assert issues == []
    else:
        issue, = issues
        assert issue['reason'] == 'shared_training_recipe_missing'
        assert issue['trainingFitStepIds'] == ['prefit', 'arm_fit']
    strict = detect(p, require_fit_recipe=True, require_initialization=True)
    if variant in ('pinned', 'initialized', 'renderer'):
        assert strict == []
    else:
        assert len(strict) == 1 and 'model_initialization' in strict[0]['explicitChoiceParameters']
    detailed = detect(p, require_fit_recipe=True, require_initialization=True, require_render_details=True)
    if variant in ('pinned', 'renderer'):
        assert detailed == []
    else:
        assert len(detailed) == 1 and 'render_test_vector' in detailed[0]['explicitChoiceParameters']

    if variant == 'renderer':
        p['steps'][0]['dataUse'] = 'none'
        numeric = dict(require_fit_recipe=True, require_initialization=True, require_alpha_fixture=True)
        assert detect(p, require_fit_recipe=True, require_render_details=True)
        fixture = next(row for row in parameters if row['name'] == 'render_test_vector')
        for value, reason in (
            ('', None),
            ('0.1,0,0,0.05', 'alpha_fixture_output_mismatch'),
            ('0.5,0,0,0', 'alpha_fixture_has_no_blend'),
            ('0.5,1,0,0.4', 'alpha_fixture_output_mismatch'),
            ('0.5,NaN,0,0', 'invalid_alpha_fixture'),
            ('0.5,1.1,0,0.55', 'invalid_alpha_fixture'),
        ):
            fixture['value'] = value
            issue, = detect(p, **numeric)
            assert issue.get('renderFixtureIssue') == reason
        fixture['value'] = '0.5,1,0,0.5'
        assert not detect(p, **numeric)
        fixture['value'] = 'alpha=0.25,fg=0.8,bg=0.2,out=0.35'
        assert detect(p, **numeric)
        assert not detect(p, allow_labeled_alpha=True, **numeric)
        fixture['value'] = 'alpha=0.25,fg=0.8,bg=0.2,out=0.3'
        issue, = detect(p, allow_labeled_alpha=True, **numeric)
        assert issue['renderFixtureIssue'] == 'alpha_fixture_output_mismatch'
        fixture['value'] = 'alpha=0.25,fg=0.8,bg=0.2,out=0.35; extra prose'
        issue, = detect(p, allow_labeled_alpha=True, **numeric)
        assert issue['renderFixtureIssue'] == 'invalid_alpha_fixture'
        p['steps'][0]['dataUse'] = 'evaluation_prepare'
        assert detect(p, **numeric)


def test_sparse_recipe_patch_keeps_valid_existing_alpha_fixture_on_exact_annotated_echo():
    from services.deep_research.shared_experiment_protocol_checks import _alpha_fixture_issue
    from services.deep_research.shared_experiment_revision import _apply_recipe_parameter_patch

    fixture = {'name': 'render_test_vector', 'type': 'choice', 'value': 'alpha=0.25,fg=0.8,bg=0.2,out=0.35'}
    recipe = {'name': 'training_loss', 'type': 'choice', 'value': 'Mean absolute RGB error.'}
    annotated = {**fixture, 'value': f"{fixture['value']}；check the alpha compositing formula"}
    allowed = {fixture['name'], recipe['name']}
    assert _apply_recipe_parameter_patch([fixture], [recipe, annotated], allowed) == [annotated, recipe]
    assert _apply_recipe_parameter_patch([fixture], [recipe, annotated], allowed,
                                         preserve_alpha_fixture=True) == [fixture, recipe]
    wrong = {**annotated, 'value': annotated['value'].replace('out=0.35', 'out=0.75')}
    changed = _apply_recipe_parameter_patch([fixture], [recipe, wrong], allowed, preserve_alpha_fixture=True)
    assert changed[0] == wrong and _alpha_fixture_issue(changed[0]['value'], allow_labeled=True)


def test_sparse_recipe_patch_preserves_original_settings_and_rejects_unrelated_parameters():
    from services.deep_research.shared_experiment_revision import _apply_recipe_parameter_patch

    original = [{'name': 'learning_rate', 'type': 'number', 'value': 0.01},
                {'name': 'render_test_vector', 'type': 'choice', 'value': 'wrong'}]
    new = {'name': 'render_test_vector', 'type': 'choice', 'value': '0.5,1,0,0.5'}
    allowed = {'render_test_vector'}
    assert _apply_recipe_parameter_patch(original, [new], allowed) == [original[0], new]
    assert original[1]['value'] == 'wrong'
    for patch in ([], [new, new], [original[0]], [{'name': 'fixed_controls', 'type': 'choice', 'value': 'new'}]):
        with pytest.raises(ValueError):
            _apply_recipe_parameter_patch(original, patch, allowed)


def test_scoped_repair_transport_uses_exact_paths_and_recipe_names():
    from jsonschema import Draft202012Validator
    from llm.openai_research import OpenAIResearchLLM
    from services.deep_research.planning_transport import options_for_record
    from services.deep_research.shared_experiment_protocol_checks import MARKER
    from services.deep_research.shared_experiment_revision import NODE, SCOPED_PATHS_OPTION

    record, _, _ = context()
    record.update({MARKER: 7, 'openaiResearchModels': ['test', 'test']})
    paths = ['/steps/1/operation/parameters', '/sourceFacts/2/text', '/sourceFacts/2/evidenceRefs']
    options = options_for_record(record, NODE, {SCOPED_PATHS_OPTION: paths, 'max_tokens': 1024})
    provider = OpenAIResearchLLM(model='fixture', api_key='fixture', timeout_seconds=3)
    wire = provider.adapt_payload(provider.build_responses_payload(
        [{'role': 'user', 'content': 'fixture'}], options), responses_mode=True)['text']['format']
    assert wire['strict']
    Draft202012Validator.check_schema(wire['schema'])
    validator = Draft202012Validator(wire['schema'])
    edit = {'path': paths[0], 'value': [{'name': 'render_test_vector', 'type': 'choice', 'value': '0.5,1,0,0.5'}]}
    output = {'baseDigest': 'a' * 64, 'edits': [edit], 'unresolved': []}
    assert validator.is_valid(output)
    assert not validator.is_valid({**output, 'edits': [{**edit, 'path': '/steps/0/operation/parameters'}]})
    assert not validator.is_valid({**output, 'edits': [{**edit, 'value': [
        {'name': 'data_split_and_scoring', 'type': 'choice', 'value': 'undesignated'},
    ]}]})
    assert validator.is_valid({**output, 'edits': [{'path': paths[1], 'value': 'Grounded fact'}]})
    assert validator.is_valid({**output, 'edits': [{'path': paths[2], 'value': ['E1']}]})
    assert not validator.is_valid({**output, 'edits': [{'path': paths[2], 'value': 'E1'}]})
    with pytest.raises(ValueError):
        options_for_record({**record, MARKER: 6}, NODE, {SCOPED_PATHS_OPTION: paths, 'max_tokens': 1024})


def test_gaussian_pruning_and_sh_ablation_selects_the_new_shared_recipe_without_affecting_other_fields():
    from services.deep_research import shared_experiment_protocol_checks as protocol
    from services.deep_research.shared_experiment_generation import MARKER, instructions
    from services.deep_research.shared_experiment_plan import EXPLICIT_SEMANTICS_MARKER

    question = '如何分别估计高斯剪枝与SH降阶造成的质量变化？'
    before = {'question': question, MARKER: 8, EXPLICIT_SEMANTICS_MARKER: 4, protocol.MARKER: 2}
    current = {**before, protocol.MARKER: 3}
    assert not protocol.fit_recipe_requested(before)
    assert protocol.fit_recipe_requested(current)
    assert protocol.GAUSSIAN_RECIPE_GUIDANCE in instructions(current)
    assert protocol.GAUSSIAN_RECIPE_GUIDANCE not in instructions(before)
    assert not protocol.fit_recipe_requested({**current, 'question': '比较语言模型的两种低秩微调策略。'})
    detailed = {**current, protocol.MARKER: 4}
    assert protocol.RENDER_GUIDANCE not in instructions(current)
    assert protocol.RENDER_GUIDANCE in instructions(detailed)
    assert protocol.RENDER_GUIDANCE not in instructions({**detailed, 'question': 'Gaussian densification clone and split'})
    numeric = {**detailed, protocol.MARKER: 5}
    assert protocol.ALPHA_FIXTURE_GUIDANCE not in instructions(detailed)
    assert protocol.ALPHA_FIXTURE_GUIDANCE in instructions(numeric)


def test_evaluation_localization_and_peak_windows_have_separate_review_requirements():
    from services.deep_research.shared_experiment_protocol_checks import EXECUTION_BOUNDARIES_MARKER
    from services.deep_research.shared_experiment_review import targets

    record, _, _ = ready()
    previous = {row['kind']: row for row in targets(record)}
    current = {row['kind']: row for row in targets({**record, EXECUTION_BOUNDARIES_MARKER: 1})}
    assert 'Test observations cannot initialize' in previous['data']['requirement']
    assert 'fixed training references for evaluation only' in current['data']['requirement']
    assert 'updates of training state, tuning and selection' in current['data']['requirement']
    assert 'Missing executable rules' in current['initialization']['requirement']
    assert 'reset before the first included allocation' in current['measurement']['requirement'].lower()
    assert all(previous[key]['pathPrefixes'] == current[key]['pathPrefixes'] for key in previous)
    assert all(previous[key] == current[key] for key in previous
               if key not in ('data', 'initialization', 'measurement'))


def test_densification_recipe_requirement_is_frozen_and_reaches_local_review():
    from services.deep_research.design_drafting import synthesis_obligations
    from services.deep_research.shared_experiment_protocol_checks import MARKER, fit_recipe_requested

    record, data, aliases = context()
    record[MARKER] = 2
    record['state']['plan'][0]['obligations'][0]['searchQuery'] = 'Gaussian densification clone and split'
    data['requirements'] = synthesis_obligations(record['state']['plan'])
    generate(record, data, aliases, invoke=Mock(return_value=generation_response()),
             checkpoint=lambda value: record['state'].__setitem__('sharedExperimentGeneration', value))
    assert fit_recipe_requested(record)
    assert not fit_recipe_requested({**record, MARKER: 1})
    invoke = Mock()
    result = prepare(record, data, aliases, invoke=invoke, checkpoint=Mock())
    assert result['status'] == 'not_started_precheck'
    assert {issue['reason'] for issue in result['hardIssues']} == {'shared_training_recipe_missing'}
    invoke.assert_not_called()


def test_unknown_review_is_preserved_and_not_automatically_repeated():
    r,data,aliases=ready(); sent=Mock(side_effect=UnknownCallError('original'))
    def checkpoint(v): r['state']['sharedExperimentReview']=deepcopy(v)
    with pytest.raises(UnknownCallError): prepare(r,data,aliases,invoke=sent,checkpoint=checkpoint)
    with pytest.raises(DeepResearchError): prepare(r,data,aliases,invoke=sent,checkpoint=checkpoint)
    assert sent.call_count==1


def test_candidate_is_compiled_from_same_definitions_and_still_requires_final_audit():
    r,data,aliases=ready(); check(r,data,aliases)
    result=compile_candidate(r,data,aliases)
    assert result['publishable'] is False and result['finalAnswerAuditRequired'] is True
    assert validate_candidate(result,r,data,aliases)
    assert result['citations'][0]['evidenceId']==aliases['E1']
    assert '尚未执行' in result['markdown'] and '999' not in result['markdown']
    assert 'SH coefficients' in result['markdown'] and 'scale and rotation' in result['markdown']
    assert '训练划分' in result['markdown'] and '100 优化步' in result['markdown'] and '10 优化步' in result['markdown']
    result['markdown']+='\nInvented extra result.'
    assert not validate_candidate(result,r,data,aliases)


@pytest.mark.parametrize('mutation',['proposal','review_response','review_verdict','evidence','budget_limit'])
def test_edit_after_review_cannot_reuse_result_or_approval(mutation):
    r,data,aliases=ready(); check(r,data,aliases)
    if mutation=='proposal': r['state']['sharedExperimentGeneration']['boundProposal']['proposal']['budgets'][1]['cap']=999
    elif mutation=='review_response': r['state']['sharedExperimentReview']['response']['content']='{}'
    elif mutation=='review_verdict': r['state']['sharedExperimentReview']['assessment']['verdict']['checks'][0]['reason']='rewritten'
    elif mutation=='evidence': data['evidence'][0]['quote']='changed source'
    else: r['budget']['maxTokens']+=1
    with pytest.raises((DeepResearchError,ValueError)): compile_candidate(r,data,aliases)


def test_actual_scoped_tracked_review_schema_and_reuse(tmp_path,monkeypatch):
    from services.deep_research.repository import DeepResearchRepository
    from services.deep_research.tools import TrackedLLMInvoker
    from services.deep_research.runtime import ScopedModelClient,research_model_options
    from llm.client import DeepSeekLLM
    from test_deep_research_schema_transport import response as http_response
    r,data,aliases=ready(); repo=DeepResearchRepository(tmp_path/'r.sqlite3'); repo.initialize()
    repo.create_run(r); repo.begin_execution('r')
    post=Mock(return_value=http_response(json.dumps(verdict(r,data))))
    monkeypatch.setattr('llm.client.requests.post',post)
    provider=DeepSeekLLM(api_key='fixture',base_url='https://fixture.invalid')
    client=ScopedModelClient(repo,lambda *args:True,lambda:provider).for_run('r')
    invoker=TrackedLLMInvoker(client,repo.reserve_call,repo.complete_call,request_options=research_model_options,
        run_record_fn=repo.require_run,experiment_max_input_bytes=32000)
    def checkpoint(v): repo.update_run('r',lambda r:{**r,'state':{**r['state'],'sharedExperimentReview':deepcopy(v)}})
    def run(): return prepare(repo.require_run('r'),data,aliases,checkpoint=checkpoint,
        invoke=lambda node,prompt,opts:invoker('r',node,prompt,opts,use_reserve=True))
    result=run()
    assert result['assessment']['complete'] and result['status']=='checked'
    assert run()==result and post.call_count==1
    assert repo.list_calls('r')[0]['argsDigest']==digest(result['request'])
    wire=post.call_args.kwargs['json']
    assert wire['text']['format']==descriptor(repo.require_run('r')) and wire['max_output_tokens']==4096
    assert invoker.prompt_byte_limit('r',NODE)==32000
