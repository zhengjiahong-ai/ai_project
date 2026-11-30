"""Recover printed ImageNet accuracy cells from independently aligned PDF text."""
import re
from collections import Counter
from decimal import Decimal

from core.pdf_benchmark_columns import _compact


_HEADER = re.compile(r'(?P<size>size) {2,}(?P<params>#param\.) {2,}(?P<accuracy>top-1 acc\.)')
_CAPTION = re.compile(r'^Table\s+([1-9]\d*)[.:]\s', re.M)
_ROW = re.compile(r'(?P<method>\S.*?) {2,}(?P<size>[1-9]\d{1,3}2) {2,}'
                  r'(?P<params>\d+(?:\.\d+)?[MK]) {2,}(?P<score>\d{1,3}\.\d+)'
                  r'(?: (?P<delta>\+\d{1,3}\.\d+))?')
_METRIC = 'Top-1 (%)'


def verified_imagenet_accuracy_tables(page, text):
    """Bind a reported percentage only to the named, aligned accuracy column."""
    if (page.get('/Rotate', 0) % 360
            or 'methodimagesize#param.imagenettop-1acc.' not in _compact(text).casefold()):
        return []
    layout = page.extract_text(extraction_mode='layout').splitlines()
    original = [_compact(line) for line in text.splitlines()]
    counts = Counter(_CAPTION.findall(text))
    tables = []
    for index, line in enumerate(layout):
        header = _HEADER.search(line)
        if header is None or index == 0:
            continue
        above = layout[index - 1]
        size, params, accuracy = (header.start(key) for key in ('size', 'params', 'accuracy'))
        if (_compact(above[size - 2:params - 2]) != 'image'
                or not above[accuracy - 2:].lstrip().startswith('ImageNet')):
            continue
        # A two-line header may align Method with either of its printed lines.
        methods = {match.start() for heading in (above, line)
                   for match in re.finditer(r'\bMethod\b', heading[:size - 4])
                   if 10 <= size - match.start() <= 42}
        if len(methods) != 1:
            continue
        x, = methods
        right = header.end() + 4
        rows, caption = _read_table(layout[index + 1:index + 35], original, x, size, params, accuracy, right)
        if not caption or not rows or counts[caption[0]] != 1:
            continue
        if len({row[1] for row in rows}) != len(rows) or not any(Decimal(row[2][0][:-1]) > 1 for row in rows):
            continue
        tables.append({'number': caption[0], 'caption': caption[1],
                       'classificationProjection': True,
                       'tableData': {'groups': [['ImageNet-1K', [_METRIC]]], 'rows': rows}})
    unique = Counter(table['number'] for table in tables)
    return [table for table in tables if unique[table['number']] == 1]


def _read_table(lines, original, x, size, params, accuracy, right):
    rows = []
    for index, line in enumerate(lines):
        caption = _CAPTION.match(line[max(0, x - 8):right].lstrip())
        if caption:
            caption_text = ' '.join(part[max(0, x - 8):right].strip() for part in lines[index:index + 3])
            caption_text = re.sub(r'(?<=ImageNet-)\s+(?=1K\b)', '', caption_text)
            compact_caption = _compact(caption_text).replace('ImageNet-1K', 'ImageNet1K')
            if 'ImageNet1Kvalidationset.' not in compact_caption:
                break
            # Keep only the original caption and, where present, the dagger note.
            source_start = next((i for i, part in enumerate(original)
                                 if part.startswith(('Table' + caption[1] + '.', 'Table' + caption[1] + ':'))), None)
            if source_start is None:
                break
            plain_caption = ''.join(original[source_start:source_start + 3])
            if 'ImageNet1Kvalidationset.' not in plain_caption.replace('ImageNet-1K', 'ImageNet1K'):
                break
            end = caption_text.find('validation set.')
            caption_end = end + len('validation set.')
            if end < 0:
                break
            if any('†' in row[1] for row in rows):
                note = re.match(r'\s*†\s*[^.†]+\.', caption_text[caption_end:])
                if note is None or _compact(note[0]) not in plain_caption:
                    break
                caption_end += note.end()
            return rows, (caption[1], caption_text[:caption_end])
        start = max(0, x - 2)
        content = line[start:right].strip()
        match = _ROW.fullmatch(content)
        if not match:
            continue
        offset = start + len(line[start:right]) - len(line[start:right].lstrip())
        if (abs(offset - x) > 3 or abs(offset + match.start('size') - size) > 4
                or abs(offset + match.start('params') - params) > 4
                or abs(offset + match.start('score') - accuracy) > 5):
            continue
        if original.count(_compact(content)) != 1 or Decimal(match['score']) > 100:
            continue
        rows.append([index + 2, match['method'], [match['score'] + '%']])
    return [], None
