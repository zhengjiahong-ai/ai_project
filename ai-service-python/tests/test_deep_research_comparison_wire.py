from copy import deepcopy
import json
from unittest.mock import Mock

import pytest
from services.deep_research.comparison_cells import plan_cells, compile_cells
from services.deep_research.comparison_wire import table_catalog, targets
from services.deep_research.authored_body import decode
from services.deep_research.verification import make_evidence, verify_claims
from test_deep_research_comparison_layout import fixture as layout_fixture, QUESTION


def test_memory_advice_accepts_prospective_budget_condition_without_predicting_method():
    from services.deep_research.general_advice import device_memory_test_first

    text = '先在相同场景和设备上实测两者的峰值显存；若只有一者满足显存上限，优先考虑该方案。'
    assert device_memory_test_first(text)
    assert not device_memory_test_first(text + '不过优先考虑 LightGaussian。')
    assert not device_memory_test_first(text.replace('该方案', 'LightGaussian'))


def test_storage_guidance_keeps_only_visible_literal_measurement_columns():
    from services.deep_research.comparison_wire import storage_measurement_tables

    target = {'question': 'Representation storage', 'evidenceIds': ['E1', 'E2']}
    tables = [{'evidenceId': 'E1', 'groups': [['test', ['Mem', 'Size↓', 'FPS']]], 'rows': [[1]]},
              {'evidenceId': 'E2', 'groups': [['test', ['Gaussian count']]], 'rows': [[1]]},
              {'evidenceId': 'E3', 'groups': [['test', ['Size']]], 'rows': [[1]]}]
    assert storage_measurement_tables(target, {'tableCatalog': tables}) == [['E1', ['Mem', 'Size↓']]]
    assert storage_measurement_tables({**target, 'question': 'Compression mechanism'}, {'tableCatalog': tables}) == []


@pytest.mark.parametrize('editor', ['plain', 'joint_scope', 'merge'])
def test_editor_preserves_verified_cell_display_before_enforcing_presentation_limit(editor):
    from services.deep_research.answer_constraints import compact_answer
    from services.deep_research.scope_compaction import compact
    from services.deep_research.table_bindings import validate_table_bindings

    plan, _, _ = fixture()
    evidence = list(plan['evidence'].values())
    report = {'claims': [{'claimId': 'value', 'kind': 'reported', 'detailLevel': 'fulltext',
        'text': '本条原报告重复背景。' * 60, 'obligationIds': ['measurement'], 'evidenceRefs': ['E1'],
        'conditions': {'原表测量': 'Benchmark / Ours-30K：FPS 134'},
        'tableBindings': [{'evidenceId': 'E1', 'groupIndex': 0, 'rowNumber': 8, 'metric': 'FPS', 'value': '134'}]}]}
    row_id = {'sourceClaimIds': ['value']} if editor == 'merge' else {'claimId': 'value'}

    def edit(conditions, text='按论文评测设置测得。', *, limit=150):
        row = {**row_id, 'text': text, 'conditions': conditions}
        if editor == 'joint_scope':
            row['scopeExpression'] = None
        invoke = Mock(return_value={'content': json.dumps({'claims': [row]}, ensure_ascii=False)})
        args = (f'报告测量结果，{limit}字以内。', invoke, json.loads)
        options = {'output_kind': 'paper_comparison', 'evidence': evidence, 'preserve_measurement_display': True}
        result = compact(report, [], *args, **options)[0] if editor == 'joint_scope' else compact_answer(
            report, *args, draft_merge=editor == 'merge', **options)
        assert '由应用保留并计入字数' in invoke.call_args.args[0]
        return result

    result = edit({})
    assert result['claims'][0]['conditions'] == report['claims'][0]['conditions']
    assert result['claims'][0]['tableBindings'] == report['claims'][0]['tableBindings']
    assert validate_table_bindings(result['claims'][0], evidence) is None
    assert edit({'原表测量': 'Benchmark / Ours-30K：FPS 137'}) is None
    assert edit({}, text='长' * 135) is None


def test_proxy_memory_amount_keeps_structured_test_first_decision():
    plan = {
        'cells': [],
        'roles': {'choice': {'kind': 'joint', 'question': '显存受限时如何选择？',
                              'sourceAliases': ['P1', 'P2']}},
        'jointDeliverables': {'choice': [{'kind': 'conditional_advice', 'requirement': '显存受限时如何选择？'}]},
        'evidence': {
            'E1': {'source': 'P1', 'accessLevel': 'fulltext',
                   'quote': 'Rendering requires GPU memory for the model and an additional 30–500 MB buffer.'},
            'E2': {'source': 'P2', 'accessLevel': 'abstract', 'quote': 'Peak GPU memory was 4 GB.'},
        },
        'structuredTestFirst': True,
        'directDeviceMemory': True,
    }
    target, = targets(plan)
    assert target['deviceMemoryMeasurementEvidenceIds'] == []
    assert target['decisionMode'] == 'measure_both_before_recommending_either'
    plan['evidence']['E2']['accessLevel'] = 'fulltext'
    target, = targets(plan)
    assert target['deviceMemoryMeasurementEvidenceIds'] == ['E2']
    assert 'decisionMode' not in target

    plan['compareDeploymentMemory'] = True
    plan['evidence']['E2']['quote'] = ('During training, GPU memory peaked at 4 GB. '
                                     'Rendering requires GPU memory for the model.')
    target, = targets(plan)
    assert target['deviceMemoryMeasurementEvidenceIds'] == []
    plan['evidence']['E2']['quote'] = 'During rendering, GPU memory peaked at 4 GB.'
    target, = targets(plan)
    assert target['deviceMemoryMeasurementEvidenceIds'] == ['E2']
    assert target['decisionMode'] == 'measure_both_before_recommending_either'
    plan['evidence']['E1']['quote'] = 'During rendering, GPU memory peaked at 8 GB.'
    target, = targets(plan)
    assert target['deviceMemoryMeasurementEvidenceIds'] == ['E1', 'E2']
    assert 'decisionMode' not in target


