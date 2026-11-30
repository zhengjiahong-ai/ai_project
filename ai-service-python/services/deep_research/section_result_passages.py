"""Keep separately reported measurements in a requested, owned PDF section."""

from hashlib import sha256
import re

from services.deep_research.owned_revision_planning import current_request, reference_revisions
from services.deep_research.quote_context import _sentence_cuts
from services.deep_research.request_context import effective_question
from services.deep_research.section_context import _PDF_HEADING
from services.deep_research.section_premises import requested as requested_sections


MARKER = 'ownedSectionResultPassagesVersion'
LOCATION = 'ownedSectionResult'
_REQUEST = re.compile(r'另(?:行|报|一项)|额外(?:报告|测量)|\b(?:additional|separately reported|alternate result)\b', re.I)
_ADDITIONAL = re.compile(r'另行|另报|此外|还报告|\b(?:also|alternatively|additionally|separately)\b', re.I)
_MEASURE = re.compile(r'\d+(?:\.\d+)?\s*(?:[%％]|(?:ms|fps|seconds?|hours?|dB|GB|MB)\b)', re.I)
_PROTOCOL = re.compile(r'训练|测量|\b(?:train\w*|measure\w*|evaluate\w*|report\w*)\b', re.I)


def _requested_result_sections(record, owner):
    if record.get(MARKER) != 1 or record.get('sourcePolicy', {}).get('mode') != 'task_only':
        return set()
    bindings = record.get('state', {}).get('planOwnedRevisionBinding', {}).get('bindings', {})
    if owner not in bindings.values():
        return set()
    sections = set()
    for clause in re.split(r'[。！？；;\n]', current_request(effective_question(record))):
        if not _REQUEST.search(clause):
            continue
        revisions = reference_revisions(clause, bindings)
        if not revisions or all(bindings.get(revision) == owner for revision in revisions):
            sections.update(requested_sections(clause, section_symbol=True))
    return sections


def targets(record, owner, query):
    return _requested_result_sections(record, owner) & set(requested_sections(query, section_symbol=True))


def _result_windows(pages, sections):
    by_page = {page['page']: page['text'] for page in pages}
    headings = [(number, heading) for number, text in sorted(by_page.items())
                for heading in _PDF_HEADING.finditer(text)]
    for section in sorted(sections):
        matches = [index for index, (_, heading) in enumerate(headings) if heading['number'] == section]
        if len(matches) != 1:
            continue
        index, = matches
        first_page, heading = headings[index]
        boundary = next((item for item in headings[index + 1:] if not item[1]['number'].startswith(section + '.')), None)
        if not boundary or boundary[0] - first_page > 2:
            continue
        last_page, end = boundary
        if any(number not in by_page for number in range(first_page, last_page + 1)):
            continue
        for number in range(first_page, last_page + 1):
            text = by_page[number]
            start = heading.end() if number == first_page else 0
            stop = end.start() if number == last_page else len(text)
            body = text[start:stop]
            cuts = [0, *_sentence_cuts(body)]
            for left, right in zip(cuts, cuts[1:]):
                sentence = body[left:right]
                quote = sentence.strip()
                if 30 <= len(quote) <= 480 and _ADDITIONAL.search(quote) and _MEASURE.search(quote):
                    offset = start + left + len(sentence) - len(sentence.lstrip())
                    yield {'page': number, 'offset': offset, LOCATION: section}, quote


def include(rows, pages, material, sections, limit):
    if limit < 2:
        return rows
    additions = []
    owner, digest = material['materialId'], material['contentHash']
    windows = sorted(_result_windows(pages, sections), key=lambda item: not _PROTOCOL.search(item[1]))
    for location, quote in windows[:min(2, limit - 1)]:
        identifier = sha256(f'{owner}:{digest}:section-result:{location}'.encode()).hexdigest()
        additions.append({'sourceId': 'src_' + identifier, 'pdfId': owner, 'text': quote,
                          'contentHash': digest, 'versionId': material.get('versionId') or digest,
                          'title': material.get('title', owner), 'accessLevel': 'fulltext',
                          'retrievalMode': 'pdf_lexical_fallback', 'location': location})
    if not additions:
        return rows
    used = {row['sourceId'] for row in additions}
    retained = [row for row in rows if row['sourceId'] not in used]
    return [*retained[:1], *additions, *retained[1:]][:limit]


def prioritize(literal, candidates, bundles, record):
    from services.deep_research.publication_identity import owned_evidence_publication

    preferred = {}
    bindings = record.get('state', {}).get('planOwnedRevisionBinding', {}).get('bindings', {})
    for row in literal:
        loc = row.get('location', {})
        section, owner = loc.get(LOCATION), row.get('sourceWorkId')
        if not section or loc.get('pageResolution') != 'exact' or section not in _requested_result_sections(record, owner):
            continue
        publication = owned_evidence_publication(row)
        if (not publication or bindings.get(publication['displayId']) != owner
                or not _ADDITIONAL.search(row['quote']) or not _MEASURE.search(row['quote'])):
            continue
        preferred.setdefault((owner, section), []).append(row)
    if not preferred:
        return candidates, bundles
    groups = {key: sorted(group, key=lambda row: not _PROTOCOL.search(row['quote']))[:2]
              for key, group in preferred.items()}
    rows = [row for group in groups.values() for row in group]
    ids = {row['evidenceId'] for row in rows}
    required = [{'criterionId': 'requested_section_result', 'source': owner,
                 'requirement': f'Original additional result in section {section}',
                 'evidenceIds': [row['evidenceId'] for row in group],
                 'obligationId': group[0]['obligationIds'][0]}
                for (owner, section), group in groups.items() if group[0].get('obligationIds')]
    return [*rows, *(row for row in candidates if row['evidenceId'] not in ids)], [*required, *bundles]
