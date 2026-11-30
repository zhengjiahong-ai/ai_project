"""Keep cited tables and their captions together within verified PDF revisions."""
from hashlib import sha256
import re

from services.deep_research.named_table_scope import literal_captions, requested_numbers


# Text extraction can join adjacent PDF regions without a space or line break.
_HEADER = re.compile(
    r'^[ \t]*(?:Model|Method|Architecture|Network)(?:\b|(?=Eval[ \t]+Param\b))[^\n]{0,110}$'
    r'|(?<=[A-Za-z]-)(?:Model|Method)[ \t]+#[ \t]*Params?[ \t]+#[ \t]*FLOPs\b[^\n]{0,110}$',
    re.I | re.M,
)
_FUSED_CLASSIFICATION_HEADER = re.compile(
    r'(?<=\.)(?:Model|Method)Params?[ \t]+Latency[ \t]+Top-1(?:[ \t]+Accuracy)?[ \t]*$', re.I | re.M,
)
_NEXT_BLOCK = re.compile(r'^[ \t]*(?:Figure[ \t]+\d+[.:]|\d+(?:\.\d+)*[ \t]+[A-Za-z]|Discussion\.)', re.M)
MARKER = 'ownedRevisionTableWindowVersion'
LOCATION = 'ownedRevisionTableWindow'


def table_windows(pages, numbers, *, expanded=False):
    anchors = {number: [] for number in numbers}
    for page in pages:
        for caption in literal_captions(page.get('text', '')):
            label = caption[1].casefold()
            if label in anchors:
                anchors[label].append((page, caption))

    windows = []
    for label, matches in anchors.items():
        if len(matches) != 1:
            continue
        page, caption = matches[0]
        text = page['text']
        before_limit = 1600 if expanded else 850
        before = text[max(0, caption.start() - before_limit):caption.start()]
        headers = list(_HEADER.finditer(before))
        if expanded:
            headers.extend(_FUSED_CLASSIFICATION_HEADER.finditer(before))
        if not headers:
            continue
        header = max(headers, key=lambda match: match.start())
        table = before[header.start():]
        if next(literal_captions(table), None) or not re.search(r'\d+[.×]\d+', table[header.end()-header.start():]):
            continue
        start = caption.start() - len(before) + header.start()
        after = text[caption.start():caption.start() + 700]
        after_label = caption.end() - caption.start()
        boundaries = [match.start() for pattern in (_NEXT_BLOCK, _HEADER)
                      if (match := pattern.search(after, after_label))]
        if following := next(literal_captions(after, after_label), None):
            boundaries.append(following.start())
        if expanded and (fused := _FUSED_CLASSIFICATION_HEADER.search(after, after_label)):
            boundaries.append(fused.start())
        next_offset = min(boundaries, default=len(after))
        end = caption.start() + next_offset
        if end < len(text) and text[end - 1:end] != '\n':
            end = text.rfind('\n', caption.end(), end) + 1
        if end <= caption.end():
            continue
        quote = text[start:end].rstrip()
        if expanded and len(quote.encode('utf8')) > 1800:
            quote = quote.encode('utf8')[:1800].decode('utf8', errors='ignore').rsplit('\n', 1)[0].rstrip()
            if len(quote) <= caption.end() - start:
                continue
        if quote and len(quote.encode('utf8')) <= 1800:
            windows.append({'table': label, 'page': page['page'], 'offset': start, 'quote': quote})
    return sorted(windows, key=lambda row: (row['page'], row['offset']))


def _owner_tables(record, owner):
    from services.deep_research.request_context import effective_question

    if record.get(MARKER) not in (1, 2) or record.get('sourcePolicy', {}).get('mode') != 'task_only':
        return set()
    state = record.get('state') or {}
    if owner not in state.get('planOwnedRevisionBinding', {}).get('bindings', {}).values():
        return set()
    question_tables = requested_numbers(effective_question(record))
    if len(question_tables) < 2:
        return set()
    return question_tables & {number for item in state.get('plan', ()) for obligation in item['obligations']
                             if owner in obligation['requiredSources']
                             for number in requested_numbers(obligation['searchQuery'])}


def targets(record, owner, query):
    if record.get(MARKER) == 2:
        from services.deep_research.owned_revision_planning import reference_revisions

        bindings = record.get('state', {}).get('planOwnedRevisionBinding', {}).get('bindings', {})
        references = reference_revisions(query, bindings)
        if references and not any(bindings.get(revision) == owner for revision in references):
            return set()
    return _owner_tables(record, owner) & requested_numbers(query)


def include(rows, pages, material, numbers, limit, *, expanded=False):
    """Prefer original text containing a requested table and its adjacent caption."""
    if limit < 2 or not numbers:
        return rows
    owner, digest = material['materialId'], material['contentHash']
    windows = []
    for window in table_windows(pages, numbers, expanded=expanded)[:limit - 1]:
        number, page, offset = (window[key] for key in ('table', 'page', 'offset'))
        identifier = sha256(f'{owner}:{digest}:revision-table-window:{page}:{offset}:{number}'.encode()).hexdigest()
        windows.append({'sourceId': 'src_' + identifier, 'pdfId': owner, 'text': window['quote'],
                        'contentHash': digest, 'versionId': material.get('versionId') or digest,
                        'title': material.get('title', owner), 'accessLevel': 'fulltext',
                        'retrievalMode': 'pdf_lexical_fallback',
                        'location': {'page': page, 'offset': offset, LOCATION: number,
                                     'tableColumnMappingUnverified': True}})
    selected = {row['sourceId'] for row in windows}
    return [*windows, *(row for row in rows if row['sourceId'] not in selected)][:limit]


def keep_literal(record, source, location, body):
    from services.deep_research.publication_identity import validated

    number = location.get(LOCATION)
    owner = source.get('ownerMaterialId')
    if (not number or not owner or source.get('workId') != owner or source.get('accessLevel') != 'fulltext'
            or body != source.get('text') or len(body.encode('utf8')) > 1800
            or number not in _owner_tables(record, owner)):
        return False
    identity = validated(source.get('publicationIdentity'), source.get('contentHash'))
    return bool(identity and source.get('versionId') == identity['contentHash']
                and record['state']['planOwnedRevisionBinding']['bindings'].get(identity['displayId']) == owner
                and {caption[1].casefold() for caption in literal_captions(body)} == {number})


def prioritize(literal, candidates, bundles, record):
    from services.deep_research.publication_identity import owned_evidence_publication

    preferred = {}
    bindings = record.get('state', {}).get('planOwnedRevisionBinding', {}).get('bindings', {})
    for row in literal:
        loc = row.get('location') or {}
        number = loc.get(LOCATION)
        owner = row.get('sourceWorkId')
        if not number or loc.get('pageResolution') != 'exact' or number not in _owner_tables(record, owner):
            continue
        publication = owned_evidence_publication(row)
        if (not publication or bindings.get(publication['displayId']) != owner
                or {caption[1].casefold() for caption in literal_captions(row['quote'])} != {number}):
            continue
        preferred.setdefault((owner, number), row)
    if not preferred:
        return candidates, bundles
    priority_ids = {row['evidenceId'] for row in preferred.values()}
    table_bundles = [{'criterionId': 'owned_revision_table', 'source': owner,
                      'requirement': f'Preserve original Table {number} text and adjacent conditions',
                      'evidenceIds': [row['evidenceId']],
                      'obligationId': row['obligationIds'][0]}
                     for (owner, number), row in preferred.items() if row.get('obligationIds')]
    return [*preferred.values(), *(row for row in candidates if row['evidenceId'] not in priority_ids)], [*table_bundles, *bundles]