def fixture():
    requirements, sources, evidence = layout_fixture()
    for e in evidence:
        e['quote'] = 'Table row 8: Ours-30K | 134 | 41m33s'
        e['tableData'] = {'groups': [['Benchmark', ['FPS', 'Train']]],
                          'rows': [[7, 'Ours-7K', ['160', '6m25s']],
                                   [8, 'Ours-30K', ['134', '41m33s']]]}
    plan = plan_cells(requirements, sources, evidence, shared_axes=True, typed_roles=True,
                      joint_reports=True, question=QUESTION, fixed_slots=True, unified_answers=True)
    registry, _ = table_catalog(plan, {})
    ref = next(k for k, v in registry.items() if v['binding']['evidenceId']=='E1'
               and v['binding']['metric']=='FPS')
    point = {'kind': 'reported', 'body': {'prose': {'text': 'Ours-30K FPS 134。', 'conditions': {}}},
             'evidenceRefs': ['E1'], 'cellRefs': [ref], 'detailLevel': 'fulltext'}
    rows = [{'targetId': t['targetId'], 'obligationIds': [], 'point': None} for t in targets(plan)]
    rows[0].update(obligationIds=['method'], point=point)
    joint = next(row for row in rows if row['targetId']=='joint_fairness')
    joint.update(obligationIds=['fairness'], point=deepcopy(point), unresolved=False)
    return plan, {'answers': rows}, registry


def test_uniform_local_and_joint_answers_compile_exact_server_cells_without_approval():
    plan, payload, _ = fixture(); before = deepcopy((plan, payload))
    draft = compile_cells(payload, plan, max_claims=10)
    assert len(draft['report']['claims'])==2 and not draft['errors']
    assert not draft['answerWireAudit']['errors'] and not draft['answerWireAudit']['scientificApproval']
    for c in draft['report']['claims']:
        assert 'cellRefs' not in c
        assert c['tableBindings']==[{'evidenceId':'E1','rowNumber':8,'groupIndex':0,'metric':'FPS','value':'134'}]
    assert 'choice' in draft['unresolvedObligationIds'] and (plan, payload)==before


@pytest.mark.parametrize('text, expected', [
    ('Benchmark 上 Ours-30K 为 134 帧/秒。', True),
    ('Benchmark 上 Ours-30K 为 1340 帧/秒。', False),
    ('Benchmark 上 Ours-30K 为 134.5 帧/秒。', False),
    ('Benchmark 上 Ours-30K 为 134 轮。', False),
    ('两版的设置见原表。', False),
])
def test_short_comparison_preserves_coordinates_and_folds_only_repeated_values(text, expected):
    from services.deep_research.comparison_presentation import audit_digest
    from services.deep_research.reporting import render_report, visible_answer_character_count

    plan, _, _ = fixture()
    claim = {'claimId': 'm', 'kind': 'reported', 'text': text, 'evidenceRefs': ['E1'],
        'conditions': {'原表测量': 'Benchmark / Ours-30K：FPS 134', '硬件': 'A6000'},
        'tableBindings': [{'evidenceId': 'E1', 'groupIndex': 0, 'rowNumber': 8, 'metric': 'FPS', 'value': '134'}]}
    layout = {'version': 3, 'shortProseVersion': 2, 'jointGoals': [], 'sources': plan['sources'],
              'layout': [{'source': 'P1', 'axisId': 'speed', 'axisTitle': '速度', 'claimIds': ['m']}]}
    old = {'outputKind': 'paper_comparison', 'presentationVersion': 4, 'characterLimit': 500,
           'comparisonCells': layout, 'claims': [claim], 'evidence': list(plan['evidence'].values())}
    new = {**old, 'comparisonCells': {**layout, 'condensedMeasurementsVersion': 1}}
    assert audit_digest(layout, [claim]) != audit_digest(new['comparisonCells'], [claim])
    assert audit_digest(new['comparisonCells'], [claim]) != audit_digest(
        new['comparisonCells'], [{**claim, 'tableBindings': []}])
    raw = deepcopy(new)
    body, *references = render_report(new).split('<details>', 1)
    assert new == raw
    assert '硬件：A6000' in body
    assert ('表中口径：FPS · Ours-30K' in body) is expected
    assert ('原表测量：Benchmark / Ours-30K：FPS 134' in body) is not expected
    if expected:
        assert '原表测量：Benchmark / Ours-30K：FPS 134' in references[0]
        assert visible_answer_character_count(new) < visible_answer_character_count(old)
    else:
        assert render_report(new) == render_report(old)

    folded = {**new, 'comparisonCells': {**layout, 'condensedMeasurementsVersion': 2}}
    assert audit_digest(new['comparisonCells'], [claim]) != audit_digest(folded['comparisonCells'], [claim])
    folded_body, folded_references = render_report(folded).split('<details>', 1)
    assert '硬件：A6000' in folded_body
    if expected:
        assert 'Ours-30K' in folded_body
        assert '表中口径：FPS · Ours-30K' not in folded_body
        assert '原表测量：Benchmark / Ours-30K：FPS 134' in folded_references
        assert visible_answer_character_count(folded) < visible_answer_character_count(new)
    else:
        assert render_report(folded) == render_report(old)

    from services.deep_research.reporting import conversation_summary

    conclusion = {'claimId': 'joint', 'kind': 'inference', 'text': '两篇的速度测试条件尚未对齐。',
                  'evidenceRefs': ['E1'], 'conditions': {}}
    summary = conversation_summary([claim, conclusion], 'complete', evidence=folded['evidence'],
                                   presentation_version=4, comparison_layout=folded['comparisonCells'])
    assert summary.index(conclusion['text']) < summary.index(claim['text'])
    assert '硬件：A6000' in summary
    assert ('原表测量：Benchmark / Ours-30K：FPS 134' in summary) is not expected


