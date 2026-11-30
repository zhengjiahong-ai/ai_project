from copy import deepcopy
from unittest.mock import Mock

import pytest

from services.deep_research.contracts import DeepResearchError
from services.deep_research.extraction import make_batched_extract_node
from services.deep_research.source_passages import spans, MAX_PASSAGE_BYTES, projection
from services.deep_research.selection import surrounding_context
from services.deep_research.repository import DeepResearchRepository
from services.deep_research.verification import make_evidence
from test_deep_research_extraction import setup
from test_deep_research_adaptive_extraction import activate


def fixture(tmp_path, reads=None, **markers):
    repo, old = setup(tmp_path)
    repo = activate(repo, adaptiveExtractionContractVersion=3, **markers)
    repo.update_run('r', lambda r:{**r,'state':{**r['state'],'evidence':[]}})
    if reads is not None:
        repo.update_run('r', lambda r:{**r,'state':{**r['state'],'readResults':reads}})
    invoke = Mock(side_effect=AssertionError('No model transcription allowed'))
    return repo, invoke, old


def node(repo, invoke, scope=lambda *_:True):
    return make_batched_extract_node(invoke, make_evidence, scope, repo.update_run)


def test_named_intervention_protection_requires_the_owned_literal_definition():
    from services.deep_research import experiment_protocol_sources as protocol

    question = 'Compare Random Erasing and label smoothing in a factorial design.'
    method = {'question': question, 'requiredSources': ['augment', 'smoothing']}
    materials = [{'materialId': 'augment', 'title': 'Random Erasing Data Augmentation', 'contentHash': 'ra'},
                 {'materialId': 'smoothing', 'title': 'When Does Label Smoothing Help?', 'contentHash': 'ls'}]
    run = {'question': question, 'materials': materials, 'state': {'plan': [{'obligations': [method]}]}}
    assert protocol.query_roles(run, question, 'augment') == ()
    run[protocol.INTERVENTION_MARKER] = 1
    owners = protocol.intervention_owners(run)
    assert protocol.query_roles(run, question, 'augment') == ('random_erasing',)
    assert protocol.query_roles(run, question, 'smoothing') == ('label_smoothing',)
    assert protocol.query_roles(run, question, 'unrelated') == ()
    rectangle = ('Random Erasing is conducted with a certain probability. It randomly selects a rectangle region '
                 'and fills its pixels with random values, after sampling the aspect ratio.')
    lead = {'sourceId': 'background', 'text': 'An unrelated summary.', 'accessLevel': 'fulltext'}
    spare = {**lead, 'sourceId': 'spare'}
    passage = {**lead, 'sourceId': 'operation', 'text': rectangle}
    assert protocol.include_passages([lead, spare], [passage], ('random_erasing',), 2) == [lead, passage]
    damaged = {**passage, 'pdfId': 'augment', 'contentHash': 'ra', 'location': {'page': 3, 'offset': 100},
               'text': '\ufffd Earlier prose. ' + rectangle}
    assert protocol.has_passage([damaged], 'random_erasing')
    assert not protocol.has_passage([damaged], 'random_erasing', precise_interventions=True)
    precise, = protocol.intervention_pdf_passages([damaged], ('random_erasing',))
    assert precise['text'] == rectangle[:-1]
    assert precise['location']['offset'] == 100 + damaged['text'].index(rectangle)
    assert protocol.has_passage([precise], 'random_erasing', precise_interventions=True)
    assert protocol.intervention_pdf_passages(
        [{**damaged, 'text': rectangle.replace('fills', '\ufffd fills')}], ('random_erasing',)) == []
    quote = 'Use soft targets that are a weighted average of the hard targets and the uniform distribution over labels.'
    row = {'evidenceId': 'correct', 'ownerMaterialId': 'smoothing', 'contentHash': 'ls',
           'quote': quote, 'accessLevel': 'fulltext', 'location': {'pageResolution': 'exact'},
           'verification': {'literal': 'passed'}, 'obligationIds': ['methods']}
    wrong_version = {**row, 'evidenceId': 'old', 'contentHash': 'old'}
    wrong_source = {**row, 'evidenceId': 'duplicate', 'ownerMaterialId': 'augment', 'contentHash': 'ra'}
    assert protocol.intervention_bundles([wrong_version, wrong_source, row], {'methods': method},
                                         owners, materials) == [
        {'evidenceIds': ['correct'], 'literalQuotesSufficient': True}]


