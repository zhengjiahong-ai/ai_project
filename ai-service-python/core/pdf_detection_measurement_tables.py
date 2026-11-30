"""Project ruled detection tables with units printed in their column headings."""

import re

from core.pdf_benchmark_columns import _compact


_CAPTION = re.compile(r'^Table\s+(\d+)[.:]')
_DECIMAL = re.compile(r'\d+(?:\.\d+)?')
_LATENCY_HEADER = 'ModelInputshapeParams(M)↓FLOPs(G)↓Latency(ms)↓AP(%)↑AP50(%)↑'
_FPS_HEADER = 'MethodBackboneSizeFPSAP(%)AP50AP75APSAPMAPL'
_LATENCY_TITLES = ('Model', 'Input', 'shape', 'Params(M)', '#', 'FLOPs(G)', '#',
                   'Latency(ms)', '#', 'AP(%)', '"', 'AP50(%)', '"')
_FPS_TITLES = ('Method', 'Backbone', 'Size', 'FPS', 'AP', '(%)', 'AP', '50',
              'AP', '75', 'AP', 'S', 'AP', 'M', 'AP', 'L')
_SHAPE_GLYPH = re.compile(r'(?<=\d)\s*\x02\s*(?=\d)')


def applies(text):
    return any(heading in _compact(text) for heading in (_LATENCY_HEADER, _FPS_HEADER))


def _row_key(text):
    return _compact(_SHAPE_GLYPH.sub('×', text))


def _header(physical, latency):
    title = _LATENCY_TITLES if latency else _FPS_TITLES
    matches = [(y, tokens) for y, tokens, _ in physical if tuple(t['text'] for t in tokens) == title]
    if len(matches) != 1:
        return None
    y, tokens = matches[0]
    x = [t['x'] for t in tokens]
    if latency:
        return y, [x[0], (x[1] + x[2]) / 2, x[3], x[5], x[7], x[9], x[11]]
    if not any(0 < yy - y < 8 and text == '(V100)'
               and abs(line[0]['x'] - x[3]) < 5 for yy, line, text in physical):
        return None
    return y, [*x[:5], *x[6::2]]


def _cells(tokens, columns, latency):
    boundaries = [(left + right) / 2 for left, right in zip(columns, columns[1:])]
    # Method names and citation markers are left aligned. Input shape and size
    # begin just before the next heading, even when centred below two words.
    boundaries[0] = columns[1] - (15 if latency else 4)
    if not latency:
        boundaries[1] = columns[2] - 9
    parts = [[] for _ in columns]
    for token in tokens:
        parts[sum(token['x'] >= x for x in boundaries)].append(token['text'])
    return [' '.join(part) for part in parts]


def _values(cells, latency):
    label, *values = cells
    if not label:
        return None
    if latency:
        shape, parameters, flops, speed, ap, ap50 = values
        shape = _row_key(shape)
        if not re.fullmatch(r'\d+(?:×\d+|\(LB\))', shape):
            return None
        if not all(_DECIMAL.fullmatch(v) for v in (parameters, flops, speed, ap)) or not (
                _DECIMAL.fullmatch(ap50) or ap50 == '-'):
            return None
        return label, [shape, speed, ap + '%']
    backbone, size, speed, ap, *other_ap = values
    if (not backbone or not size.isdecimal() or not all(_DECIMAL.fullmatch(v) for v in (speed, ap))
            or not all(_DECIMAL.fullmatch(v) or v == '-' for v in other_ap)):
        return None
    return label, [size, speed, ap + '%']


def project(plain, physical, rules):
    """Require a unique table, matching literal rows and aligned drawing cells."""
    matching_headers = [(i, signature == _LATENCY_HEADER) for i, line in enumerate(plain)
                        if (signature := _compact(line)) in (_LATENCY_HEADER, _FPS_HEADER)]
    if len(matching_headers) != 1:
        return None
    (start, latency), = matching_headers
    header = _header(physical, latency)
    if header is None:
        return None
    y, columns = header
    captions = [i for i, line in enumerate(plain) if _CAPTION.match(line)]
    if latency:
        pos = next((i for i in reversed(captions) if 0 < start - i <= 5), None)
    else:
        pos = next((i for i in captions if i > start), None)
    if pos is None:
        return None
    positions = [yy for yy, _, line in physical if _compact(plain[pos]) == _compact(line)]
    if len(positions) != 1:
        return None
    caption_y, = positions
    spans = sorted(yy for l, r, yy in rules if l <= columns[0] < columns[-1] <= r and yy > y)
    top = next((yy for yy in spans if yy <= y + 14), None)
    if latency:
        if not 0 < y - caption_y <= 75 or len(spans) < 2:
            return None
        bottom = spans[-1]
        caption = ' '.join(plain[pos:start])
        if not all(word in _compact(caption) for word in ('COCOval2017', 'sameenvironment')):
            return None
        literals = plain[start + 1:next((i for i in captions if i > start), len(plain))]
    else:
        bottom = next((yy for yy in reversed(spans) if 0 < caption_y - yy <= 26), None)
        caption = ' '.join(plain[pos:pos + 2])
        if plain[start + 1:start + 2] != ['(V100)'] or 'COCO2017test-dev' not in _compact(caption):
            return None
        literals = plain[start + 2:pos]
    if top is None or bottom is None or bottom <= top:
        return None
    drawn = {}
    for yy, tokens, line in physical:
        if top < yy < bottom and abs(tokens[0]['x'] - columns[0]) <= (9 if latency else 3):
            drawn.setdefault(_row_key(line), []).append((yy, tokens))
    rows, previous = [], top
    for number, literal in enumerate(literals, 2):
        matches = drawn.get(_row_key(literal), ())
        if len(matches) != 1:
            continue
        yy, tokens = matches[0]
        if yy <= previous:
            return None
        previous = yy
        result = _values(_cells(tokens, columns, latency), latency)
        if result:
            label, values = result
            rows.append([number, re.sub(r'\[\s*(\d+)\s*\]$', r'[\1]', label), values])
    if len(rows) < 2:
        return None
    stage = 'COCO val2017' if latency else 'COCO 2017 test-dev'
    metrics = ['Input shape', 'Latency (ms)', 'AP (%)'] if latency else ['Input size', 'FPS V100', 'AP (%)']
    return {'number': _CAPTION.match(plain[pos])[1], 'caption': caption, 'detectionProjection': True,
            'comparisonProtocolProjection': True, 'tableData': {'groups': [[stage, metrics]], 'rows': rows}}
