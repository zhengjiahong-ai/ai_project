from copy import deepcopy

import pytest

from services.deep_research.comparison_qualitative_table import candidates


@pytest.fixture
def paired_table():
    plan = {'requirements': [{'obligationId': 'result'}], 'roles': {}, 'evidence': {
        eid: {'accessLevel': 'fulltext'} for eid in ['E1', 'E2', 'E3']
    }, 'cells': [
        {'cellId': 'quality', 'axisTitle': '存储与画质', 'evidenceIds': ['E1', 'E2'],
         'obligationId': 'result', 'source': 'P1', 'question': '存储与画质'},
        {'cellId': 'speed', 'axisTitle': '渲染速度', 'evidenceIds': ['E1', 'E2'],
         'obligationId': 'result', 'source': 'P1', 'question': '渲染速度'},
    ]}
    metrics = ['FPS↑', 'Size↓', 'PSNR↑', 'SSIM↑', 'LPIPS↓']
    table = {'source': 'P1', 'evidenceId': 'E1', 'groups': [['One', metrics], ['Two', metrics]],
             'matchedProtocol': {'rowNumber': 1, 'noteEvidenceId': 'E2'}, 'rows': [
        [1, 'Baseline∗[1]', [['V1', value] for value in
                             ['150', '90MB', '23', '0.8', '0.09', '100', '60MB', '22', '0.8', '0.09']]],
        [2, 'Ours', [['V2', value] for value in
                     ['200', '45MB', '22', '0.7', '0.12', '130', '25MB', '23', '0.7', '0.12']]],
    ]}
    return plan, table


def test_qualitative_fallback_uses_only_literal_directions_and_preserves_citation_pair(paired_table):
    plan, table = paired_table
    result = candidates(plan, [table], ['P1'])
    assert set(result) == {'quality', 'speed'}
    quality = result['quality']['point']['body']['prose']['text']
    assert '存储大小较小、PSNR 的变化方向随数据组而异、SSIM 较低、LPIPS 较高' in quality
    assert 'FPS 较高' in result['speed']['point']['body']['prose']['text']
    assert 'One' not in quality and 'Two' not in quality and '45' not in quality
    assert result['quality']['point']['evidenceRefs'] == ['E1', 'E2']
    assert result['quality']['goalRefs'] == ['G1']
    assert not result['quality']['point']['cellRefs']


@pytest.mark.parametrize('defect', ['foreign', 'missing_note', 'second_table', 'missing_owner_row', 'abstract_note'])
def test_unclear_pair_produces_no_fallback(paired_table, defect):
    plan, table = paired_table
    tables = [table]
    if defect == 'foreign':
        table['source'] = 'P2'
    if defect == 'missing_note':
        for cell in plan['cells']:
            cell['evidenceIds'] = ['E1']
    if defect == 'second_table':
        tables.append({**deepcopy(table), 'evidenceId': 'E3'})
        for cell in plan['cells']:
            cell['evidenceIds'].append('E3')
    if defect == 'missing_owner_row':
        table['rows'][1][1] = 'Different baseline'
    if defect == 'abstract_note':
        plan['evidence']['E2']['accessLevel'] = 'abstract'
    assert candidates(plan, tables, ['P1']) == {}


def test_incompatible_storage_cells_do_not_remove_independently_bound_speed(paired_table):
    plan, table = paired_table
    table['rows'][1][2][1][1] = '45'
    assert set(candidates(plan, [table], ['P1'])) == {'speed'}