def test_raw_passages_keep_all_sources_and_are_not_semantically_approved(tmp_path):
    repo, invoke, reads = fixture(tmp_path)
    before = deepcopy(repo.require_run('r')['budget'])
    result = node(repo,invoke)({'run_id':'r'})
    saved=repo.require_run('r'); evidence=saved['state']['evidence']
    assert len(evidence)==3 and result['extraction_pending'] is False
    for e,source in zip(evidence,reads):
        assert e['quote']==e['sourceContext']==source['pages'][0]['text']
        assert e['conditions']=={} and e['verification']=={'literal':'passed','semantic':'unchecked'}
        assert (e['sourceWorkId'],e['sourceVersionId'],e['contentHash'])==(source['workId'],source['versionId'],source['contentHash'])
    invoke.assert_not_called(); assert saved['budget']==before
    assert not repo.list_calls('r')


@pytest.mark.parametrize(('version', 'source_version', 'repeat', 'whole'), [
    (8, 'v1', 1, True),
    (7, 'v1', 1, True),
    (6, 'v1', 1, False),
    (7, 'v2', 1, False),
    (7, 'v1', 12, False),
])
def test_short_local_method_quote_keeps_all_steps_in_one_exact_evidence_row(
        tmp_path, version, source_version, repeat, whole):
    text = ('Generate a second image by homography. Map the pixel centers forward. '
            'Map them back with the inverse. Discretize both directions. Discard non-bijective pairs. ') * repeat
    reads = [{'sourceId': 'method', 'workId': 'paper', 'ownerMaterialId': 'paper',
              'versionId': source_version, 'contentHash': 'hash', 'accessLevel': 'fulltext',
              'text': text, 'obligationIds': ['o'], 'pages': [{'page': 4, 'text': text}],
              'location': {'page': 4, 'sectionRole': 'method', 'matchedPdfMethodPassage': True}}]
    repo, invoke, _ = fixture(tmp_path, reads, localSectionContextContractVersion=version,
                              materials=[{'materialId': 'paper', 'versionId': 'v1', 'contentHash': 'hash'}])
    extract_node = node(repo, invoke)
    extract_node({'run_id': 'r'})
    evidence = repo.require_run('r')['state']['evidence']
    assert ''.join(row['quote'] for row in evidence) == text
    assert (len(evidence) == 1) is whole
    if whole:
        row, = evidence
        assert row['location']['page'] == 4
        assert (row['location']['sourcePassageStart'], row['location']['sourcePassageEnd']) == (0, len(text))
        assert row['verification'] == {'literal': 'passed', 'semantic': 'unchecked'}
    extract_node({'run_id': 'r'})
    assert repo.require_run('r')['state']['evidence'] == evidence
    invoke.assert_not_called()
    if version == 8:
        from services.deep_research.section_context import prioritize_pdf_methods

        saved = repo.require_run('r')
        saved['state'].update(readResults=[], sources=reads)
        saved['state']['plan'][0]['obligations'][0]['requiredSources'] = ['paper']
        _, bundles = prioritize_pdf_methods(evidence, [], [], saved)
        assert any(b['evidenceIds'] == [row['evidenceId']] for b in bundles)
        for field, changed in [('contentHash', 'other'), ('text', text + 'Changed.'), ('obligationIds', ['other'])]:
            modified = deepcopy(saved)
            modified['state']['sources'][0][field] = changed
            assert prioritize_pdf_methods(evidence, [], [], modified) == ([], [])
        modified = deepcopy(saved)
        entry, = modified['state']['sourcePassageExtraction']['entries'].values()
        entry['evidenceDigest'] = 'changed'
        assert prioritize_pdf_methods(evidence, [], [], modified) == ([], [])


@pytest.mark.parametrize('text',['中文原文。'*1700,'A complete clause. '*900,'x'*10001,'🦊'*1200],ids=['chinese','english','longword','emoji'])
def test_partition_keeps_every_character_and_never_splits_utf8_characters(text):
    ranges=list(spans(text)); pieces=[text[a:b] for a,b in ranges]
    assert ''.join(pieces)==text
    assert all(0<len(p.encode('utf8'))<=MAX_PASSAGE_BYTES for p in pieces)
    assert ranges[0][0]==0 and ranges[-1][1]==len(text)
    assert all(a[1]==b[0] for a,b in zip(ranges,ranges[1:]))


