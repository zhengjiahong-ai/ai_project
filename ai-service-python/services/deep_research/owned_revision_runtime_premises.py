"""Keep together verified, source-specific premises for runtime comparisons."""
import re
import unicodedata

from services.deep_research.owned_revision_planning import MARKER, current_request
from services.deep_research.measurement_numbers import unfold_training_factor
from services.deep_research.publication_identity import owned_evidence_publication

_ABSOLUTE_REQUEST = re.compile(
    r'一小时|训练(?:时长|用时|时间)|绝对时长|\b(?:duration|hours?|training time|minutes?)\b', re.I)
_RATIO_REQUEST = re.compile(r'加速|提速|倍数|\b(?:speed-?up|times faster|acceleration)\b', re.I)
_HARDWARE_REQUEST = re.compile(r'实验条件|比较条件|设备|硬件|\b(?:device|hardware|experimental conditions)\b', re.I)
_SOFTWARE_REQUEST = re.compile(r'软件版本|\b(?:software version|package version|release version)\b', re.I)
_JOINT_REQUEST = re.compile(r'矛盾|冲突|可比|直接比较|\b(?:contradict\w*|conflict\w*|comparab\w*)\b', re.I)
_TRAINING = re.compile(r'\btrain\w*\b|训练', re.I)
_DURATION = re.compile(r'\b\d+(?:\.\d+)?\s*(?:hours?|hrs?|minutes?|mins?|days?)\b|\d+(?:\.\d+)?\s*(?:小时|分钟|天)', re.I)
_FACTOR = re.compile(r'\b\d+(?:\.\d+)?\s*[×x](?!\w)|\d+(?:\.\d+)?\s*倍', re.I)
_RANGE = re.compile(r'\b\d+(?:\.\d+)?\s*[×x]?\s*(?:to|and|[–—~-])\s*\d+(?:\.\d+)?\s*[×x](?!\w)', re.I)
_GPU = re.compile(r'\b(?:NVIDIA|RTX|TITAN|GeForce|Tesla|A100|H100|AMD)\b.{0,36}\bGPUs?\b', re.I)
_SOFTWARE = re.compile(
    r'\b(?:write-up|toolbox|release|package|software)\b[^.!?]{0,95}\bv\s*\d+\.\d+\.\d+\b', re.I)
_PATTERNS = {'duration': _DURATION, 'factor': _FACTOR, 'hardware': _GPU, 'software': _SOFTWARE}


def _targets(record, question):
    """Use literal human excerpts to decide which sources and result types are requested."""
    request = current_request(question)
    if (record.get(MARKER) not in (2, 3) or record.get('sourcePolicy', {}).get('mode') != 'task_only'
            or not _JOINT_REQUEST.search(request)):
        return {}, None
    state = record.get('state', {})
    bindings = state.get('planOwnedRevisionBinding', {}).get('bindings', {})
    revision_for_owner = {owner: revision for revision, owner in bindings.items()}
    if len(revision_for_owner) != 2:
        return {}, None
    obligations = [o for item in state.get('plan', ()) for o in item['obligations']]
    roles = {}
    scoped_obligations = {}
    joint = None
    for obligation in obligations:
        excerpt = obligation.get('requestExcerpt', '')
        if not excerpt or excerpt not in request:
            continue
        owners = obligation['requiredSources']
        if joint is None and set(owners) == set(revision_for_owner) and _JOINT_REQUEST.search(excerpt):
            joint = obligation
        if len(owners) != 1 or owners[0] not in revision_for_owner:
            continue
        timing = set()
        if _ABSOLUTE_REQUEST.search(excerpt):
            timing.add('duration')
        if _RATIO_REQUEST.search(excerpt):
            timing.add('factor')
        if timing:
            owner = owners[0]
            roles.setdefault(owner, set()).update(timing)
            scoped_obligations.setdefault(owner, set()).add(obligation['obligationId'])
    if joint is None or set(roles) != set(revision_for_owner):
        return {}, None
    for owner, requested in roles.items():
        if _HARDWARE_REQUEST.search(request):
            requested.add('hardware')
        if _SOFTWARE_REQUEST.search(request):
            requested.add('software')
        roles[owner] = (revision_for_owner[owner], requested, scoped_obligations[owner] | {joint['obligationId']})
    return roles, joint


def _rank(row, role, text):
    # Prefer reported ranges for relative results and training-related hardware context.
    relevance = (role == 'factor' and not _RANGE.search(text),
                 role == 'hardware' and not _TRAINING.search(text))
    return (*relevance, row['location']['page'], len(text), row['evidenceId'])


def prioritize(literal, candidates, bundles, record, question):
    """Reserve a whole group for generation while leaving semantic verification independent."""
    targets, joint = _targets(record, question)
    if not targets:
        return candidates, bundles
    chosen = {}
    for row in literal:
        owner = row.get('sourceWorkId')
        location = row.get('location', {})
        if (owner not in targets or location.get('pageResolution') != 'exact'
                or type(location.get('page')) is not int or location['page'] < 1):
            continue
        revision, roles, obligations = targets[owner]
        if obligations.isdisjoint(row.get('obligationIds', ())):
            continue
        publication = owned_evidence_publication(row)
        if not publication or publication['displayId'] != revision:
            continue
        text = unfold_training_factor(' '.join(unicodedata.normalize('NFKC', row['quote']).split()))
        for role in sorted(roles):
            if not _PATTERNS[role].search(text) or (role in ('duration', 'factor') and not _TRAINING.search(text)):
                continue
            key = (owner, role)
            rank = _rank(row, role, text)
            if key not in chosen or rank < chosen[key][0]:
                chosen[key] = rank, row
    if any(not any((owner, role) in chosen for role in ('duration', 'factor')) for owner in targets):
        return candidates, bundles
    prefix = {row['evidenceId']: row for _, row in chosen.values()}
    bundle = {'obligationId': joint['obligationId'], 'criterionId': 'runtime_conditions_across_revisions',
              'requirement': joint['requestExcerpt'], 'source': 'both', 'evidenceIds': list(prefix)}
    return [*prefix.values(), *(row for row in candidates if row['evidenceId'] not in prefix)], [bundle, *bundles]
