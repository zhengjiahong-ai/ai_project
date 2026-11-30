"""Build an unverified paper-local result from literal, paired table rows."""

from decimal import Decimal
import re

from services.deep_research.comparison_wire import goal_catalog, targets


_AXES = {
    '存储与画质': ('Size', 'PSNR', 'SSIM', 'LPIPS'),
    'storage and quality': ('Size', 'PSNR', 'SSIM', 'LPIPS'),
    '渲染速度': ('FPS',),
    'rendering speed': ('FPS',),
}
_NUMBER = re.compile(r'([0-9]+(?:\.[0-9]+)?)(?:\s*(B|KB|MB|GB|TB))?', re.I)


def _direction(metric, lhs, rhs):
    left, right = _NUMBER.fullmatch(lhs.strip()), _NUMBER.fullmatch(rhs.strip())
    if not left or not right:
        return None
    lhs_unit, rhs_unit = left[2], right[2]
    if metric == 'Size':
        if not lhs_unit or not rhs_unit or lhs_unit.casefold() != rhs_unit.casefold():
            return None
    elif lhs_unit or rhs_unit:
        return None
    a, b = Decimal(left[1]), Decimal(right[1])
    return '较高' if a > b else '较低' if a < b else '相同'


def _paper_text(table, required):
    protocol = table.get('matchedProtocol')
    if not protocol:
        return None
    authors = [row for row in table['rows'] if row[1].strip().casefold() == 'ours']
    baseline = next((row for row in table['rows'] if row[0] == protocol['rowNumber']), None)
    if len(authors) != 1 or baseline is None or baseline is authors[0]:
        return None
    author, = authors
    series = {metric: set() for metric in required}
    offset = 0
    for _, metrics in table['groups']:
        columns = {}
        for i, metric in enumerate(metrics):
            plain = metric.rstrip('↑↓ ').casefold()
            columns.setdefault(plain, []).append(offset+i)
        offset += len(metrics)
        for metric in required:
            indices = columns.get(metric.casefold(), [])
            if len(indices) != 1:
                return None
            col, = indices
            direction = _direction(metric, author[2][col][1], baseline[2][col][1])
            if direction is None:
                return None
            series[metric].add(direction)
    scope = (f'在原表的 {table["groups"][0][0]} 数据组中'
             if len(table['groups']) == 1 else '在原表所列数据组中')
    summaries = []
    for metric, directions in series.items():
        label = '存储大小' if metric == 'Size' else metric + ' '
        if len(directions) != 1:
            summaries.append(f'{label}的变化方向随数据组而异')
        else:
            direction, = directions
            if metric == 'Size':
                direction = {'较高': '较大', '较低': '较小', '相同': '相同'}[direction]
            summaries.append(label+direction)
    return f'{scope}，以重训基线 {baseline[1]} 为对照，该方法的' + '、'.join(summaries) + '。'


def candidates(plan, catalog, members):
    """Offer only an exact one-goal cell backed by one owned paired table."""
    goals = {row['obligationId']: ref for ref, row in goal_catalog(plan).items()}
    cells = {cell['cellId']: cell for cell in plan['cells']}
    fulltext = {eid for eid, row in plan['evidence'].items() if row.get('accessLevel') == 'fulltext'}
    result = {}
    for target in targets(plan):
        if target['role'] != 'paper_cell' or target['source'] not in members:
            continue
        cell = cells[target['targetId']]
        metrics = _AXES.get(cell.get('axisTitle', '').strip().casefold())
        obligation_ids = target['allowedObligationIds']
        if not metrics or len(obligation_ids) != 1:
            continue
        allowed = fulltext.intersection(target['evidenceIds'])
        options = []
        for table in catalog:
            note = (table.get('matchedProtocol') or {}).get('noteEvidenceId')
            eid = table['evidenceId']
            if table['source'] != target['source'] or not {eid, note} <= allowed:
                continue
            text = _paper_text(table, metrics)
            if text:
                options.append({'kind': 'reported', 'detailLevel': 'fulltext',
                    'body': {'prose': {'text': text, 'conditions': {}}},
                    'evidenceRefs': [eid, note], 'cellRefs': []})
        if len(options) == 1:
            result[target['targetId']] = {'targetId': target['targetId'],
                'goalRefs': [goals[obligation_ids[0]]], 'point': options[0]}
    return result
