from copy import deepcopy
import json
from urllib.parse import parse_qs,urlsplit
from unittest.mock import Mock

import pytest

from services.deep_research.coverage import validate_plan
from services.deep_research.external import AcademicAcquisition
from services.deep_research.graph import make_plan_node,make_acquire_node
from services.deep_research.repository import DeepResearchRepository
from services.deep_research.source_revisions import bind,explicit_revisions,normalize_plan
from services.deep_research_academic import AcademicPolicy,AcademicSourceClient
from test_deep_research_exact_discovery import atom


def plan(refs):
    return [{'itemId':'i','question':'Explain the mechanism','dependencies':[],
             'obligations':[{'obligationId':'o','question':'Explain the mechanism','requiredSources':refs}]}]


@pytest.mark.parametrize('reference',['arXiv:2406.01467v1','https://arxiv.org/abs/2406.01467v1',
    'https://arxiv.org/pdf/2406.01467v1.pdf','2406.01467v1','arxiv:astro-ph/0612345v2',
    '读arXiv:2406.01467v1的原文'])
def test_literal_revision_references_are_not_replaced_by_latest(reference):
    revisions=explicit_revisions('读取 '+reference+' 的原文。')
    assert len(revisions)==1 and list(revisions.values())[0][0].endswith(('v1','v2'))
    before=deepcopy(revisions)
    assert bind(list(revisions), '读取 '+reference+' 的原文。')==list(revisions.values())[0]
    assert revisions==before


@pytest.mark.parametrize('model_reference',['arxiv:2406.01467','arxiv:2406.01467v1','arxiv:2406.01467v2'])
def test_real_plan_then_acquisition_requests_the_literal_version(tmp_path,model_reference):
    question='读取 RaDe-GS（arXiv:2406.01467v1）的原文，解释其机制。'
    repo=DeepResearchRepository(tmp_path/'r.sqlite3');repo.initialize()
    repo.create_run({'runId':'r','taskId':'t','question':question,'exactDiscoveryContractVersion':2,
                     'sourcePolicy':{'mode':'external_only'},'materials':[], 'state':{'outputKind':'claim_verification'}})
    repo.begin_execution('r');generated=plan([model_reference]);before=deepcopy(generated)
    def update(rid,change,**kw):return repo.update_run(rid,change)
    invoke=Mock(return_value={'content':json.dumps(generated)})
    assert not make_plan_node(invoke,update,validate_plan)({'run_id':'r'}).get('error_code')
    saved=repo.require_run('r')
    assert saved['question']==question and saved['state']['plan'][0]['obligations'][0]['requiredSources']==['arxiv:2406.01467v1']
    assert saved['state']['planSourceRevisionNormalization']['requestedRevisions']=={'arxiv:2406.01467':['arxiv:2406.01467v1']}
    paths=[]
    def transport(host,path,limit):
        paths.append((host,path))
        return ('application/atom+xml',atom(['2406.01467v1','2406.01467v2'])) if host=='export.arxiv.org' else ('application/pdf',b'%PDF-frozen-fixture')
    client=AcademicSourceClient(AcademicPolicy(enabled=True,mode='external_only',allow_fulltext=True),transport)
    client._parse_fulltext=Mock(return_value=[{'page':1,'text':'The requested original method retains general Gaussian primitives and rasterizes depth and normal maps.'}])
    acquire=AcademicAcquisition(repo,repo.complete_call,client_factory=lambda _:client)
    make_acquire_node(lambda *_:pytest.fail('No local retrieval'),lambda *_:True,update,external_acquire=acquire)({'run_id':'r'})
    assert parse_qs(urlsplit(paths[0][1]).query)['id_list']==['2406.01467v1']
    assert paths[1]==('arxiv.org','/pdf/2406.01467v1')
    assert {s['versionId'] for s in repo.require_run('r')['state']['sources']}=={'arxiv:2406.01467v1'}
    assert generated==before and invoke.call_count==1