@pytest.mark.parametrize('baseline, after, prose, expected', [
    ('3D-GS [16]', '45MB', 'Benchmark 相比3D-GS行，Ours的存储从734降至45MB。', ''),
    ('3D-GS [16]', '45KB', 'Benchmark 相比3D-GS行，Ours的存储从734降至45KB。', None),
    ('3D-GS [16]', '45MB', 'Benchmark 的存储从734降至45MB。', None),
    ('3D-GS [16]', '45MB', 'Benchmark 相比3D-GS*行，Ours的存储从734降至45MB。', None),
    ('3D-GS [16]', '45MB', 'Benchmark 相比3D-GS行，Ours的存储从7340降至45MB。', None),
])
def test_comparison_can_fold_shared_storage_units_for_exact_table_pair(baseline, after, prose, expected):
    from services.deep_research.comparison_measurement_display import refresh, shorten_repeated_measurements

    evidence = [{'evidenceId': 'E1', 'sourceWorkId': 'P1', 'sourceVersionId': 'v1',
                 'quote': f'Table row 2: {baseline} | 734MB\nTable row 3: Ours | {after}',
                 'tableData': {'groups': [['Benchmark', ['Size↓']]],
                               'rows': [[2, baseline, ['734MB']], [3, 'Ours', [after]]]}}]
    claim = refresh({
        'claimId': 'm', 'kind': 'reported', 'text': prose, 'evidenceRefs': ['E1'], 'conditions': {},
        'tableBindings': [
            {'evidenceId': 'E1', 'groupIndex': 0, 'rowNumber': row, 'metric': 'Size↓', 'value': value}
            for row, value in [(2, '734MB'), (3, after)]
        ],
    }, evidence)
    assert '734MB' in claim['conditions']['原表测量']
    before = deepcopy(claim)
    assert shorten_repeated_measurements(claim, evidence, omit_repeated_coordinates=True) is None
    assert shorten_repeated_measurements(claim, evidence, omit_repeated_coordinates=True,
                                        shared_units=True) == expected
    assert claim == before


def test_joint_example_rejects_a_mixed_table_pair_and_advice_rejects_reported_kind():
    from services.deep_research.comparison_wire import resolve_point

    plan, payload, registry = fixture()
    point = deepcopy(payload['answers'][0]['point'])
    evidence = list(plan['evidence'])
    target = {'evidenceIds': evidence, 'deliverable': 'matched_example'}
    source = point['evidenceRefs'][0]
    plan['evidence'][source]['quote'] += '\nTable row 7: Ours-7K | 160 | 6m25s'
    registry, _ = table_catalog(plan, {})
    pair = [key for key, cell in registry.items() if cell['binding']['evidenceId'] == source
            and cell['binding']['metric'] == 'FPS']
    assert len(resolve_point({**point, 'cellRefs': pair}, target, registry)['tableBindings']) == 2
    foreign = next(key for key, cell in registry.items() if cell['binding']['evidenceId'] != source)
    with pytest.raises(ValueError, match='one_matched_table_group'):
        resolve_point({**point, 'evidenceRefs': evidence, 'cellRefs': [pair[0], foreign]}, target, registry)
    with pytest.raises(ValueError, match='typed_table_cells'):
        resolve_point({**point, 'cellRefs': []}, target, registry)
    with pytest.raises(ValueError, match='requires_advice_kind'):
        resolve_point(point, {'evidenceIds': evidence, 'deliverable': 'conditional_advice'}, registry)

    advice = {'evidenceIds': evidence, 'deliverable': 'conditional_advice', 'deviceMemoryMeasurementEvidenceIds': []}
    point.update(kind='proposal', cellRefs=[])
    point['body']['prose']['text'] = '模型文件更小，因此显存受限时建议优先选择它。'
    with pytest.raises(ValueError, match='device_memory_test_first'):
        resolve_point(point, advice, registry)
    point['body']['prose']['text'] = '先实测同一场景下两种方法的峰值显存，再根据测量结果选择显存占用更低的方法。'
    assert resolve_point(point, advice, registry)['kind'] == 'proposal'
    point['body']['prose']['text'] += '模型更小，因此建议优先使用该方法。'
    with pytest.raises(ValueError, match='device_memory_test_first'):
        resolve_point(point, advice, registry)


def test_typed_memory_advice_compiles_a_method_neutral_measurement_rule():
    from services.deep_research.comparison_wire import resolve_point
    from services.deep_research.general_advice import device_memory_test_first

    target = {'deliverable':'conditional_advice','evidenceIds':['E1'],'deviceMemoryMeasurementEvidenceIds':[],
              'decisionMode':'measure_both_before_recommending_either'}
    point = {'kind':'proposal','body':{'deviceMemoryAdvice':'measure_then_choose'},
             'evidenceRefs':['E1'],'cellRefs':[]}
    copy = deepcopy(point)
    compiled = resolve_point(point, target, {})
    assert compiled['evidenceRefs'] == ['E1'] and compiled['tableBindings'] == []
    assert device_memory_test_first(compiled['body']['prose']['text'])
    assert point == copy
    with pytest.raises(ValueError, match='invalid_joint_device_memory_advice'):
        resolve_point(point, {**target,'decisionMode':None}, {})
    with pytest.raises(ValueError, match='invalid_joint_device_memory_advice'):
        resolve_point({**point,'body':{**point['body'],'winner':'one method'}}, target, {})
    with pytest.raises(ValueError, match='invalid_answer_source_permission'):
        resolve_point({**point,'evidenceRefs':['foreign']}, target, {})


@pytest.mark.parametrize('literal_scope', [False, True])
def test_device_memory_scope_uses_literal_role_when_planner_drops_gpu_qualifier(literal_scope):
    from services.deep_research.comparison_wire import resolve_point

    plan = {'cells': [], 'roles': {'choice': {'kind': 'joint', 'sourceAliases': ['P1', 'P2'],
        'question': 'Recommend a choice for memory-limited deployment.',
        'requestExcerpt': '给出显存受限时的有条件选择建议'}},
        'jointDeliverables': {'choice': [{'kind': 'conditional_advice',
            'requirement': 'Recommend a choice for memory-limited deployment.'}]},
        'evidence': {'E1': {'source': 'P1', 'quote': 'The stored model is small.', 'accessLevel': 'fulltext'}},
        'structuredTestFirst': True, 'literalMemoryAdviceScope': literal_scope}
    target, = targets(plan)
    point = {'kind': 'proposal', 'body': {'deviceMemoryAdvice': 'measure_then_choose'},
             'evidenceRefs': ['E1'], 'cellRefs': []}
    if literal_scope:
        assert resolve_point(point, target, {})['kind'] == 'proposal'
    else:
        with pytest.raises(ValueError, match='invalid_joint_device_memory_advice'):
            resolve_point(point, target, {})