def test_sentence_groups_preserve_decimal_values_and_pdf_line_wraps():
    text='First value is 3.14 and its\nline wraps. Second rule. Third rule. Fourth rule.'
    pieces=[text[a:b] for a,b in spans(text)]
    assert pieces==['First value is 3.14 and its\nline wraps. Second rule. Third rule.',' Fourth rule.']


def test_literal_dataset_summary_does_not_separate_the_target_row_from_column_names(tmp_path):
    caption = 'Table 3: Evaluation scope across splits.'
    table = '\n'.join([caption, 'Data Subset # Datasets # Series Usage Baselines',
                       *[f'Split {name} 12 1,336 in-domain Native, Average, and a seasonally adjusted baseline.'
                         for name in 'ABCDEF'],
                       'Evaluation B 19 29,003 zero-shot Lag model'])
    assert len(list(spans(table))) > 1
    location = {'page': 4, 'section': 'Table 3', 'literalDatasetTable': True}
    reads = [{'sourceId': 'literal', 'workId': 'paper', 'ownerMaterialId': 'paper',
              'versionId': 'v1', 'contentHash': 'hash', 'accessLevel': 'fulltext',
              'text': table, 'obligationIds': ['o'], 'pages': [{'text': table, **location}],
              'location': location}]
    repo, invoke, _ = fixture(tmp_path, reads, literalDatasetTableNavigationVersion=1)
    node(repo, invoke)({'run_id': 'r'})
    evidence, = repo.require_run('r')['state']['evidence']
    assert evidence['quote'] == table
    assert evidence['verification'] == {'literal': 'passed', 'semantic': 'unchecked'}
    assert not evidence.get('tableData')
    invoke.assert_not_called()


def test_index_wrapper_is_metadata_not_quoted_body_or_context(tmp_path):
    repo,invoke,reads=fixture(tmp_path);source=reads[0]
    source.update(title='Exact title',location={'page':3,'section':'Method'},ownerMaterialId='owner',
        publicationIdentity={'revision':'v1'})
    body='The exact operative rule preserves the complete quoted source sentence.'
    prefix='Paper: Exact title\n\nSection: Method\n\nContent:\n'
    source['pages']=[{'text':prefix+body}]
    repo.update_run('r',lambda r:{**r,'state':{**r['state'],'readResults':[source]}})
    node(repo,invoke)({'run_id':'r'});e=repo.require_run('r')['state']['evidence'][0]
    assert e['quote']==body and e['sourceContext']==prefix+body
    assert e['location']['sourcePassageStart']==e['sourceQuoteStart']==len(prefix)
    assert e['ownerMaterialId']=='owner' and e['sourcePublicationIdentity']=={'revision':'v1'}
    assert 'Paper:' not in str(surrounding_context(e))


def test_repeated_quote_uses_its_recorded_occurrence_and_rejects_invalid_offsets():
    quote='Identical repeated clause.';source='FIRST '+quote+' MIDDLE '+quote+' LAST'
    e={'quote':quote,'sourceContext':source,'sourceQuoteStart':source.rindex(quote)}
    context=surrounding_context(e)
    assert 'MIDDLE' in context['before'] and context['after'].endswith(' LAST')
    for change in ({'sourceQuoteStart':True},{'sourceQuoteStart':999},{'sourceContextStart':999}):
        assert surrounding_context({**e,**change})=={}


def test_every_long_passage_part_is_saved_without_dropping_tail(tmp_path):
    repo,invoke,reads=fixture(tmp_path);text='Complete sentence about a training operation. '*240
    reads[0]['pages'][0]['text']=text
    repo.update_run('r',lambda r:{**r,'state':{**r['state'],'readResults':[reads[0]]}})
    node(repo,invoke)({'run_id':'r'});rows=repo.require_run('r')['state']['evidence']
    assert ''.join(e['quote'] for e in rows)==text and len(rows)>1
    assert all(text[e['sourceQuoteStart']:e['sourceQuoteStart']+len(e['quote'])]==e['quote'] for e in rows)
    assert len({e['evidenceId'] for e in rows})==len(rows)


