import pytest

from services.deep_research.verification import make_evidence, precheck_claims, verify_claims
from services.deep_research.coverage import coverage_gaps, validate_plan


def source(level="fulltext"):
    return {"workId": "paper", "versionId": "v1", "contentHash": "hash", "accessLevel": level}


def evidence(level="fulltext"):
    return make_evidence(source(level), "15x reduction at 200 FPS", "Result: 15x reduction at 200 FPS.",
                         location={"page": 4}, obligation_ids=["o1"])


def claim(ev, text="15x reduction at 200 FPS", **kw):
    return {"claimId": "c1", "kind": "reported", "text": text, "evidenceRefs": [ev["evidenceId"]], **kw}


def passed(claims, _):
    return [{"claimId": item["claimId"], "status": "passed"} for item in claims]


def test_whitespace_only_quote_normalization():
    ev = make_evidence(source(), "15x\n reduction", "15x   reduction", location={}, obligation_ids=[])
    assert ev["verification"]["literal"] == "passed"
    with pytest.raises(ValueError):
        make_evidence(source(), "150x reduction", "15x reduction", location={}, obligation_ids=[])


def test_number_mismatch_cannot_be_overridden_by_model():
    ev = evidence()
    result = verify_claims([claim(ev, "150x reduction")], [ev], passed)
    assert not result["accepted"]
    assert result["rejected"][0]["reason"] == "numeric_mismatch"


@pytest.mark.parametrize('prefix', ['', 'arXiv:'])
@pytest.mark.parametrize('revision,body_number,owner_hash_matches,passes', [
    ('v1', '200', True, True),
    ('v2', '200', True, False),
    ('v1', '220', True, False),
    ('v1', '200', False, False),
])
def test_owned_pdf_arxiv_revision_is_an_identity_with_independent_numeric_checks(
        prefix, revision, body_number, owner_hash_matches, passes):
    from services.deep_research.publication_identity import from_verified_pages

    digest = 'a' * 64
    owner = digest + '.pdf'
    # An indexed passage has a chunk hash, distinct from the owned PDF hash.
    paper = {**source(), 'workId': owner, 'versionId': digest, 'contentHash': 'b' * 64}
    quote = 'The renderer runs at 200 FPS.'
    ev = make_evidence(paper, quote, quote, location={'page': 2}, obligation_ids=[])
    ev['ownerMaterialId'] = owner
    ev['sourcePublicationIdentity'] = from_verified_pages(
        {'contentHash': digest if owner_hash_matches else 'c' * 64},
        [{'page': 1, 'text': 'arXiv:2401.01234v1'}])
    draft = claim(ev, f'{prefix}2401.01234{revision} 报告速度为 {body_number} FPS。')
    result = precheck_claims([draft], [ev], quantity_spelling_version=28)
    assert bool(result['candidates']) is passes
    if not passes:
        assert result['rejected'][0]['reason'] == 'numeric_mismatch'


@pytest.mark.parametrize(('text', 'reason'), [
    ('arXiv:2401.01234v1 正文第5页 §3.3，连续层共享缓存。', None),
    ('On page 5 in Section 3.3, consecutive layers share the cache.', None),
    ('正文第10页 §3.3，连续层共享缓存。', 'uncited_source_locator'),
    ('正文第5页 §3.2，连续层共享缓存。', 'uncited_source_locator'),
    ('正文第5页 §3.3，缓存占用降低 50%。', 'numeric_mismatch'),
])
def test_explicit_locators_require_the_claims_own_pinned_fulltext(text, reason):
    paper = {**source(), 'workId': 'arxiv:2401.01234', 'versionId': 'arxiv:2401.01234v1'}
    quote = '3.3 Sharing the cache. Consecutive layers share the cache. See Section 3.2 and page 10.'
    ev = make_evidence(paper, quote, quote, location={'page': 5, 'section': '3.3 Sharing the cache'},
                       obligation_ids=['o1'])
    result = precheck_claims([claim(ev, text)], [ev], quantity_spelling_version=23)
    assert [error['reason'] for error in result['rejected']] == ([reason] if reason else [])
    assert bool(result['candidates']) is (reason is None)