def test_paired_example_requires_explicit_same_platform_marker_and_cited_note():
    from services.deep_research.comparison_wire import resolve_point

    plan, payload, _ = fixture()
    plan['pairedProtocolNotes'] = True
    source = plan['evidence']['E1']
    source['quote'] += '\nTable row 7: Ours-7K | 160 | 6m25s\nTable row 9: Ours-30K * | 145 | 42m'
    source['tableData']['rows'].append([9, 'Ours-30K *', ['145', '42m']])
    plan['evidence']['E3'] = {'evidenceId':'E3', 'source':'P1', 'obligations':[],
                            'quote':'We re-trained the baseline on our platform, with results marked by ∗.'}
    point = deepcopy(payload['answers'][0]['point'])
    registry, catalog = table_catalog(plan, {})
    assert catalog[0]['matchedProtocol'] == {'rowNumber':9,'noteEvidenceId':'E3'}
    fps = {cell['binding']['rowNumber']: ref for ref, cell in registry.items()
           if cell['binding']['evidenceId']=='E1' and cell['binding']['metric']=='FPS'}
    target = {'evidenceIds': ['E1','E3'], 'deliverable':'matched_example'}
    for refs, pair in [(['E1','E3'], [7, 8]), (['E1'], [7, 9])]:
        with pytest.raises(ValueError, match='marked_baseline_and_protocol_note'):
            resolve_point({**point,'evidenceRefs':refs,'cellRefs':[fps[i] for i in pair]}, target, registry)
    result = resolve_point({**point,'evidenceRefs':['E1','E3'],'cellRefs':[fps[7],fps[9]]},target,registry)
    assert [row['rowNumber'] for row in result['tableBindings']] == [7, 9]
    typed = {**point, 'evidenceRefs':['E1','E3'], 'cellRefs':[fps[7],fps[9]],
             'body':{'tableExample':'selected_cells'}}
    selectable = {**target, 'exampleMode':'server_renders_selected_cells'}
    rendered = resolve_point(typed, selectable, registry, measurement_display=True)
    prose = rendered['body']['prose']
    assert '表注说明' in prose['text'] and 'P1' not in prose['text']
    assert 'Ours-7K：FPS 160' in prose['conditions']['原表测量']
    assert 'Ours-30K *：FPS 145' in prose['conditions']['原表测量']
    scoped = resolve_point(typed, {**selectable,'scopedExampleText':True}, registry, measurement_display=True)
    assert scoped['body']['prose']['text'].startswith('以下是原表同一数据组中的对照结果。')
    assert '两种' in prose['text'] and '两种' not in scoped['body']['prose']['text']
    assert scoped['tableBindings'] == rendered['tableBindings'] and scoped['evidenceRefs'] == rendered['evidenceRefs']
    assert scoped['body']['prose']['conditions'] == prose['conditions']
    bounded = resolve_point(typed, {**selectable,'scopedExampleText':2}, registry, measurement_display=True)
    assert '其他数据组或设置不在这组对照范围内' in bounded['body']['prose']['text']
    assert bounded['tableBindings'] == scoped['tableBindings'] and bounded['evidenceRefs'] == scoped['evidenceRefs']
    assert bounded['body']['prose']['conditions'] == prose['conditions']
    with pytest.raises(ValueError, match='marked_baseline_and_protocol_note'):
        resolve_point({**typed, 'evidenceRefs':['E1']}, selectable, registry, measurement_display=True)
    with pytest.raises(ValueError, match='invalid_structured_table_example'):
        resolve_point(typed, target, registry, measurement_display=True)
    plan['evidence']['E3']['quote'] = 'The baseline was not re-trained on our platform, with results marked by ∗.'
    assert 'matchedProtocol' not in table_catalog(plan, {})[1][0]
    plan['evidence']['E3']['quote'] = 'We re-trained the baseline on our platform, with results marked by ∗.'
    plan['evidence']['E3']['source'] = 'P2'
    assert 'matchedProtocol' not in table_catalog(plan, {})[1][0]


def test_matched_pair_choice_binds_one_group_and_exact_note_without_guessing():
    from services.deep_research.comparison_stage_generation import bind_stage_point
    from services.deep_research.comparison_wire import example_pairs

    table = {'evidenceId':'E1', 'matchedProtocol':{'rowNumber':9,'noteEvidenceId':'E2'},
             'groups':[['Group A',['FPS']],['Group B',['FPS']]],
             'rows':[[8,'Baseline',[['V1','99'],['V2','88']]],
                     [9,'Baseline *',[['V3','100'],['V4','90']]],
                     [10,'Compressed',[['V5','140'],['V6','130']]]]}
    assert example_pairs([table], ['E1']) == {}
    pairs = example_pairs([table], ['E1','E2'])
    assert [pair['cellRefs'] for pair in pairs.values()] == [['V3','V5'],['V4','V6']]
    raw = {'kind':'reported','body':{'tableExample':'B1'},'evidenceRefs':[],'cellRefs':[]}
    assert bind_stage_point(raw, pairs) == {'kind':'reported','body':{'tableExample':'selected_cells'},
                                             'evidenceRefs':['E1','E2'],'cellRefs':['V3','V5']}
    assert raw['body']=={'tableExample':'B1'} and not raw['cellRefs']
    for changed in ({'body':{'tableExample':'B3'}}, {'cellRefs':['V1']}, {'evidenceRefs':['E2']}):
        with pytest.raises(ValueError, match='stage_matched_example_pair'):
            bind_stage_point({**raw,**changed}, pairs)


def test_boundary_accepts_only_setting_refs_already_explicitly_cited_by_the_point():
    from services.deep_research.comparison_stage_generation import bind_stage_point

    setting = {'subject':'Original','attribute':'hardware','value':'A6000'}
    boundary = {'observedSettings':[{**setting,'evidenceRefs':['E1']}],'notEstablished':[]}
    raw = {'kind':'inference','body':{'boundary':boundary},'evidenceRefs':['E1','E2'],'cellRefs':[]}
    assert bind_stage_point(raw, None) is raw
    normalized = bind_stage_point(raw, None, setting_references=True)
    assert normalized['body']['boundary']['observedSettings'] == [setting]
    assert normalized['evidenceRefs']==['E1','E2'] and boundary['observedSettings'][0]['evidenceRefs']==['E1']
    assert bind_stage_point(raw, None, setting_references=True, protocol_settings_only=True) == normalized
    measured = {**setting,'attribute':'FPS','value':'120','evidenceRefs':['E1']}
    with pytest.raises(ValueError, match='stage_boundary_repeats_benchmark'):
        bind_stage_point({**raw,'body':{'boundary':{**boundary,'observedSettings':[measured]}}}, None,
                         setting_references=True, protocol_settings_only=True)
    boundary['observedSettings'][0]['evidenceRefs']=['E3']
    with pytest.raises(ValueError, match='stage_boundary_setting_evidence'):
        bind_stage_point(raw, None, setting_references=True)


