"""Measure the actual shared publication allowance without rewriting content."""
from copy import deepcopy
import json
import re


def guidance(report, scope_ids, count, limit):
    blank={**deepcopy(report),'claims':[{**deepcopy(c),'text':'','conditions':{}} for c in report['claims']]}
    base=count(blank)
    reserved=count({**blank,'claims':[deepcopy(c) if c['claimId'] in scope_ids else empty
        for c,empty in zip(report['claims'],blank['claims'])]})
    rows=[]
    for index,claim in enumerate(report['claims']):
        single=deepcopy(blank);single['claims'][index]=deepcopy(claim)
        rows.append({'claimId':claim['claimId'],'kind':'scope' if claim['claimId'] in scope_ids else 'prose',
                     'currentCharactersAboveFixed':count(single)-base})
    budget={'totalCharacters':limit,'currentCompleteCharacters':count(report),
        'fixedDisplayAndAcceptedCharacters':base,'currentScopeReserveCharacters':reserved-base,
        'ordinaryProseSharedCharactersIfScopeUnchanged':max(0,limit-reserved),
        'pointMeasurements':rows}
    return '''\nServer-measured publication budget (capacity metadata, NOT paper facts):
'''+json.dumps(budget,ensure_ascii=False,separators=(',',':'))+'''
The shared ordinary-prose allowance applies to ALL prose text AND conditions together,
after retaining the CURRENT scope wording, fixed accepted points and display overhead.
Shorten prose enough to fit that allowance; a small edit cannot solve a large overrun.
If you shorten editable scope wording, its measured savings can be redistributed;
the final compiled answer must still fit the same total limit. Scope text is compiled
by the service, so its labels and every field string consume space too. Preserve all
original points, scientific distinctions, necessary conditions and frozen comparison
fields. Do not drop a point or weaken a judgement to fit. Return only the requested
response schema; never copy these budget numbers into the scientific answer.
These measurements are guidance only. The unchanged final rendered-length guard and
independent source/scientific/coverage checks still decide acceptance.
'''


def comparison_guidance(report, scope_ids, count, limit):
    """Budget from the displayed draft, where repeated coordinates may be folded."""
    current = count(report)
    prose_characters = sum(len(re.sub(r'\s+', '', claim['text']))
                           for claim in report['claims'] if claim['claimId'] not in scope_ids)
    reserved = max(0, current - prose_characters)
    budget = {
        'completeAnswerLimit': limit,
        'currentCompleteCharacters': current,
        'minimumSavingsRequired': current - limit,
        'reservedWithCurrentScopeAndTableCoordinates': reserved,
        'availableForAllOrdinaryProse': max(0, limit - reserved),
    }
    return '\n' + json.dumps(budget, ensure_ascii=False) + '''
Start by removing explanations and repeated number lists that do not answer a
requested dimension. If the per-paper points already give the measurements,
the trade-off point can state the direction of each change and identify its
comparison basis in one sentence. Keep the necessary dataset, baseline variant,
metric identity, comparability conclusion and source limitations. In particular,
distinguish a result quoted from another paper from a baseline actually rerun
under the reported evaluation protocol. Sharing a table or dataset name alone
does not establish a controlled comparison.
The prose allowance assumes the current compact table annotations. If the edit
omits measured values, table context may occupy more space. Prefer to retain
the requested values and shorten the surrounding words. Keep every point ID.
'''