def test_cited_nested_section_uses_the_parser_heading_path():
    paper = {**source(), 'workId': 'arxiv:2401.01234', 'versionId': 'arxiv:2401.01234v1'}
    quote = 'The verifier continues computing the remaining layers.'
    ev = make_evidence(paper, quote, quote, location={'page': 8, 'section': '4.3 Decoding / 4.3.2 Verification'},
                       obligation_ids=['o1'])
    verified = claim(ev, '正文第8页 §4.3.2，核验继续计算剩余的层。')
    misplaced = {**verified, 'claimId': 'c2', 'text': '正文第8页 §4.3.1，核验继续计算剩余的层。'}
    result = precheck_claims([verified, misplaced], [ev], quantity_spelling_version=23)
    assert result['candidates'] == [verified]
    assert result['rejected'][0]['unsupportedLocators'] == ['§4.3.1']


@pytest.mark.parametrize(('locator', 'same_work', 'reason'), [
    ('v3 表1及第5页', True, None),
    ('v3 表1及第6页', True, 'uncited_source_locator'),
    ('v3 第5–7页', True, 'uncited_source_locator'),
    ('v3 第5、7页', True, None),
    ('v3 第5、6页', True, 'uncited_source_locator'),
    ('arXiv:2401.01234v3 第5、7页', False, None),
    ('第5、7页', False, 'uncited_source_locator'),
    ('第5页', True, 'uncited_source_locator'),
    ('v3 第5页', False, 'uncited_source_locator'),
    ('arXiv:2401.01234v3 Table 1, p. 5', False, None),
    ('arXiv:2401.01234v4 第5页', True, 'uncited_source_locator'),
])
def test_comparison_locator_checks_the_pages_of_its_own_pinned_revision(locator, same_work, reason):
    from services.deep_research.publication_identity import from_verified_pages

    citations = []
    old_id = '2401.01234' if same_work else '2401.04321'
    for version, digest, page in [(old_id + 'v1', 'a' * 64, 6),
                                  ('2401.01234v3', 'b' * 64, 5), ('2401.01234v3', 'b' * 64, 7)]:
        owner = digest + '.pdf'
        publication = from_verified_pages({'contentHash':digest}, [{'page':1, 'text':'arXiv:'+version}])
        quote = 'Table 1. The model reports 80.3%.'
        evidence = make_evidence({**source(),'workId':owner,'versionId':digest,'contentHash':digest},
            quote,quote,location={'page':page,'pageResolution':'exact'},obligation_ids=[])
        citations.append({**evidence,'ownerMaterialId':owner,'sourcePublicationIdentity':publication})
    draft = claim(citations[0], f'两版报告准确率为80.3%（{locator}）。',
                  evidenceRefs=[row['evidenceId'] for row in citations])
    options = {'quantity_spelling_version':28, 'qualified_revision_locators':True}
    result = precheck_claims([draft],citations,**options)
    assert [row['reason'] for row in result['rejected']] == ([reason] if reason else [])
    assert bool(result['candidates']) is (reason is None)
    if reason is None:
        wrong = {**draft,'text':draft['text'].replace('80.3%', '84.2%')}
        assert precheck_claims([wrong],citations,**options)['rejected'][0]['reason']=='numeric_mismatch'
        legacy = precheck_claims([draft],citations,quantity_spelling_version=28)
        assert legacy['rejected'][0]['reason']=='numeric_mismatch'


@pytest.mark.parametrize(('locator', 'pages', 'statement', 'reason'), [
    ('第5–6页', [5, 6], 'The cache stores hidden states.', None),
    ('pp. 5-6', [5, 6], 'The cache stores hidden states.', None),
    ('第5–7页', [5, 7], 'The cache stores hidden states.', 'uncited_source_locator'),
    ('第5–7页', [5, 6], 'The cache stores hidden states.', 'uncited_source_locator'),
    ('第6–5页', [5, 6], 'The cache stores hidden states.', 'uncited_source_locator'),
    ('第5–6页', [5, 6], 'The cache saves 6 GB.', 'numeric_mismatch'),
    ('第5、7页', [5, 7], 'The cache stores hidden states.', None),
    ('第5，7页', [5, 6], 'The cache stores hidden states.', 'uncited_source_locator'),
    ('第5,7页', [5, 7], 'The cache saves 7 GB.', 'numeric_mismatch'),
])
def test_cited_page_range_requires_evidence_on_each_page(locator, pages, statement, reason):
    paper = {**source(), 'workId': 'arxiv:2407.14057', 'versionId': 'arxiv:2407.14057v1'}
    citations = [
        make_evidence(paper, quote, quote, location={'page': page, 'section': '3.2 Inference'},
                      obligation_ids=['o1'])
        for page, quote in zip(pages, ('The cache stores hidden states.', 'The decoder retrieves these states.'))
    ]
    draft = claim(citations[0], f'{statement} ({locator}, §3.2)',
                  evidenceRefs=[item['evidenceId'] for item in citations])
    result = precheck_claims([draft], citations, quantity_spelling_version=23)
    assert [error['reason'] for error in result['rejected']] == ([reason] if reason else [])
    assert bool(result['candidates']) is (reason is None)