def test_acquisition_rechecks_literal_pin_when_target_is_unversioned(tmp_path):
    repo=DeepResearchRepository(tmp_path/'r.sqlite3');repo.initialize()
    repo.create_run({'runId':'r','taskId':'t','question':'Read arxiv:2308.04079v1','exactDiscoveryContractVersion':2,'sourcePolicy':{'mode':'external_only'}});repo.begin_execution('r')
    paths=[]
    def transport(host,path,limit):paths.append(path);return 'application/atom+xml',atom(['2308.04079v2'])
    client=AcademicSourceClient(AcademicPolicy(enabled=True,mode='external_only'),transport)
    result=AcademicAcquisition(repo,repo.complete_call,client_factory=lambda _:client)('r',[{'obligationId':'o','query':'mechanism','requiredSources':['arxiv:2308.04079']}])
    assert result==[] and len(paths)==1 and parse_qs(urlsplit(paths[0]).query)['id_list']==['2308.04079v1']


def test_multiple_revisions_and_empty_model_sources_preserve_explicit_inputs():
    question='Compare arxiv:2308.04079v1 and arxiv:2308.04079v3'
    assert bind(['arxiv:2308.04079'],question)==['arxiv:2308.04079v1','arxiv:2308.04079v3']
    result,audit=normalize_plan(plan([]),question,[],[])
    assert result[0]['obligations'][0]['requiredSources']==['arxiv:2308.04079v1','arxiv:2308.04079v3']
    with pytest.raises(ValueError):bind(['arxiv:2308.04079v2'],question)
    with pytest.raises(ValueError):normalize_plan(plan(['arxiv:2406.01467']),question,[],[])


def test_original_contract_keeps_its_saved_planning_behavior():
    record={'question':'Read arxiv:2308.04079v1','exactDiscoveryContractVersion':1,
            'sourcePolicy':{'mode':'external_only'},'materials':[],'state':{'outputKind':'claim_verification'}}
    def update(rid,change,**kw):
        nonlocal record
        record=change(record);return deepcopy(record)
    make_plan_node(Mock(return_value={'content':json.dumps(plan(['arxiv:2308.04079v1']))}),update,validate_plan)({'run_id':'r'})
    assert record['state']['plan'][0]['obligations'][0]['requiredSources']==['arxiv:2308.04079']
    assert 'planSourceRevisionNormalization' not in record['state']


def test_local_material_identity_is_never_relabelled_as_a_public_revision():
    original=plan(['local-content-hash'])
    result,_=normalize_plan(original,'Read arxiv:2406.01467v1',['local-content-hash'],['local-content-hash'])
    assert result==original