def test_snapshot_denial_or_late_source_denial_keeps_no_partial_evidence(tmp_path):
    repo,invoke,_=fixture(tmp_path)
    for scope in (lambda *_:False, lambda _,work:work!='p1'):
        with pytest.raises(DeepResearchError,match='范围核对'):node(repo,invoke,scope)({'run_id':'r'})
        assert repo.require_run('r')['state']['evidence']==[]
    class Scope:
        def validate_materials(self,run,works):return False
        def __call__(self,*_):pytest.fail('Use the full snapshot')
    with pytest.raises(DeepResearchError):node(repo,invoke,Scope())({'run_id':'r'})
    invoke.assert_not_called()


def test_resume_reuses_exact_rows_and_detects_journal_or_source_tampering(tmp_path):
    repo,invoke,_=fixture(tmp_path);node(repo,invoke)({'run_id':'r'});old=repo.require_run('r')['state']
    repo=DeepResearchRepository(repo.db_path);repo.initialize()
    node(repo,invoke)({'run_id':'r'});assert repo.require_run('r')['state']==old
    for target in ('quote','sourceQuoteStart','conditions','journal'):
        modified=deepcopy(old)
        if target=='journal':next(iter(modified['sourcePassageExtraction']['entries'].values()))['input']['quote']='forged'
        else:modified['evidence'][0][target]={'changed':True} if target=='conditions' else 'forged'
        repo.update_run('r',lambda r:{**r,'state':modified})
        with pytest.raises(DeepResearchError,match='已改变'):node(repo,invoke)({'run_id':'r'})
    invoke.assert_not_called()


def test_runtime_page_location_factory_can_normalize_and_resume_without_relocating(tmp_path):
    from services.deep_research.located_evidence import located_evidence_factory
    repo,invoke,reads=fixture(tmp_path)
    repo.update_run('r',lambda r:{**r,'materials':[{'materialId':s['workId']} for s in reads]})
    class Local:
        calls=0
        def load_pages(self,work):
            self.calls+=1
            if self.calls>3:pytest.fail('Saved evidence must not be relocated on resume')
            return None,[]
    local=Local();factory=located_evidence_factory(repo,'r',local)
    run=make_batched_extract_node(invoke,factory,lambda *_:True,repo.update_run)
    run({'run_id':'r'});before=deepcopy(repo.require_run('r')['state'])
    assert all(e['location']['pageResolution']=='unresolved' and 'page' not in e['location'] for e in before['evidence'])
    assert all('page' in entry['input']['location'] for entry in before['sourcePassageExtraction']['entries'].values())
    run({'run_id':'r'})
    assert repo.require_run('r')['state']==before and local.calls==3
    invoke.assert_not_called()


def test_old_failed_page_normalization_contract_is_not_reinterpreted(tmp_path):
    from services.deep_research.located_evidence import located_evidence_factory
    repo,reads=setup(tmp_path);repo=activate(repo,adaptiveExtractionContractVersion=2)
    repo.update_run('r',lambda r:{**r,'materials':[{'materialId':s['workId']} for s in reads]})
    class Local:
        def load_pages(self,_):return None,[]
    factory=located_evidence_factory(repo,'r',Local());invoke=Mock()
    run=make_batched_extract_node(invoke,factory,lambda *_:True,repo.update_run)
    run({'run_id':'r'});old=deepcopy(repo.require_run('r')['state'])
    with pytest.raises(DeepResearchError,match='非页码身份'):run({'run_id':'r'})
    assert repo.require_run('r')['state']==old


def test_required_source_and_metadata_access_do_not_acquire_permission(tmp_path):
    repo,invoke,reads=fixture(tmp_path)
    repo.update_run('r',lambda r:{**r,'state':{**r['state'],'plan':[{'itemId':'i','obligations':[
        {'obligationId':'o','question':'exact material','requiredSources':['p0']}]}]}})
    reads[0]['accessLevel']='metadata'
    repo.update_run('r',lambda r:{**r,'state':{**r['state'],'readResults':reads}})
    node(repo,invoke)({'run_id':'r'});assert repo.require_run('r')['state']['evidence']==[]


def test_only_visible_parser_established_table_rows_gain_table_data(tmp_path):
    repo,invoke,reads=fixture(tmp_path)
    source=reads[0];source['tableData']={'groups':[['dataset',['Metric']]], 'rows':[[1,'ours',['3']],[2,'other',['7']]]}
    source['pages']=[{'text':'Table row 1: ours | 3\nA literal description of the table.'}]
    repo.update_run('r',lambda r:{**r,'state':{**r['state'],'readResults':[source]}})
    node(repo,invoke)({'run_id':'r'});e=repo.require_run('r')['state']['evidence'][0]
    assert e['tableData']['rows']==[[1,'ours',['3']]]