def test_prose_edit_preserves_page_range_but_may_change_dash_style():
    from services.deep_research.answer_locators import changes_pinned_locators

    paper = {**source(), 'workId': 'arxiv:2407.14057', 'versionId': 'arxiv:2407.14057v1'}
    citations = [
        make_evidence(paper, quote, quote, location={'page': page}, obligation_ids=['o1'])
        for page, quote in [(5, 'Hidden states are cached.'), (6, 'Decoding retrieves them.')]
    ]
    original = claim(citations[0], '见第5–6页。', evidenceRefs=[item['evidenceId'] for item in citations])
    assert not changes_pinned_locators(original, {**original, 'text': '见第5-6页。'}, citations)
    assert changes_pinned_locators(original, {**original, 'text': '见第5页。'}, citations)


@pytest.mark.parametrize('revision,page,factor,reason', [
    ('v2', 7, 22, None),
    ('v3', 7, 22, 'uncited_source_locator'),
    ('v2', 9, 22, 'uncited_source_locator'),
    ('v2', 7, 25, 'numeric_mismatch'),
])
def test_owned_pdf_checks_edition_and_physical_page_separately_from_joined_training_factor(
        revision, page, factor, reason):
    from services.deep_research.publication_identity import from_verified_pages

    digest = 'a' * 64
    owner = digest + '.pdf'
    publication = from_verified_pages({'contentHash': digest}, [{'page': 1, 'text': 'arXiv:2410.12345v2'}])
    citations = []
    for text, chunk_hash in [('The model trains22× faster than the baseline.', 'b' * 64),
                             ('The comparison uses the test split.', 'c' * 64)]:
        ev = make_evidence({**source(), 'workId': owner, 'versionId': digest, 'contentHash': chunk_hash},
                           text, text, location={'page': 7, 'pageResolution': 'exact'}, obligation_ids=[])
        citations.append({**ev, 'ownerMaterialId': owner, 'sourcePublicationIdentity': publication})
    draft = claim(citations[0], f'训练比基线快{factor}倍（{revision}，第{page}页）。',
                  evidenceRefs=[item['evidenceId'] for item in citations])
    result = precheck_claims([draft], citations, quantity_spelling_version=23)
    assert [error['reason'] for error in result['rejected']] == ([reason] if reason else [])
    assert bool(result['candidates']) is (reason is None)


@pytest.mark.parametrize('text,quote,enabled,passes', [
    ('每隔8张照片取1张作为测试集', 'Taking every 8th photo for test.', True, True),
    ('每隔8张照片取一张测试', 'Taking every 8th photo for test.', True, True),
    ('每隔8张照片取1张作为测试集', 'Taking every 8th photo for test.', False, False),
    ('每隔9张照片取1张作为测试集', 'Taking every 8th photo for test. Table 9.', True, False),
    ('每隔8张照片取2张作为测试集', 'Taking every 8th photo for test.', True, False),
    ('每隔8张照片取1张作为测试集', 'Taking every 8th photo for training.', True, False),
    ('每隔8张照片取1张作为测试集，训练1轮', 'Taking every 8th photo for test.', True, False),
])
def test_test_image_ordinal_only_explains_the_count_of_this_sampling_clause(text, quote, enabled, passes):
    ev = make_evidence(source(), quote, quote, location={}, obligation_ids=[])
    result = precheck_claims([claim(ev, text)], [ev], quantity_spelling_version=24, test_image_sampling=enabled)
    assert bool(result['candidates']) is passes
    if not passes:
        assert result['rejected'][0]['reason'] == 'numeric_mismatch'


def test_chinese_numbers_and_conditions_are_checked_before_model_verdict():
    ev = evidence()
    assert verify_claims([claim(ev, '速度为999 FPS')], [ev], passed)['rejected'][0]['reason'] == 'numeric_mismatch'
    assert verify_claims([claim(ev, '速度为200 FPS', conditions={'压缩率': '999x'})], [ev], passed)['rejected'][0]['reason'] == 'numeric_mismatch'
    assert verify_claims([claim(ev, '速度为200 FPS')], [ev], passed)['accepted']