def _display_fixture():
    from services.deep_research.comparison_wire import goal_catalog
    plan, payload, registry = fixture()
    plan['answerWireVersion'] = 2
    plan['measurementDisplayVersion'] = 1
    reverse = {row['obligationId']: ref for ref, row in goal_catalog(plan).items()}
    for row in payload['answers']:
        row['goalRefs'] = [reverse[key] for key in row.pop('obligationIds')]
    return plan, payload, registry


def test_server_cell_conditions_are_visible_without_rewriting_or_approving_prose():
    from services.deep_research.comparison_measurement_display import CONDITION
    from services.deep_research.table_bindings import validate_table_bindings
    from services.deep_research.reporting import display_conditions
    plan, payload, _ = _display_fixture()
    before = deepcopy((plan, payload))
    draft = compile_cells(payload, plan, max_claims=10)
    claim = decode(draft['report']['claims'][0], reasoning=True)
    assert claim['text'] == payload['answers'][0]['point']['body']['prose']['text']
    assert claim['conditions'][CONDITION] == 'Benchmark / Ours-30K：FPS 134'
    assert 'FPS 134' in display_conditions(claim['conditions'])
    evidence = {**plan['evidence']['E1'], 'evidenceId': 'E1'}
    assert validate_table_bindings(claim, [evidence]) is None
    assert not draft['answerWireAudit']['scientificApproval']
    assert (plan, payload) == before


@pytest.mark.parametrize('mutation', ['wrong_value', 'foreign_cell', 'reserved_key'])
def test_display_never_repairs_bad_values_or_grants_source_permission(mutation):
    from services.deep_research.comparison_measurement_display import CONDITION
    from services.deep_research.table_bindings import validate_table_bindings
    plan, payload, registry = _display_fixture()
    point = payload['answers'][0]['point']
    if mutation == 'wrong_value':
        point['body']['prose']['text'] = 'Ours-30K FPS 999。'
    elif mutation == 'foreign_cell':
        point['cellRefs'] = [k for k, v in registry.items() if v['source'] == 'P2'][:1]
    else:
        point['body']['prose']['conditions'][CONDITION] = 'invented'
    draft = compile_cells(payload, plan, max_claims=10)
    if mutation == 'wrong_value':
        claim = decode(draft['report']['claims'][0], reasoning=True)
        assert validate_table_bindings(claim, [plan['evidence']['E1']]) == 'unbound_table_measurement'
        assert '999' in claim['text']  # Never silently edited to the bound 134.
    else:
        assert draft['layout'][0]['unresolved']
        assert len(draft['report']['claims']) == 1
        assert draft['answerWireAudit']['errors']


def test_display_does_not_create_measurements_or_modify_other_authored_branches():
    from services.deep_research.comparison_measurement_display import attach
    point = {'body': {'prose': {'text': 'Qualitative explanation', 'conditions': {'hardware': 'GPU'}}}}
    assert attach(point, []) == point
    for branch in ('boundary', 'reasoning'):
        value = {'body': {branch: {'premise': 'A', 'consequence': 'B'}}}
        assert attach(value, [{'not': 'a selected table cell'}]) == value


def test_historical_wire_keeps_same_compilation_and_new_display_requires_explicit_opt_in():
    plan, payload, _ = fixture()
    old = compile_cells(payload, plan, max_claims=10)
    assert all('原表测量' not in c['body']['prose']['conditions'] for c in old['report']['claims'])
    plan['measurementDisplayVersion'] = 1
    with pytest.raises(ValueError, match='local-goal'):
        compile_cells(payload, plan, max_claims=10)
    plan['measurementDisplayVersion'] = True
    with pytest.raises(ValueError, match='version'):
        compile_cells(payload, plan, max_claims=10)


def test_exact_condition_display_still_requires_independent_semantic_verdict():
    plan, payload, _ = _display_fixture()
    claim = decode(compile_cells(payload, plan, max_claims=10)['report']['claims'][0], reasoning=True)
    q = plan['evidence']['E1']['quote']
    ev = make_evidence({'workId': 'a', 'versionId': 'a-v1', 'contentHash': 'hash', 'accessLevel': 'fulltext'},
        q, q, location={}, obligation_ids=['method'])
    ev.update(evidenceId='E1', tableData=plan['evidence']['E1']['tableData'])
    checker = Mock(return_value=[])
    result = verify_claims([claim], [ev], checker, table_references_version=4)
    assert checker.call_count == 1 and not result['accepted']


def test_new_run_display_policy_is_strict_and_historical_records_remain_disabled():
    from services.deep_research.comparison_measurement_display import enabled
    r = {'comparisonPlanningContractVersion': 6, 'comparisonReviewBatchContractVersion': 2,
         'state': {'outputKind': 'paper_comparison'}}
    assert not enabled(r)
    assert enabled({**r, 'comparisonAuthoringContractVersion': 1})
    assert enabled({**r, 'comparisonAuthoringContractVersion': 2})
    assert not enabled({**r, 'comparisonAuthoringContractVersion': True})
    assert not enabled({**r, 'comparisonPlanningContractVersion': 5, 'comparisonAuthoringContractVersion': 1})
    for kind in ('experiment_design', 'claim_verification', 'reading_summary', None):
        assert not enabled({**r, 'comparisonAuthoringContractVersion': 1, 'state': {'outputKind': kind}})


def test_catalog_only_exposes_quoted_rows_and_references_change_with_source_version():
    plan, _, registry = fixture(); before = deepcopy(plan)
    assert len(registry)==4 and all(v['binding']['rowNumber']==8 for v in registry.values())
    _, catalog = table_catalog(plan,{})
    assert all([r[0] for r in table['rows']]==[8] for table in catalog)
    assert table_catalog(plan,{})[0]==registry and plan==before
    plan['sources']['P1']['versionId']='a-v2'
    new,_=table_catalog(plan,{})
    assert not {k for k,v in new.items() if v['source']=='P1'} & {k for k,v in registry.items() if v['source']=='P1'}