@pytest.mark.parametrize(('valid_header_hash', 'short_revision'), [
    pytest.param(True, False, id='True'),
    pytest.param(False, False, id='False'),
    pytest.param(True, True, id='shorthand-valid'),
    pytest.param(False, True, id='shorthand-invalid'),
])
def test_owned_revision_plan_uses_verified_headers_and_preserves_joint_obligation(
        tmp_path, valid_header_hash, short_revision):
    from services.deep_research.publication_identity import from_verified_pages

    updated_request = 'v3 的加速范围' if short_revision else '更新稿的加速范围'
    question = ('只读旧稿 arXiv:2308.04079v1 和更新稿 arXiv:2308.04079v3。'
                f'解释旧稿的训练条件和{updated_request}，两者是否矛盾？')
    materials = [{'materialId': digest + '.pdf', 'contentHash': digest, 'title': 'Same title',
                  'fileName': 'conflicting-name.pdf'} for digest in ('a' * 64, 'b' * 64)]
    versions = ['arxiv:2308.04079v1', 'arxiv:2308.04079v3']
    owners = [material['materialId'] for material in materials]
    headers = {owner: from_verified_pages(material, [{'page': 1, 'text': revision}])
               for owner, material, revision in zip(owners, materials, versions, strict=True)}
    if not valid_header_hash:
        headers[owners[1]]['contentHash'] = 'c' * 64
    generated = [{'itemId': 'i', 'question': '核对两份稿件', 'dependencies': [],
                  'obligations': [
                      {'obligationId': 'old', 'question': '解释旧稿的训练条件',
                       'requestExcerpt': '解释旧稿的训练条件', 'searchQuery': versions[0], 'requiredSources': owners},
                      {'obligationId': 'new', 'question': f'解释{updated_request}',
                       'requestExcerpt': updated_request, 'searchQuery': versions[1], 'requiredSources': owners},
                      {'obligationId': 'joint', 'question': '两者是否矛盾',
                       'requestExcerpt': '两者是否矛盾', 'requiredSources': owners},
                  ]}]
    repo = DeepResearchRepository(tmp_path / 'r.sqlite3')
    repo.initialize()
    repo.create_run({'runId': 'r', 'taskId': 't', 'question': question,
                     'ownedRevisionPlanningVersion': 3 if short_revision else 1,
                     'sourcePolicy': {'mode': 'task_only'}, 'materials': materials,
                     'state': {'outputKind': 'claim_verification'}})
    repo.begin_execution('r')
    invoke = Mock(return_value={'content': json.dumps(generated)})
    retrieve = Mock(side_effect=lambda query, owner, limit: (
        [{'pdfId': owner, 'publicationIdentity': headers[owner]}] if limit == 1 else []))
    def update(rid, change, **kw):
        return repo.update_run(rid, change)
    result = make_plan_node(invoke, update, validate_plan, retrieve_fn=retrieve,
                            scope_validator=lambda rid, owner: rid == 'r' and owner in owners)({'run_id': 'r'})
    assert not result.get('error_code')
    saved = repo.require_run('r')['state']
    scoped = [ob['requiredSources'] for ob in saved['plan'][0]['obligations']]
    assert scoped == ([[owners[0]], [owners[1]], owners] if valid_header_hash else [owners] * 3)
    assert ('Verified owned PDF revisions' in invoke.call_args.args[2]) is valid_header_hash
    assert ('planOwnedRevisionBinding' in saved) is valid_header_hash
    assert retrieve.call_count == 2


@pytest.mark.parametrize(('version', 'excerpt', 'query_versions', 'expected'), [
    (2, '核对 v3 表11的设备时延', (1,), False),
    (3, '核对 v3 表11的设备时延', (1,), True),
    (3, '核对 v3 表11的 NVIDIA V100 设备时延', (1,), True),
    (3, '核对 v3 表11的设备时延', (), False),
    (3, '核对 v3 表11的设备时延', (0, 1), False),
    (3, '核对 v3 与 v1 的设备时延', (1,), False),
    (3, '核对 v3 与 v5 的设备时延', (1,), False),
])
def test_owned_revision_binding_requires_unambiguous_query_for_standalone_revision(
        version, excerpt, query_versions, expected):
    from services.deep_research.owned_revision_planning import bind_obligations

    revisions = ['arxiv:2308.04079v1', 'arxiv:2308.04079v3']
    bindings = dict(zip(revisions, ['old.pdf', 'new.pdf'], strict=True))
    owners = list(bindings.values())
    question = f'只使用 {revisions[0]} 与 {revisions[1]}。{excerpt}。'
    obligation = {'obligationId': 'latency', 'question': excerpt, 'requestExcerpt': excerpt,
                  'searchQuery': ' '.join(revisions[index] for index in query_versions),
                  'requiredSources': owners}
    changes = bind_obligations([{'obligations': [obligation]}], question, bindings,
                               allow_short_revisions=version == 3)
    assert bool(changes) is expected
    assert obligation['requiredSources'] == (['new.pdf'] if expected else owners)