@pytest.mark.parametrize('text,enabled,accepted', [
    ('论文将 Bicycle 列为 Mip-NeRF360 数据集的一个场景。', True, True),
    ('论文将 Bicycle 列为 Mip-NeRF360 数据集的一个场景。', False, False),
    ('Mip-NeRF360 数据集总共只有一个场景。', True, False),
    ('论文将 Bicycle 列为 Mip-NeRF360 数据集的一个场景；共使用一个测试视图。', True, False),
    ('论文只在列为 Mip-NeRF360 数据集的一个场景中训练。', True, False),
])
def test_scene_membership_does_not_use_a_running_header_as_a_count(text, enabled, accepted):
    quote = 'Mip-NeRF360 scenes include Bicycle and Garden.'
    header = '3D Gaussian Splatting •1:7\n'
    ev = make_evidence(source(), quote, header + quote, location={'page': 7}, obligation_ids=[])
    result = precheck_claims([claim(ev, text)], [ev], quantity_spelling_version=24,
                            dataset_scene_membership=enabled,
                            numeric_context={ev['evidenceId']: [header]} if enabled else None)
    assert bool(result['candidates']) is accepted
    if not accepted:
        assert result['rejected'][0]['reason'] == 'numeric_mismatch'


def test_positive_sign_in_combined_conditions_preserves_numeric_identity():
    quote = 'At 66% pruning and 2 SH degrees, SSIM goes from 0.927 to 0.926.'
    ev = make_evidence(source(), quote, quote, location={}, obligation_ids=[])
    item = claim(ev, 'SSIM为0.926', conditions={'context': '66%剪枝+2阶SH'})
    assert verify_claims([item], [ev], passed)['accepted']
    for condition in ('66%剪枝+3阶SH', '66%剪枝-2阶SH'):
        wrong = {**item, 'conditions': {'context': condition}}
        assert verify_claims([wrong], [ev], passed)['rejected'][0]['reason'] == 'numeric_mismatch'
    # Matching numbers are insufficient without an independent semantic verdict.
    assert not verify_claims([item], [ev])['accepted']


def test_dimensional_method_name_is_not_a_measured_result():
    ev = make_evidence(source(), 'real-time (≥ 30 fps) at 1080p',
                       'We achieve real-time (≥ 30 fps) at 1080p.', location={}, obligation_ids=[])
    assert verify_claims([claim(ev, '3DGS在1080p达到≥30fps')], [ev], passed)['accepted']
    assert verify_claims([claim(ev, '3D-GS在1080p达到≥30fps')], [ev], passed)['accepted']
    assert not verify_claims([claim(ev, '3DGS达到300fps')], [ev], passed)['accepted']
    assert not verify_claims([claim(ev, '3DGS占用3MB')], [ev], passed)['accepted']


def test_evidence_preserves_original_context_without_promoting_it_to_quote():
    original = 'Supplementary experiment, synthetic scenes. We reach 200 FPS.'
    ev = make_evidence(source(), 'We reach 200 FPS.', original, location={}, obligation_ids=[])
    assert ev['sourceContext'] == original
    assert ev['quote'] == 'We reach 200 FPS.'


def test_selected_evidence_cannot_establish_absence_in_the_whole_paper():
    ev = evidence()
    result = verify_claims([claim(ev, '论文未给出具体数值')], [ev], passed)
    assert result['rejected'][0]['reason'] == 'absence_not_established'
    result = verify_claims([claim(ev, '当前取得片段没有报告动态场景结果', kind='inference')], [ev], passed)
    assert result['accepted']


@pytest.mark.parametrize('text', ['论文未提供动态场景验证', '论文没有涉及跨硬件评测', 'The paper does not report dynamic results',
                               '摘要中未包含实验数据', '摘要不包括实验数据', 'The abstract does not contain measurements'])
def test_other_definitive_absence_wording_requires_explicit_negative_evidence(text):
    ev = evidence()
    assert verify_claims([claim(ev, text, kind='inference')], [ev], passed)['rejected'][0]['reason'] == 'absence_not_established'