def test_prose_partition_never_loses_a_parser_established_table_row(tmp_path):
    repo,invoke,reads=fixture(tmp_path)
    source=reads[0];value='3'*3100
    source['tableData']={'groups':[['dataset',['Metric']]],'rows':[[1,'ours',[value]]]}
    row='Table row 1: ours | '+value
    source['pages']=[{'text':'Original preface.\n'+row+'\nOriginal tail.'}]
    repo.update_run('r',lambda r:{**r,'state':{**r['state'],'readResults':[source]}})
    node(repo,invoke)({'run_id':'r'})
    evidence=repo.require_run('r')['state']['evidence']
    assert any(e['quote']==row and e.get('tableData',{}).get('rows')==[[1,'ours',[value]]] for e in evidence)


def test_new_goal_merges_obligations_without_changing_source_or_claiming_relevance(tmp_path):
    repo,invoke,_=fixture(tmp_path);node(repo,invoke)({'run_id':'r'})
    original=deepcopy(repo.require_run('r')['state']['evidence'])
    repo.update_run('r',lambda r:{**r,'state':{**r['state'],'plan':[{'itemId':'new','obligations':[
        {'obligationId':'new_goal','question':'A different question','requiredSources':['p0']}]}]}})
    node(repo,invoke)({'run_id':'r'});now=repo.require_run('r')['state']['evidence']
    assert len(now)==len(original) and all(projection(a)==projection(b) for a,b in zip(original,now))
    assert now[0]['obligationIds']==['o','new_goal'] and now[1]['obligationIds']==['o']
    assert now[0]['verification']['semantic']=='unchecked'


def test_wrong_wrapper_identity_and_capacity_fail_before_checkpoint(tmp_path,monkeypatch):
    repo,invoke,reads=fixture(tmp_path)
    reads[0].update(title='Real',location={'section':'Method'})
    reads[0]['pages']=[{'text':'Paper: Forged\n\nSection: Method\n\nContent:\nBody.'}]
    repo.update_run('r',lambda r:{**r,'state':{**r['state'],'readResults':reads}})
    with pytest.raises(DeepResearchError,match='包装'):node(repo,invoke)({'run_id':'r'})
    reads[0]['pages']=[{'text':'Actual original body.'}]
    repo.update_run('r',lambda r:{**r,'state':{**r['state'],'readResults':reads}})
    monkeypatch.setattr('services.deep_research.source_passages.MAX_UNITS',1)
    with pytest.raises(DeepResearchError,match='上限'):node(repo,invoke)({'run_id':'r'})
    assert repo.require_run('r')['state']['evidence']==[]


@pytest.mark.parametrize('final_authorized', [True, False])
def test_local_page_batch_rechecks_scope_before_its_only_evidence_checkpoint(tmp_path, final_authorized):
    from contextlib import contextmanager
    from services.deep_research.text_quality import guard
    repo, invoke, reads = fixture(tmp_path)
    exited = []
    def factory(*args, **kwargs):return make_evidence(*args, **kwargs)
    @contextmanager
    def batch():
        try:yield
        finally:exited.append(True)
    factory.physical_page_batch = batch
    factory = guard(factory, {'sourceGlyphContractVersion':1})
    class Scope:
        checks = 0
        def __call__(self, *args):pytest.fail('Use one whole-snapshot check at each boundary')
        def validate_materials(self, rid, owners):
            self.checks += 1
            assert set(owners) == {r['workId'] for r in reads}
            return True if self.checks == 1 else final_authorized
    scope = Scope()
    extractor = make_batched_extract_node(invoke, factory, scope, repo.update_run)
    if final_authorized:
        extractor({'run_id':'r'})
        assert len(repo.require_run('r')['state']['evidence']) == 3
    else:
        with pytest.raises(DeepResearchError, match='未保存'):extractor({'run_id':'r'})
        saved = repo.require_run('r')['state']
        assert saved['evidence'] == [] and 'sourcePassageExtraction' not in saved
    assert scope.checks == 2 and exited == [True]
    invoke.assert_not_called()
