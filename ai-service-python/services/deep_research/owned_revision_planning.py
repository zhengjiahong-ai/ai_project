"""Bind source-specific obligations to revisions confirmed in owned PDF bytes."""
import json
import re

from services.deep_research.publication_identity import validated
from services.deep_research.source_revisions import explicit_revisions

MARKER = 'ownedRevisionPlanningVersion'
_ROLE = r'旧稿|更新稿|早期稿|修订稿|原稿|新版|旧版|earlier draft|original draft|updated draft|revised draft'
_ROLE_BINDING = re.compile(
    rf'(?P<role>{_ROLE})\s*[（(]?\s*(?P<revision>arxiv\s*:\s*\d{{4}}\.\d{{4,5}}v[1-9]\d*)',
    re.I,
)
_JOINT = re.compile(r'两(?:份|篇|版|者)|二者|彼此|共同|\bboth\b|\bbetween\b|\bacross\b', re.I)
# arXiv shorthand uses lowercase v; capital V also appears in names such as NVIDIA V100.
_SHORT_REVISION = re.compile(r'(?<![A-Za-z0-9])v([1-9]\d*)(?![A-Za-z0-9]|\.\d)')


def _revisions(text):
    return {revision for values in explicit_revisions(text).values() for revision in values}


def current_request(question):
    return '\n'.join(getattr(question, 'point_instruction_layers',
                            getattr(question, 'instruction_layers', (question,))))


def reference_revisions(text, bindings):
    """Resolve explicit revisions and guarded shorthand within one bound work."""
    revisions = _revisions(text)
    shorthand = _SHORT_REVISION.findall(text)
    if len({revision.rsplit('v', 1)[0] for revision in bindings}) == 1:
        aliases = {revision.rsplit('v', 1)[1]: revision for revision in bindings}
        revisions.update(aliases.get(number, '') for number in shorthand)
    elif shorthand:
        revisions.add('')
    return revisions


def resolve(record, question, retrieve, scope_validator):
    """Use tracked local retrieval to prove the mapping. An incomplete map grants no narrowing."""
    if (record.get(MARKER) not in (1, 2, 3) or record.get('sourcePolicy', {}).get('mode') != 'task_only'
            or record.get('state', {}).get('outputKind') != 'claim_verification'
            or retrieve is None or scope_validator is None):
        return {}
    materials = record.get('materials', [])
    wanted = _revisions(current_request(question))
    if not 2 <= len(wanted) <= len(materials) <= 4:
        return {}
    run_id = record['runId']
    query = 'Publication identity from PDF arXiv header: ' + ' '.join(sorted(wanted))
    owners = {}
    for material in materials:
        owner = material.get('materialId')
        if not owner or not material.get('contentHash') or not scope_validator(run_id, owner):
            return {}
        rows = retrieve(query, owner, limit=1)
        if not scope_validator(run_id, owner):
            return {}
        for row in rows:
            if row.get('pdfId') != owner:
                continue
            publication = validated(row.get('publicationIdentity'), material['contentHash'])
            if publication and publication['displayId'] in wanted:
                owners.setdefault(publication['displayId'], set()).add(owner)
    if set(owners) != wanted or any(len(ids) != 1 for ids in owners.values()):
        return {}
    bindings = {revision: next(iter(ids)) for revision, ids in owners.items()}
    return bindings if len(set(bindings.values())) == len(wanted) else {}


def guidance(bindings):
    if not bindings:
        return ''
    return ('\nVerified owned PDF revisions (bibliographic identity only): '
            + json.dumps(bindings, ensure_ascii=False, sort_keys=True)
            + '\nFor a requirement about one specified revision, require that material only. '
            'For comparisons, apparent conflicts, or cross-revision conclusions, require every '
            'relevant revision. Put the exact identifier in the scoped search query.\n')


def bind_obligations(plan, question, bindings, *, allow_short_revisions=False):
    if not bindings:
        return []
    request = current_request(question)
    aliases = {}
    for match in _ROLE_BINDING.finditer(request):
        for revision in _revisions(match['revision']):
            aliases.setdefault(match['role'].casefold(), set()).add(revision)
    work_ids = {revision.rsplit('v', 1)[0] for revision in bindings}
    short_revisions = ({revision.rsplit('v', 1)[1]: revision for revision in bindings}
                       if allow_short_revisions and len(work_ids) == 1 else {})

    def mentioned(text):
        revisions = _revisions(text)
        for role, targets in aliases.items():
            if re.search(rf'(?<![A-Za-z]){re.escape(role)}(?![A-Za-z])', text, re.I):
                revisions.update(targets)
        return revisions

    def mentioned_short(text):
        if not short_revisions:
            return set()
        return {short_revisions.get(number, '') for number in _SHORT_REVISION.findall(text)}

    changes = []
    for item in plan:
        for obligation in item['obligations']:
            excerpt = obligation.get('requestExcerpt', '')
            if not excerpt or excerpt not in request or _JOINT.search(excerpt):
                continue
            revisions = mentioned(excerpt)
            query_revisions = _revisions(obligation.get('searchQuery', ''))
            if short_revisions:
                shorthand = mentioned_short(excerpt)
                if shorthand and shorthand != query_revisions:
                    continue
                revisions.update(shorthand)
            if len(revisions) != 1:
                continue
            revision, = revisions
            owner = bindings.get(revision)
            requirements = '\n'.join([obligation.get('question', ''), *(
                criterion.get('requirement', '') for criterion in obligation.get('completionCriteria', []))])
            if (not owner or (query_revisions and query_revisions != revisions)
                    or _JOINT.search(requirements)
                    or (mentioned(requirements) | mentioned_short(requirements)) - revisions):
                continue
            previous = obligation['requiredSources']
            if previous != [owner]:
                obligation['requiredSources'] = [owner]
                changes.append({'obligationId': obligation['obligationId'], 'before': previous,
                                'after': [owner], 'publicationRevision': revision})
    return changes
