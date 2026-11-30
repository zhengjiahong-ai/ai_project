"""Preserve explicitly requested per-paper experimental results in comparison plans."""
from copy import deepcopy
import re

from services.deep_research.comparison_joint_reports import _STORAGE, _SPEED, _QUALITY, TRADEOFF_REQUEST
from services.deep_research.evidence_requirements import _outside_examples, _request_parts


_SEPARATE_EXPERIMENTS = re.compile(
    r'(?:必须|请|应当|需(?:要)?)?区分(?:两篇论文的实验|各自(?:的)?论文(?:的)?实验)'
    r'|分别(?:报告|列出|说明)(?:两篇|各篇|各自)[^。！？；;]{0,18}(?:实验|评测|结果)'
    r'|\b(?:distinguish|keep separate)\b[^.!?;]{0,36}\b(?:the two|each paper.s|their own) experiments\b'
    r'|\bseparately (?:report|list|describe)\b[^.!?;]{0,60}\b(?:each paper.s|both papers.) (?:results|experiments)\b',
    re.I)
_DECLINED = re.compile(r'不必|不用|不想|无需|不需要|不要求|不要|\b(?:do not|no need to|without)\b', re.I)
_METRICS = ((_STORAGE, 'model size or storage'), (_SPEED, 'rendering speed or FPS'),
            (_QUALITY, 'image quality PSNR SSIM LPIPS'))


def preserve_requested_paper_results(plan, question, selected):
    """Attach only otherwise unassigned measured dimensions to their paper cells."""
    if len(selected) != 2 or len(set(selected)) != 2:
        return plan, []
    parts = [_outside_examples(part) for layer in getattr(question, 'point_instruction_layers', (str(question),))
             for part in _request_parts(layer)]
    wanted = any(_SEPARATE_EXPERIMENTS.search(part) and not _DECLINED.search(part) for part in parts)
    if not wanted:
        return plan, []
    axes = {}
    for pattern, search in _METRICS:
        anchors = {match[0] for part in parts if TRADEOFF_REQUEST.search(part) and not _DECLINED.search(part)
                   and (match := pattern.search(part)) and match[0] in question}
        if len(anchors) == 1:
            axes[pattern] = (anchors.pop(), search)
    if len(axes) < 2:
        return plan, []

    present = {owner: set() for owner in selected}
    for step in plan:
        for goal in step['obligations']:
            role = goal['comparisonRole']
            if role['kind'] != 'per_paper' or goal['purpose'] != 'answer_requirement':
                continue
            scope = ' '.join([role['requestExcerpt'], role['label'], goal['question'],
                              *(c['requirement'] for c in goal['completionCriteria'])])
            for owner in goal['requiredSources']:
                if owner in present:
                    present[owner].update(pattern for pattern in axes if pattern.search(scope))
    missing = {}
    for owner in selected:
        dimensions = tuple(pattern for pattern in axes if pattern not in present[owner])
        if dimensions:
            missing.setdefault(dimensions, []).append(owner)
    if not missing:
        return plan, []
    output = deepcopy(plan)
    step = next((item for item in output if any(g['comparisonRole']['kind'] == 'per_paper'
                for g in item['obligations'])), output[0])
    identities = {g['obligationId'] for item in output for g in item['obligations']}
    changes = []
    for dimensions, owners in missing.items():
        excerpts = [axes[pattern][0] for pattern in dimensions]
        oid = 'requested_paper_results'
        while oid in identities:
            oid += '_'
        identities.add(oid)
        query = ' '.join(axes[pattern][1] for pattern in dimensions) + ' original reported results dataset evaluation settings'
        requirement = '按论文分别报告' + '、'.join(excerpts) + '的实测结果，并保留数据集和测量条件'
        step['obligations'].append({'obligationId': oid, 'question': requirement, 'requestExcerpt': excerpts[0],
            'searchQuery': query, 'requiredSources': owners, 'purpose': 'answer_requirement',
            'comparisonRole': {'kind': 'per_paper', 'label': '与'.join(excerpts), 'requestExcerpt': excerpts[0]},
            'completionCriteria': [{'criterionId':'reported_results', 'requirement': requirement,
                                    'responseType':'identification'}]})
        changes.append({'obligationId':oid, 'change':'preserved_requested_paper_results', 'axes':excerpts})
    return output, changes