@pytest.mark.parametrize('mutation',['unknown','uncited','manual_binding','duplicate_ref','prose_leak','wrong_goal','conflicting_null'])
def test_invalid_answer_is_isolated_and_never_silently_corrected(mutation):
    plan, payload, registry = fixture(); row=payload['answers'][0]; point=row['point']
    if mutation=='unknown': point['cellRefs']=['Vunknown']
    elif mutation=='uncited': point['cellRefs']=[k for k,v in registry.items() if v['source']=='P2'][:1]
    elif mutation=='manual_binding': point['tableBindings']=[{'rowNumber':7,'value':'134'}]
    elif mutation=='duplicate_ref': point['cellRefs']*=2
    elif mutation=='prose_leak': point['body']['prose']['text']=point['cellRefs'][0]
    elif mutation=='wrong_goal': row['obligationIds']=['foreign']
    else: row['unresolved']=True
    before=deepcopy(payload);draft=compile_cells(payload,plan,max_claims=10)
    assert draft['layout'][0]['unresolved'] and not draft['layout'][0]['claimIds']
    assert len(draft['report']['claims'])==1  # Unaffected joint answer still receives ordinary review.
    assert draft['answerWireAudit']['errors'] and payload==before


@pytest.mark.parametrize('mutation',['duplicate','foreign','old_envelope'])
def test_target_identity_cannot_be_guessed_or_replayed_as_a_different_wire(mutation):
    plan,payload,_=fixture()
    if mutation=='duplicate':payload['answers'].append(deepcopy(payload['answers'][0]))
    elif mutation=='foreign':payload['answers'][0]['targetId']='foreign'
    else:payload={'cells':[],'conclusions':[]}
    with pytest.raises(ValueError):compile_cells(payload,plan,max_claims=10)


def test_missing_targets_stay_unresolved_and_do_not_erase_other_answers():
    plan,payload,_=fixture();payload['answers']=payload['answers'][:1]
    draft=compile_cells(payload,plan,max_claims=10)
    assert len(draft['report']['claims'])==1
    assert any(e['reason']=='missing_answer_target' for e in draft['answerWireAudit']['errors'])
    assert {'fairness','choice'}<=set(draft['unresolvedObligationIds'])


def test_shared_packet_must_be_owned_by_the_citing_source():
    plan,_,_=fixture();packet=plan['evidence']['E1'].pop('tableData')
    plan['evidence']['E1']['tableDataRef']='T1'
    with pytest.raises(ValueError,match='source-local'):
        table_catalog(plan,{'T1':{'source':'P2','tableData':packet}})
    registry,_=table_catalog(plan,{'T1':{'source':'P1','tableData':packet}})
    assert any(v['binding']['evidenceId']=='E1' for v in registry.values())


def test_valid_table_reference_never_approves_invented_prose_values():
    plan,payload,_=fixture();payload['answers'][0]['point']['body']['prose']['text']='Ours-30K FPS 999。'
    draft=compile_cells(payload,plan,max_claims=10)
    claim=decode(draft['report']['claims'][0],reasoning=True)
    q=plan['evidence']['E1']['quote']
    ev=make_evidence({'workId':'a','versionId':'a-v1','contentHash':'hash','accessLevel':'fulltext'},
                     q,q,location={},obligation_ids=['method']);ev['evidenceId']='E1'
    ev['tableData']=plan['evidence']['E1']['tableData'];checker=Mock(return_value=[])
    result=verify_claims([claim],[ev],checker,table_references_version=4)
    assert not result['accepted'] and result['rejected']
    checker.assert_not_called()


@pytest.mark.parametrize('text,normalizes',[
    ('训练时间41分33秒。', True), ('训练时间41 minutes 33 seconds。', True),
    ('训练时间41分34秒。', False), ('训练时间2433秒。', False), ('训练时间41米33秒。', False)])
def test_duration_spelling_requires_the_exact_whole_bound_sequence(text, normalizes):
    from services.deep_research.table_bindings import normalize_bound_duration_spelling
    plan,payload,registry=fixture()
    ref=next(k for k,v in registry.items() if v['binding']['evidenceId']=='E1' and v['binding']['metric']=='Train')
    point=payload['answers'][0]['point'];point['cellRefs']=[ref];point['body']['prose']['text']=text
    claim=decode(compile_cells(payload,plan,max_claims=10)['report']['claims'][0],reasoning=True)
    q=plan['evidence']['E1']['quote']
    e=make_evidence({'workId':'a','versionId':'a-v1','contentHash':'hash','accessLevel':'fulltext'},
                    q,q,location={},obligation_ids=['method']);e.update(evidenceId='E1',tableData=plan['evidence']['E1']['tableData'])
    normalized=normalize_bound_duration_spelling(text,claim,[e])
    assert ('41m33s' in normalized)==normalizes
    claim['tableBindings'][0]['rowNumber']=7
    assert normalize_bound_duration_spelling(text,claim,[e])==text


def test_duration_equivalence_only_reaches_independent_review_in_new_policy():
    from services.deep_research.verification import precheck_claims
    plan,payload,registry=fixture()
    ref=next(k for k,v in registry.items() if v['binding']['evidenceId']=='E1' and v['binding']['metric']=='Train')
    point=payload['answers'][0]['point'];point['cellRefs']=[ref]
    point['body']['prose']['text']='Benchmark上的Ours-30K训练时间41分33秒。'
    claim=decode(compile_cells(payload,plan,max_claims=10)['report']['claims'][0],reasoning=True)
    q=plan['evidence']['E1']['quote']
    e=make_evidence({'workId':'a','versionId':'a-v1','contentHash':'hash','accessLevel':'fulltext'},
                    q,q,location={},obligation_ids=['method']);e.update(evidenceId='E1',tableData=plan['evidence']['E1']['tableData'])
    kw={'table_references_version':4,'quantity_spelling_version':5}
    assert precheck_claims([claim],[e],**kw)['rejected'][0]['reason']=='numeric_mismatch'
    assert precheck_claims([claim],[e],bound_duration_spelling=True,**kw)['candidates']
    checker=Mock(return_value=[])
    result=verify_claims([claim],[e],checker,bound_duration_spelling=True,**kw)
    assert checker.call_count==1 and not result['accepted']  # No semantic verdict, no publication.
    claim['tableBindings'][0]['rowNumber']=7
    assert precheck_claims([claim],[e],bound_duration_spelling=True,**kw)['rejected']