def test_abstract_cannot_establish_detailed_experimental_fact():
    ev = evidence("abstract")
    assert not verify_claims([claim(ev)], [ev], passed)["accepted"]
    assert verify_claims([claim(ev, detailLevel="abstract")], [ev], passed)["accepted"]


def test_linked_arxiv_identity_is_not_mistaken_for_a_measured_number():
    ev = {**evidence('abstract'), 'sourceWorkId': 'arxiv:2311.17245'}
    assert verify_claims([claim(ev, 'arXiv:2311.17245报告200 FPS', detailLevel='abstract')], [ev], passed)['accepted']
    assert not verify_claims([claim(ev, 'arXiv:2311.17245报告999 FPS', detailLevel='abstract')], [ev], passed)['accepted']


def test_versioned_arxiv_identity_is_exact_and_does_not_hide_measurements():
    ev = {**evidence(), 'sourceWorkId': 'arxiv:2311.17245', 'sourceVersionId': 'arxiv:2311.17245v4'}
    valid = claim(ev, '速度为200 FPS', conditions={'来源': '取得全文（arXiv:2311.17245v4）'})
    assert verify_claims([valid], [ev], passed)['accepted']
    for text in ('arXiv:2311.17245v5报告200 FPS', 'arXiv:2311.17245v40报告200 FPS',
                 'arXiv:2311.17245报告999 FPS', '2311.17245为性能数值'):
        assert not verify_claims([claim(ev, text)], [ev], passed)['accepted']
    assert not verify_claims([valid], [ev])['accepted']


def test_numbered_condition_labels_do_not_become_experimental_values():
    ev = evidence()
    valid = claim(ev, '达到200 FPS', conditions={'1': '固定评估条件', '2': {'3': ['200 FPS']}})
    assert verify_claims([valid], [ev], passed)['accepted']
    wrong = {**valid, 'conditions': {'1': '固定评估条件', '2': {'3': [999]}}}
    assert verify_claims([wrong], [ev], passed)['rejected'][0]['reason'] == 'numeric_mismatch'
    assert not verify_claims([valid], [ev])['accepted']


def test_quantitative_condition_keys_are_still_checked():
    ev = evidence()
    invalid = claim(ev, '达到200 FPS', conditions={'压缩率999x': '该测试设置'})
    assert verify_claims([invalid], [ev], passed)['rejected'][0]['reason'] == 'numeric_mismatch'


def test_semantic_check_is_required_and_duplicate_verdict_fails_closed():
    ev = evidence()
    assert not verify_claims([claim(ev)], [ev])["accepted"]
    assert not verify_claims([claim(ev)], [ev], lambda c, e: passed(c, e) * 2)["accepted"]
    assert verify_claims([claim(ev)], [ev], passed)["accepted"]


def test_unknown_source_and_duplicate_claim_are_not_published():
    ev = evidence()
    invalid = {**claim(ev), "evidenceRefs": ["foreign"]}
    assert not verify_claims([invalid], [ev], passed)["accepted"]
    assert len(verify_claims([claim(ev), claim(ev)], [ev], passed)["rejected"]) == 1


def test_inference_requires_premises_proposal_is_separate():
    inferred = {"claimId": "i", "kind": "inference", "text": "may reduce bandwidth", "evidenceRefs": []}
    proposed = {"claimId": "p", "kind": "suggestion", "text": "Try 4 control groups", "evidenceRefs": []}
    result = verify_claims([inferred, proposed], [], passed)
    assert result["accepted"] == [{**proposed, "verification": "proposal"}]


def plan():
    return [{"itemId": "p1", "question": "compare", "obligations": [{"obligationId": "o1", "question": "mechanism"}]}]


def test_each_paper_retains_its_own_coverage_obligation():
    coverage = [{"obligationId": "o1", "sourceWorkId": "A", "state": "supported", "checked": True}]
    assert [g["sourceWorkId"] for g in coverage_gaps(plan(), coverage, ["A", "B"])] == ["B"]


def test_search_miss_is_unresolved_not_contradiction():
    coverage = [{"obligationId": "o1", "sourceWorkId": "A", "state": "unresolved", "checked": True}]
    assert coverage_gaps(plan(), coverage, ["A"])[0]["checked"]


def test_plan_rejects_cycles_and_missing_dependencies():
    assert validate_plan(plan())
    for dependency in ["p1", "absent"]:
        malformed = plan()
        malformed[0]["dependencies"] = [dependency]
        with pytest.raises(ValueError):
            validate_plan(malformed)