def test_multi_table_revision_windows_preserve_requested_row_caption_and_protocol():
    from services.deep_research.owned_revision_table_windows import LOCATION, include, targets

    owner = 'current.pdf'
    record = {'ownedRevisionTableWindowVersion': 1, 'sourcePolicy': {'mode': 'task_only'},
              'question': '核对两版表3及修订稿表11的时延',
              'state': {'planOwnedRevisionBinding': {'bindings': {'arxiv:2308.04079v1': 'old.pdf',
                                                                  'arxiv:2308.04079v3': owner}},
                        'plan': [{'obligations': [{'requiredSources': ['old.pdf', owner], 'searchQuery': 'Table 3'},
                                                  {'requiredSources': [owner], 'searchQuery': 'Table 11'}]}]}}
    assert targets(record, owner, 'Table 3 Table 11 Table 12') == {'3', '11'}
    assert targets(record, 'old.pdf', 'Table 11') == set()
    expanded = {**record, 'ownedRevisionTableWindowVersion': 2}
    assert targets(expanded, owner, 'arxiv:2308.04079v1 Table 3') == set()
    assert targets(expanded, owner, 'arxiv:2308.04079v3 Table 3') == {'3'}
    pages = [{'page': 7, 'text': ('Prior text\n' * 200 + 'Model # Params. Time\n'
                                  'CompactNet 2.3 M 7.28 ms\nTable 3: Mobile performance.\n'
                                  'Discussion. Another topic.\n')},
             {'page': 12, 'text': ('Model # Params. CPU GPU\nCompactNet 2.3 M 17.86 ms 0.62 ms\n'
                                   'Table 11: Timing by device. GPU uses batch 32.\n'
                                   '† Uses the alternate implementation.\nFigure 5: Unrelated.\n')}]
    material = {'materialId': owner, 'contentHash': 'a' * 64}
    windows = include([], pages, material, targets(record, owner, 'Table 3 Table 11'), 4)
    assert [window['location'][LOCATION] for window in windows] == ['3', '11']
    assert '7.28 ms' in windows[0]['text'] and 'Discussion' not in windows[0]['text']
    assert 'batch 32' in windows[1]['text'] and 'alternate implementation' in windows[1]['text']
    assert 'Figure 5' not in windows[1]['text'] and 'tableData' not in windows[1]
    assert not include([], [*pages, {**pages[0], 'page': 20}], material, {'3'}, 4)


@pytest.mark.parametrize(('header', 'expected_start'), [
    ('ModelEval Param FLOPs GPU', 'ModelEval Param FLOPs GPU'),
    ('description of corrup-Model #Params #FLOPs Clean', 'Model #Params #FLOPs Clean'),
    ('ordinary sentence about corrup-Model variables', None),
    ('ModelEvaluation is discussed here', None),
])
def test_revision_table_window_recognizes_glued_headers_without_promoting_prose(header, expected_start):
    from services.deep_research.owned_revision_table_windows import table_windows

    text = f'{header}\nCompactNet 2.3 M 0.45 G 12.3 ms\nTable 3: Device timing.\n'
    windows = table_windows([{'page': 4, 'text': text}], {'3'})
    if expected_start is None:
        assert windows == []
    else:
        window, = windows
        assert window['quote'].splitlines()[0] == expected_start
        assert text[window['offset']:].startswith(window['quote'])


def test_owned_additional_result_stays_in_the_requested_revision_and_section():
    from services.deep_research.section_result_passages import LOCATION, include, targets

    old, new = 'old.pdf', 'new.pdf'
    record = {'ownedSectionResultPassagesVersion': 1, 'sourcePolicy': {'mode': 'task_only'},
              'question': '比较两版表2。核对 v3 第4.3节另报的准确率和训练设置。',
              'state': {'planOwnedRevisionBinding': {'bindings': {'arxiv:2308.04079v1': old,
                                                                  'arxiv:2308.04079v3': new}}}}
    assert targets(record, old, 'Section 4.3 accuracy') == set()
    assert targets(record, new, 'Section 4.4 accuracy') == set()
    sections = targets(record, new, 'Section 4.3 accuracy')
    assert sections == {'4.3'}
    pages = [{'page': 5, 'text': '4.3 Image Classification\nThe table records 79.4% accuracy.'},
             {'page': 6, 'text': ('The initial run obtained 78.8%.\n'
                                   'We also train with distillation and achieve 81.1% top-1 accuracy.\n'
                                   '4.4 Robustness\nWe additionally report 88.2% on another test.')}]
    material = {'materialId': new, 'contentHash': 'b' * 64}
    row, = include([], pages, material, sections, 4)
    assert row['location'][LOCATION] == '4.3' and row['location']['page'] == 6
    assert row['text'] == 'We also train with distillation and achieve 81.1% top-1 accuracy.'
    assert pages[1]['text'][row['location']['offset']:].startswith(row['text'])
    assert include([], [{**pages[0], 'page': 4}, pages[1]], material, sections, 4) == []