def test_facade_selects_duration_policy_only_for_new_comparison_run(tmp_path):
    from services.deep_research.facade import ResearchFacade
    from services.deep_research.repository import DeepResearchRepository
    plan,payload,registry=fixture()
    ref=next(k for k,v in registry.items() if v['binding']['evidenceId']=='E1' and v['binding']['metric']=='Train')
    payload['answers'][0]['point'].update(cellRefs=[ref],body={'prose':{
        'text':'Benchmark上的Ours-30K训练时间41分33秒。','conditions':{}}})
    claim=decode(compile_cells(payload,plan,max_claims=10)['report']['claims'][0],reasoning=True)
    q=plan['evidence']['E1']['quote']
    e=make_evidence({'workId':'a','versionId':'a-v1','contentHash':'hash','accessLevel':'fulltext'},
                    q,q,location={},obligation_ids=['method']);e.update(evidenceId='E1',tableData=plan['evidence']['E1']['tableData'])
    repo=DeepResearchRepository(tmp_path/'unit-policy.sqlite3');repo.initialize()
    facade=ResearchFacade(repo,lambda **_:None,llm_client=object(),comparison_cells_version=1,comparison_review_batch_version=1)
    try:
        r,_=facade.create({'workspaceTaskId':'t','operationKey':'k','question':QUESTION,'deferStart':True},start_async=False)
        assert r['comparisonPlanningContractVersion']==6
        assert r['comparisonAuthoringContractVersion']==16
        with pytest.raises(ValueError, match='Immutable run field'):
            repo.update_run(r['runId'], lambda value: {**value, 'comparisonAuthoringContractVersion': 1})
        old={**r,'runId':'old','taskId':'old','idempotencyKey':'old','comparisonPlanningContractVersion':3}
        repo.create_run(old)
        check=Mock(return_value=[])
        assert not facade._get_verify_claims('old')([claim],[e],check)['accepted']
        check.assert_not_called()
        assert not facade._get_verify_claims(r['runId'])([claim],[e],check)['accepted']
        check.assert_called_once()  # Only reaches independent review; still not accepted.
    finally:facade.shutdown()


def _exercise_real_synthesis_node(tmp_path, profile):
    from services.deep_research.graph import make_synthesize_node
    from services.deep_research.repository import DeepResearchRepository
    from services.deep_research.shared_strings import unpack
    from services.deep_research.nested_tables import unpack as untables
    from test_deep_research_comparison_intent import record
    plan,_,_=fixture();r=record()
    r.update(runId='wire-r',taskId='wire-t',idempotencyKey='wire-k',status='running',
             question=QUESTION+'向新手解释。',comparisonPlanningContractVersion=profile,
             comparisonReviewBatchContractVersion=2,comparisonJointReportsContractVersion=3,
             audienceRewriteContractVersion=9,audienceMappedSourceContractVersion=5,audienceFirstContractVersion=1,
             materials=[{'materialId':v['workId'],'title':v['title']} for v in plan['sources'].values()])
    ev=[]
    for wire in plan['evidence'].values():
        owner=plan['sources'][wire['source']]
        q=wire['quote'];e=make_evidence({**owner,'contentHash':'hash','accessLevel':'fulltext'},
                                       q,q,location={},obligation_ids=wire['obligations'])
        e['tableData']=wire['tableData'];ev.append(e)
    r['state'].update(outputKind='paper_comparison',plan=[{'itemId':'p','obligations':plan['requirements']}],evidence=ev)
    repo=DeepResearchRepository(tmp_path/'wire.sqlite3');repo.initialize();repo.create_run(r)
    sent=[]
    def update(rid,fn,**kw):return repo.update_run(rid,fn,**kw)
    def invoke(rid,node,prompt,options,**kw):
        assert node=='synthesize'  # No separate audience rewrite of the same comparison.
        sent.append(prompt)
        packet=json.JSONDecoder().raw_decode(prompt.split('Exact question obligations, source permissions, unchanged quotations/context, and visible typed cells:\n',1)[1])[0]
        data=untables(unpack(packet)) if set(packet)=={'strings','value'} else packet
        field = 'goalRefs' if profile == 5 else 'obligationIds'
        answers=[{'targetId':t['targetId'],field:[],'point':None} for t in data['targets']]
        table=data['tableCatalog'][0];ref=table['rows'][0][2][0][0]
        answers[0][field] = ['G1'] if profile == 5 else ['method']
        if profile == 5:
            assert data['targets'][0]['goalChoices'][0] == {'goalRef': 'G1', 'question': plan['requirements'][0]['question']}
            assert data['targets'][0]['paper'] == 'Paper A'
        answers[0].update(point={'kind':'reported',
            'body':{'prose':{'text':'Ours-30K FPS 134。','conditions':{}}},
            'evidenceRefs':[table['evidenceId']],'cellRefs':[ref],'detailLevel':'fulltext'})
        return {'content':json.dumps({'answers':answers}),'finishReason':'stop'}
    result=make_synthesize_node(invoke,update)({'run_id':'wire-r'})
    saved=repo.require_run('wire-r')['state']
    assert 'report_version_id' in result and len(sent)==1
    assert 'requested reader in this FIRST draft' in sent[0]
    assert saved['comparisonAuthoring']['readerExpression']=='first_draft'
    assert len(saved['reportBody']['claims'])==1 and 'audienceRewrite' not in saved
    assert saved['reportBody']['claims'][0]['tableBindings'][0]['rowNumber']==8
    assert not saved.get('verifiedReport')
    from services.deep_research.comparison_presentation import metadata
    assert metadata(saved['comparisonCellDraft']).get('checkOutputShapeVersion') == (1 if profile==5 else None)


def test_real_synthesis_node_compiles_uniform_wire_and_authors_for_reader_once(tmp_path):
    _exercise_real_synthesis_node(tmp_path, 4)


def test_real_synthesis_node_uses_readable_goal_choices_for_new_profile(tmp_path):
    _exercise_real_synthesis_node(tmp_path, 5)


def test_short_goal_references_restore_only_explicit_frozen_goals():
    from services.deep_research.comparison_wire import goal_catalog
    plan, payload, _ = fixture()
    plan['answerWireVersion'] = 2
    refs = {row['obligationId']: ref for ref, row in goal_catalog(plan).items()}
    for row in payload['answers']:
        row['goalRefs'] = [refs[oid] for oid in row.pop('obligationIds')]
    draft = compile_cells(payload, plan, max_claims=10)
    assert draft['answerWireAudit']['version'] == 2 and not draft['answerWireAudit']['errors']
    assert draft['report']['claims'][0]['obligationIds'] == ['method']
    assert draft['report']['claims'][1]['obligationIds'] == ['fairness']
    payload['answers'][0]['goalRefs'] = ['method']  # No guessing a raw ID into a short reference.
    draft = compile_cells(payload, plan, max_claims=10)
    assert draft['layout'][0]['unresolved'] and len(draft['report']['claims']) == 1


