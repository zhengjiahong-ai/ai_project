"""Locate original table text when cell geometry cannot be verified."""
import hashlib
import re

from services.deep_research.requested_table_rows import match_priority


VERSION = 'literalDatasetTableNavigationVersion'
_CAPTION = re.compile(r'^Table[ \t]+(\d{1,3}[a-z]?)[.:][^\n]*', re.I | re.M)
_HEADER = re.compile(r'^Data[ \t]+Subset[ \t]+#[ \t]*Datasets[ \t]+#[ \t]*Series'
                     r'[ \t]+Usage[ \t]+Baselines[ \t]*$', re.I | re.M)
_SECTION = re.compile(r'^(?:\d+(?:\.\d+)+[ \t]+[A-Za-z]|Figure[ \t]+\d+[.:])', re.M)
_COUNT = r'(?:\d{1,3}(?:,\d{3})+|\d+)'
_ROW = re.compile(rf'^(?P<label>[A-Za-z][A-Za-z0-9 -]*?)[ \t]+{_COUNT}[ \t]+{_COUNT}'
                  r'[ \t]+[A-Za-z][^\n]*', re.M)


def labels(text, question):
    return {row['label'] for row in _ROW.finditer(text) if match_priority(row['label'], question)}


def include_passage(rows, pages, material, record, query, limit):
    """Pass a bounded literal caption-to-row span through the normal quote checks."""
    if record.get(VERSION) != 1 or limit < 2:
        return rows
    from services.deep_research.named_table_scope import requested_number
    from services.deep_research.request_context import effective_question

    question = effective_question(record)
    number = requested_number(question)
    if not number or any(row.get('tableData')
                         and row.get('location', {}).get('section', '').casefold() == f'table {number}'
                         for row in rows):
        return rows
    captions = [(page, caption) for page in pages for caption in _CAPTION.finditer(page.get('text', ''))
                if caption[1].casefold() == number]
    if len(captions) != 1:
        return rows

    page, caption = captions[0]
    text = page['text']
    stop = caption.start() + 1400
    tail = text[caption.end():stop]
    if stop < len(text):
        tail = tail[:tail.rfind('\n') + 1]
    boundary = min((m.start() for pattern in (_CAPTION, _SECTION) if (m := pattern.search(tail))),
                   default=len(tail))
    body = tail[:boundary]
    header = _HEADER.search(body, 0, min(len(body), 220))
    if not header:
        return rows
    matches = [row for row in _ROW.finditer(body, header.end()) if match_priority(row['label'], question)]
    if (not any(match_priority(row['label'], query) for row in matches)
            or len({row['label'].casefold() for row in matches}) != len(matches)):
        return rows

    start = caption.start()
    end = caption.end() + matches[-1].end()
    page_number = page['page']
    owner, content_hash = material['materialId'], material['contentHash']
    identity = hashlib.sha256(f'{owner}:{content_hash}:literal-table:{page_number}:{start}:{end}'.encode()).hexdigest()
    passage = {
        'sourceId': 'src_' + identity, 'pdfId': owner, 'text': text[start:end],
        'contentHash': content_hash, 'versionId': material.get('versionId') or content_hash,
        'title': material.get('title', owner), 'accessLevel': 'fulltext',
        'retrievalMode': 'pdf_lexical_fallback',
        'location': {'page': page_number, 'offset': start, 'section': f'Table {number}',
                     'table': f'pdf-page-{page_number}-table-{number}', 'literalDatasetTable': True,
                     'tableColumnMappingUnverified': True},
    }
    return [passage, *(row for row in rows if row['sourceId'] != passage['sourceId'])][:limit]