def test_ambiguous_revision_shorthand_cannot_navigate_an_additional_result():
    from services.deep_research.section_result_passages import targets

    record = {'ownedSectionResultPassagesVersion': 1, 'sourcePolicy': {'mode': 'task_only'},
              'question': '核对 v3 第4.3节另报的准确率。', 'state': {'planOwnedRevisionBinding': {
                  'bindings': {'arxiv:2308.04079v3': 'a.pdf', 'arxiv:2408.04079v3': 'b.pdf'}}}}
    assert targets(record, 'a.pdf', 'Section 4.3 accuracy') == set()


def test_revision_table_windows_retain_long_rows_and_fused_following_header():
    from services.deep_research.owned_revision_table_windows import table_windows

    filler = ''.join(f'TestModel-{i} 30.1 20.2 6.3\n' for i in range(43))
    text = ('Model Top-1 FLOPs Latency\n' + filler + 'RequestedModel 56.4 19.3 0.88\n'
            'Table 3. Baseline reported values.\n' + 'Notes about the separate training setting.\n' * 14
            + 'The caption starts here.ModelParams Latency Top-1 Accuracy\n'
            'Params Latency Baseline Distilled\nRequestedModel 2.1 0.88 56.4 58.1\n'
            'Table 4. Results with distillation.\n')
    pages = [{'page': 9, 'text': text}]
    assert not table_windows(pages, {'3', '4'})
    baseline, distilled = table_windows(pages, {'3', '4'}, expanded=True)
    assert 'RequestedModel 56.4 19.3 0.88\nTable 3.' in baseline['quote']
    assert 'Table 4' not in baseline['quote'] and len(baseline['quote'].encode('utf8')) <= 1800
    assert distilled['quote'].startswith('ModelParams Latency Top-1 Accuracy')
    assert 'RequestedModel 2.1 0.88 56.4 58.1\nTable 4.' in distilled['quote']


