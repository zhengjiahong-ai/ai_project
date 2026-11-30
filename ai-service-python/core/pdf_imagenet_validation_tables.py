"""Verify ImageNet validation columns without conflating accuracy, error, or splits."""
from collections import Counter, defaultdict
from decimal import Decimal
import re

from core.pdf_benchmark_columns import _compact, _line_groups, _tokens
from core.pdf_classification_tables import _header_coordinates
from core.pdf_model_table import horizontal_rules
from core.pdf_table_columns import drawing_runs


_DECIMAL = r'[0-9]+(?:\.[0-9]+)?'
_CAPTION = re.compile(r'^Table\s+([1-9]\d*)[.:]\s+')
_ERROR_HEADER = ('Method', '#Param(M)', 'GFLOPs', 'Top-1Err(%)')
_ACCURACY_HEADER = ('Network', '#param.', 'size', '(image/s)', 'top-1', 'top-1', 'top-1')
_ACCURACY_GROUPS = ('image', 'throughput', 'ImNet', 'Real', 'V2')


def _drawn_rows(drawings, columns, left, right, top, bottom):
    """Assign numbers from drawing coordinates before matching the text rows."""
    edges = [columns[1] - (columns[2] - columns[1]) * .45,
             *((a + b) / 2 for a, b in zip(columns[1:], columns[2:])), right]
    physical = []
    for y, line in drawings:
        if not top < y < bottom:
            continue
        label = ''.join(t['text'] for t in line if left <= t['x'] < edges[0])
        fields = tuple(_compact(''.join(t['text'] for t in line if a <= t['x'] < b))
                       for a, b in zip(edges, edges[1:]))
        if label and all(fields):
            physical.append((_compact(label), *fields))
    return physical


def _rows(lines, physical, accuracy):
    formats = ((rf'{_DECIMAL}M', r'[1-9][0-9]{1,3}2', _DECIMAL, *([_DECIMAL] * 3))
               if accuracy else (_DECIMAL, _DECIMAL, _DECIMAL))
    repeats = Counter(physical)
    by_literal = defaultdict(list)
    for position, (label, *values) in enumerate(physical):
        if (repeats[(label, *values)] == 1 and len(values) == len(formats)
                and all(re.fullmatch(pattern, value) for pattern, value in zip(formats, values, strict=True))
                and all(Decimal(value) <= 100 for value in values[-(3 if accuracy else 1):])):
            by_literal[label + ''.join(values)].append((position, label, values))
    occurrences = Counter(map(_compact, lines))
    candidates = []
    previous = -1
    for number, line in enumerate(lines, 2):
        literal = _compact(line)
        matches = by_literal[literal]
        if len(matches) != 1 or occurrences[literal] != 1:
            continue
        position, label, values = matches[0]
        suffix = r'\s+'.join(map(re.escape, values))
        if accuracy:
            # The plain extractor may collapse the input-size superscript and
            # throughput onto one token. Physical columns still separate them.
            params, size, throughput, *scores = map(re.escape, values)
            suffix = params + r'\s+' + size + r'\s*' + throughput + r'\s+' + r'\s+'.join(scores)
        ending = re.search(r'\s+' + suffix + r'$', line)
        if ending is None or _compact(line[:ending.start()]) != label:
            continue
        if position <= previous:
            return []
        previous = position
        name = line[:ending.start()]
        if accuracy:
            side = values[1][:-1]
            values[1] = f'{side}×{side}'
        else:
            values[-1] += '%'
        candidates.append([number, name, values])
    labels = Counter(_compact(row[1]) for row in candidates)
    return [row for row in candidates if labels[_compact(row[1])] == 1]


def verified_imagenet_validation_tables(page, text):
    compact = _compact(text)
    if (page.get('/Rotate', 0) % 360 or not any(
            ''.join(fields) in compact for fields in (_ERROR_HEADER, _ACCURACY_HEADER))):
        return []
    plain = [line.strip() for line in text.splitlines() if line.strip()]
    # The wider tolerance keeps an input-size superscript with its numeric row.
    drawings = [(line[0]['y'], _tokens(line)) for line in _line_groups(drawing_runs(page), tolerance=4)]
    rules = horizontal_rules(page)
    accepted = []
    for start, header in enumerate(plain):
        signature = _compact(header)
        accuracy = signature == ''.join(_ACCURACY_HEADER)
        fields = _ACCURACY_HEADER if accuracy else _ERROR_HEADER
        if signature != ''.join(fields):
            continue
        if accuracy and (not start or _compact(plain[start - 1]) != ''.join(_ACCURACY_GROUPS)):
            continue
        end = next((i for i in range(start + 1, min(len(plain), start + 80)) if _CAPTION.match(plain[i])), None)
        if end is None:
            continue
        caption_lines = plain[end:end + (3 if accuracy else 5)]
        caption = re.sub(r'\bIma-\s+geNet\b', 'ImageNet', ' '.join(caption_lines))
        normalized_caption = _compact(caption).casefold()
        expected = (('throughputonandaccuracyonimagenet', 'imagenetreal', 'imagenetv2', 'noexternaldata')
                    if accuracy else ('imageclassificationperformanceontheimagenetvalidationset', '224×224'))
        if not all(term in normalized_caption for term in expected):
            continue
        for header_y, tokens in drawings:
            for left, right, first_rule_y in rules:
                if not 0 < first_rule_y - header_y < 12:
                    continue
                header_tokens = [t for t in tokens if left <= t['x'] <= right]
                if _compact(''.join(t['text'] for t in header_tokens)) != signature:
                    continue
                columns = _header_coordinates(header_tokens, fields)
                if columns is None or any(b - a < 8 for a, b in zip(columns, columns[1:])):
                    continue
                if accuracy:
                    groups = [line for y, line in drawings if 5 < header_y - y < 18
                              and _compact(''.join(t['text'] for t in line if left <= t['x'] <= right))
                              == ''.join(_ACCURACY_GROUPS)]
                    if len(groups) != 1:
                        continue
                    parent = [t['x'] for t in groups[0] if left <= t['x'] <= right]
                    if len(parent) != len(_ACCURACY_GROUPS) or any(abs(x - c) > 6
                            for x, c in zip(parent, columns[2:], strict=True)):
                        continue
                captions = [y for y, line in drawings if first_rule_y < y < header_y + 490
                            and _compact(''.join(t['text'] for t in line
                                                if left - 30 <= t['x'] <= right + 12)) == _compact(plain[end])]
                if len(captions) != 1:
                    continue
                rows = _rows(plain[start + 1:end],
                             _drawn_rows(drawings, columns, left, right, first_rule_y, captions[0]), accuracy)
                if len(rows) < 2:
                    continue
                groups = ([['', ['Params', 'Input size', 'Throughput (image/s)']],
                           ['ImageNet-1K', ['Top-1 accuracy']], ['ImageNet ReaL', ['Top-1 accuracy']],
                           ['ImageNet V2', ['Top-1 accuracy']]] if accuracy
                          else [['', ['Params (M)', 'GFLOPs']], ['ImageNet-1K', ['Top-1 error (%)']]])
                table = {'number': _CAPTION.match(plain[end])[1], 'caption': caption,
                         'classificationProjection': True, 'imagenetValidationProjection': True,
                         'tableData': {'groups': groups, 'rows': rows}}
                if table not in accepted:
                    accepted.append(table)
    counts = Counter(table['number'] for table in accepted)
    return [table for table in accepted if counts[table['number']] == 1]
