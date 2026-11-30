"""Verify a printed CIFAR classifier comparison against native PDF columns."""
import re
from collections import Counter

from core.pdf_benchmark_columns import _compact, _line_groups, _tokens
from core.pdf_classification_tables import _header_coordinates
from core.pdf_model_table import horizontal_rules
from core.pdf_table_columns import drawing_runs


_FIELDS = ('Network', '#ofParams', 'OutputFeat.Dim.', 'Depth', 'TrainingMem.', 'CIFAR-10', 'CIFAR-100')
_SIGNATURE = ''.join(_FIELDS)
_CAPTION = re.compile(r'^Table\s+([1-9]\d*)[.:]\s+Top-1 error rates?\s*\(%\)\s+on CIFAR datasets\.', re.I)
_INTEGER = r'\d+(?:,\d{3})*'
_DECIMAL = r'\d+(?:\.\d+)?'
_RATE = rf'(?:{_DECIMAL}(?:±{_DECIMAL})?|-)'
_OPTIONAL_INTEGER = rf'(?:{_INTEGER}|-)'
_FORMATS = (rf'(?:{_DECIMAL}M|-)', _OPTIONAL_INTEGER, _OPTIONAL_INTEGER, rf'(?:{_INTEGER}MB|-)', _RATE, _RATE)


def _drawn_glyphs(text):
    # The alternate extraction must contain the corresponding printed symbol.
    return _compact(text).translate({2: '×', 6: '±'})


def _row_match(tokens, label, values, centers):
    index = len(tokens)
    starts = []
    for expected in reversed(values):
        field = ''
        while index and len(field) < len(expected):
            index -= 1
            field = _drawn_glyphs(tokens[index]['text']) + field
        if field != expected:
            return False
        starts.append(tokens[index]['x'])
    drawn_label = _drawn_glyphs(''.join(token['text'] for token in tokens[:index]))
    # Some font encodings drop the Greek parameter symbol from drawing runs.
    if drawn_label not in {_compact(label), _compact(label).replace('α', '')}:
        return False
    low = centers[1] - (centers[2] - centers[1]) * .45
    high = centers[-1] + (centers[-1] - centers[-2]) * .95
    edges = [low, *((left + right) / 2 for left, right in zip(centers[1:], centers[2:])), high]
    return all(a <= x < b for x, a, b in zip(reversed(starts), edges[:-1], edges[1:], strict=True))


def _rows(raw, drawn, centers):
    confirmed = []
    previous = -1
    for number, line in enumerate(raw, 2):
        fields = line.rsplit(None, 6)
        if len(fields) != 7:
            return None
        label, *values = fields
        if not all(re.fullmatch(form, value) for form, value in zip(_FORMATS, values, strict=True)):
            return None
        matches = [index for index, tokens in enumerate(drawn) if _row_match(tokens, label, values, centers)]
        if len(matches) != 1 or matches[0] <= previous:
            return None
        previous, = matches
        confirmed.append([number, label, values])
    return confirmed


def verified_cifar_error_tables(page, text):
    if page.get('/Rotate', 0) % 360 or _SIGNATURE not in _compact(text):
        return []
    plain = [line.strip() for line in text.splitlines() if line.strip()]
    drawings = [(group[0]['y'], _tokens(group)) for group in _line_groups(drawing_runs(page))]
    rules = horizontal_rules(page)
    accepted = []
    for start, header in enumerate(plain):
        if _compact(header) != _SIGNATURE:
            continue
        end = next((i for i in range(start + 1, min(len(plain), start + 36))
                    if _CAPTION.match(plain[i])), None)
        if end is None or end < start + 3:
            continue
        caption = _CAPTION.match(plain[end])
        verified_caption = _compact(caption[0])
        for header_y, tokens in drawings:
            heading = [{**token, 'text': _compact(token['text'])} for token in tokens]
            if ''.join(token['text'] for token in heading) != _SIGNATURE:
                continue
            centers = _header_coordinates(heading, _FIELDS)
            if centers is None:
                continue
            for caption_y, caption_tokens in drawings:
                if not 0 < caption_y - header_y < 340:
                    continue
                if not _drawn_glyphs(''.join(t['text'] for t in caption_tokens)).startswith(verified_caption):
                    continue
                widths = {(left,right) for left,right,y in rules
                          if 0 < y - header_y < 12 and left <= centers[0] < centers[-1] <= right}
                for left,right in widths:
                    if not any(l == left and r == right and 0 < caption_y - y < 26 for l,r,y in rules):
                        continue
                    drawn = [[token for token in line if left <= token['x'] <= right]
                             for y, line in drawings if header_y < y < caption_y]
                    rows = _rows(plain[start + 1:end], drawn, centers)
                    if not rows:
                        continue
                    table = {'number':caption[1], 'caption':caption[0], 'classificationProjection':True,
                             'cifarErrorProjection':True, 'tableData':{
                         'groups':[['', ['Params', 'Output feature dimension', 'Depth', 'Training memory']],
                                   ['CIFAR-10',['Top-1 error (%)']], ['CIFAR-100',['Top-1 error (%)']]],
                         'rows':rows}}
                    if table not in accepted:
                        accepted.append(table)
    counts = Counter(t['number'] for t in accepted)
    return [t for t in accepted if counts[t['number']] == 1]