def test_short_reference_from_a_foreign_goal_is_not_accepted_as_a_local_one():
    from services.deep_research.comparison_wire import goal_catalog
    plan, payload, _ = fixture()
    plan['answerWireVersion'] = 2
    refs = {row['obligationId']: ref for ref, row in goal_catalog(plan).items()}
    for row in payload['answers']:
        row['goalRefs'] = [refs[oid] for oid in row.pop('obligationIds')]
    plan['cells'][0]['allowedObligationIds'] = ['cost']
    draft = compile_cells(payload, plan, max_claims=10)
    assert draft['layout'][0]['unresolved'] and len(draft['report']['claims']) == 1
    assert draft['answerWireAudit']['errors'][0]['reason'] == 'invalid_answer_target_goals'


def test_advice_metric_transition_requires_both_exact_cells_and_display_conditions():
    from services.deep_research.table_bindings import validate_comparison_measurements
    evidence = [{'evidenceId':'E1', 'quote':'Table row 1: Baseline | 0.815\nTable row 2: Ours | 0.806',
                 'tableData':{'groups':[['Benchmark',['SSIM']]],
                              'rows':[[1,'Baseline',['0.815']],[2,'Ours',['0.806']]]}}]
    claim = {'claimId':'c', 'kind':'proposal', 'evidenceRefs':['E1'],
             'text':'建议权衡：Benchmark上Baseline与Ours的SSIM从0.815降至0.806。', 'tableBindings':[]}
    assert validate_comparison_measurements(claim,evidence) == 'missing_table_bindings'
    claim['tableBindings'] = [{'evidenceId':'E1','rowNumber':1,'groupIndex':0,'metric':'SSIM','value':'0.815'}]
    assert validate_comparison_measurements(claim,evidence) == 'unbound_table_measurement'
    claim['tableBindings'].append({'evidenceId':'E1','rowNumber':2,'groupIndex':0,'metric':'SSIM','value':'0.806'})
    assert validate_comparison_measurements(claim,evidence) is None
    claim['text'] = claim['text'].replace('Benchmark上','')
    assert validate_comparison_measurements(claim,evidence) == 'table_condition_not_displayed'


def test_new_embedded_measurement_policy_tracks_current_output_and_preserves_legacy(tmp_path):
    from unittest.mock import patch
    from services.deep_research.facade import ResearchFacade
    from services.deep_research.repository import DeepResearchRepository
    repo = DeepResearchRepository(tmp_path/'measurement-policy.sqlite3'); repo.initialize()
    facade = ResearchFacade(repo, lambda **_:None, llm_client=object(),
                            comparison_cells_version=1, comparison_review_batch_version=1)
    try:
        r,_ = facade.create({'workspaceTaskId':'t','operationKey':'k','question':QUESTION,'deferStart':True},start_async=False)
        with patch('services.deep_research.verification.verify_claims',return_value={}) as check:
            verifier = facade._get_verify_claims(r['runId'])
            verifier([],[])
            assert 'comparison_embedded_measurements' not in check.call_args.kwargs
            repo.update_run(r['runId'],lambda row:{**row,'state':{**row['state'],'outputKind':'paper_comparison'}})
            verifier([],[])  # Closure created before the brief still reads the current output kind.
            assert check.call_args.kwargs['comparison_embedded_measurements'] is True
            old = {**r,'runId':'old4','taskId':'old4','idempotencyKey':'old4',
                   'comparisonPlanningContractVersion':4,'state':{'outputKind':'paper_comparison'}}
            repo.create_run(old)
            facade._get_verify_claims('old4')([],[])
            assert 'comparison_embedded_measurements' not in check.call_args.kwargs
            with pytest.raises(ValueError):
                repo.update_run('old4',lambda row:{**row,'comparisonPlanningContractVersion':5})
            repo.update_run(r['runId'],lambda row:{**row,'state':{**row['state'],'outputKind':'experiment_design'}})
            verifier([],[])
            assert 'comparison_embedded_measurements' not in check.call_args.kwargs
    finally:
        facade.shutdown()


@pytest.mark.parametrize('kind', ['proposal', 'suggestion', 'inference'])
def test_embedded_table_measurements_cannot_use_advice_or_inference_to_waive_bindings(kind):
    plan, payload, _ = fixture()
    point = next(row for row in payload['answers'] if row['targetId']=='joint_fairness')['point']
    point.update(kind=kind, cellRefs=[])
    point['body'] = {'prose': {'text': '建议采用Benchmark上的Ours-30K，因为其FPS为134。', 'conditions': {}}}
    claim = decode(next(c for c in compile_cells(payload, plan, max_claims=10)['report']['claims']
                        if c['kind']==kind), reasoning=True)
    q = plan['evidence']['E1']['quote']
    e = make_evidence({'workId':'a','versionId':'a-v1','contentHash':'hash','accessLevel':'fulltext'},
                      q, q, location={}, obligation_ids=['method'])
    e.update(evidenceId='E1', tableData=plan['evidence']['E1']['tableData'])
    checker = Mock(return_value=[{'claimId':claim['claimId'], 'status':'passed'}])
    result = verify_claims([claim], [e], checker, table_references_version=4,
                           comparison_embedded_measurements=True)
    assert not result['accepted'] and result['rejected'][0]['reason'] in {'missing_table_bindings', 'table_condition_not_displayed'}
    checker.assert_not_called()
    claim['tableBindings'] = [{'evidenceId':'E1','rowNumber':8,'groupIndex':0,'metric':'FPS','value':'134'}]
    missing_verdict = Mock(return_value=[])
    result = verify_claims([claim], [e], missing_verdict, table_references_version=4,
                           comparison_embedded_measurements=True)
    assert not result['accepted']  # Exact cells only reach independent review.
    missing_verdict.assert_called_once()
    claim['tableBindings'][0]['rowNumber'] = 7
    checker.reset_mock()
    result = verify_claims([claim], [e], checker, table_references_version=4,
                           comparison_embedded_measurements=True)
    assert not result['accepted']
    checker.assert_not_called()