@pytest.mark.parametrize('mode', ['owned', 'legacy', 'incorrect_revision', 'unrelated_scope'])
def test_revision_runtime_premises_keep_both_sources_without_filling_missing_evidence(mode):
    from services.deep_research.owned_revision_runtime_premises import prioritize
    from services.deep_research.publication_identity import from_verified_pages

    old, new = (letter * 64 + '.pdf' for letter in ('a', 'b'))
    question = ('分别核对旧稿的训练时长和新稿的加速倍数以及实验条件，两者是否矛盾？'
                '区分论文与软件版本。')
    revisions = {old: 'arxiv:2410.10001v1', new: 'arxiv:2410.10002v2'}
    plan = [{'obligations': [
        {'obligationId': 'older', 'requestExcerpt': '旧稿的训练时长', 'requiredSources': [old]},
        {'obligationId': 'newer', 'requestExcerpt': '新稿的加速倍数', 'requiredSources': [new]},
        {'obligationId': 'joint', 'requestExcerpt': '两者是否矛盾', 'requiredSources': [old, new]},
    ]}]
    record = {'ownedRevisionPlanningVersion': 1 if mode == 'legacy' else 2,
              'sourcePolicy': {'mode': 'task_only'},
              'state': {'plan': plan, 'planOwnedRevisionBinding': {
                  'bindings': {revision: owner for owner, revision in revisions.items()}
              }}}

    def evidence(owner, identity, quote, obligation, page, *, revision=None):
        digest = owner.removesuffix('.pdf')
        publication = from_verified_pages({'contentHash': digest},
                                          [{'page': 1, 'text': revision or revisions[owner]}])
        return {'sourceWorkId': owner, 'sourceVersionId': digest, 'ownerMaterialId': owner,
                'accessLevel': 'fulltext', 'evidenceId': identity, 'quote': quote,
                'sourcePublicationIdentity': publication, 'obligationIds': [obligation],
                'verification': {'literal': 'passed'}, 'location': {'page': page, 'pageResolution': 'exact'}}

    rows = [
        evidence(old, 'old-training', 'Training took 30 minutes on an NVIDIA A100 GPU.', 'older', 2),
        evidence(old, 'software', 'The write-up matches toolbox v2.4.1.', 'older', 1),
        evidence(new, 'new-training', 'We report 1.5× to 4× training speedup on an NVIDIA RTX A5000 GPU.',
                 'different' if mode == 'unrelated_scope' else 'newer', 3,
                 revision='arxiv:2410.10002v3' if mode == 'incorrect_revision' else None),
        evidence(new, 'distractor', 'A separate model is described in the appendix.', 'newer', 10),
    ]
    candidates = [rows[-1]]
    result, bundles = prioritize(rows, candidates, [], record, question)
    if mode != 'owned':
        assert result == candidates and bundles == []
        return
    assert {row['evidenceId'] for row in result[:3]} == {'old-training', 'software', 'new-training'}
    bundle, = bundles
    assert bundle['obligationId'] == 'joint'
    assert set(bundle['evidenceIds']) == {'old-training', 'software', 'new-training'}


def test_fulltext_identity_cannot_replace_successful_pinned_metadata(tmp_path):
    from services.deep_research.contracts import DeepResearchError
    repo=DeepResearchRepository(tmp_path/'r.sqlite3');repo.initialize()
    repo.create_run({'runId':'r','taskId':'t','question':'Read arxiv:2308.04079v1','exactDiscoveryContractVersion':2,'sourcePolicy':{'mode':'external_only'}});repo.begin_execution('r')
    client=AcademicSourceClient(AcademicPolicy(enabled=True,mode='external_only',allow_fulltext=True),lambda *_:('application/atom+xml',atom(['2308.04079v1'])))
    client.fetch_fulltext=Mock(return_value={'workId':'arxiv:2308.04079','versionId':'arxiv:2308.04079v2','arxivId':'2308.04079v2','accessLevel':'fulltext'})
    with pytest.raises(DeepResearchError,match='版本不一致'):
        AcademicAcquisition(repo,repo.complete_call,client_factory=lambda _:client)('r',[{'obligationId':'o','query':'mechanism','requiredSources':['arxiv:2308.04079v1']}])
    client.fetch_fulltext.assert_called_once_with('2308.04079v1')


@pytest.mark.parametrize('both_versions',[False,True])
def test_joint_readiness_does_not_conflate_two_revisions_of_the_same_work(both_versions):
    from services.deep_research.verification import make_evidence
    from test_deep_research_joint_assessment import fixture,Memory,execute,ready_response
    record=fixture();work='arxiv:2308.04079';versions=[work+'v1',work+'v3']
    evidence=[]
    for version in versions if both_versions else versions[1:]:
        quote='Reported method in '+version
        evidence.append(make_evidence({'workId':work,'versionId':version,'contentHash':version+'-hash','accessLevel':'fulltext'},quote,quote,location={'page':1},obligation_ids=[]))
    record['materials']=[];record['state']['sources']=[{'workId':work,'versionId':v} for v in versions]
    record['state']['evidence']=evidence
    for o,version in zip(record['state']['plan'][0]['obligations'],versions):o['requiredSources']=[version]
    memory=Memory(record)
    result=execute(memory,lambda run,node,prompt,options:ready_response(prompt))
    if both_versions:assert not result['gaps'] and result['stop_reason']=='covered'
    else:assert any(g['sourceWorkId']==versions[0] for g in result['gaps'])
