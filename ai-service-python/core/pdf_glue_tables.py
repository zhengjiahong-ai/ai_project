"""Verify QNLI cells in published GLUE tables without mixing test and dev rows."""
import re
from collections import Counter

from core.pdf_benchmark_columns import _compact, _line_groups, _tokens
from core.pdf_cifar_error_tables import _row_match
from core.pdf_classification_tables import _header_coordinates
from core.pdf_table_columns import drawing_runs


_TEST = ('System', 'MNLI-(m/mm)', 'QQP', 'QNLI', 'SST-2', 'CoLA', 'STS-B', 'MRPC', 'RTE', 'Average')
_SECTIONED = ('MNLI', 'QNLI', 'QQP', 'RTE', 'SST', 'MRPC', 'CoLA', 'STS', 'WNLI', 'Avg')
_CAPTION = re.compile(r'^Table\s+([1-9]\d*)[.:]\s+(GLUE Test results|Results on GLUE)\b', re.I)
_DEVELOPMENT = 'Single-tasksinglemodelsondev'
_LEADERBOARD = 'Ensemblesontest'
_SCORE = r'-?\d{1,3}(?:\.\d+)?'
_PAIR = re.compile(rf'(?:{_SCORE}|-)(?:/(?:{_SCORE}|-))?\Z')


def _rows(lines, drawings, header, centers):
    sectioned = header == _SECTIONED
    metrics = header if sectioned else header[1:]
    # The sectioned header omits a method label. Align the metric positions
    # directly and give the generic coordinate verifier a leading method slot.
    verified = []
    previous = -1
    group = None if sectioned else 'GLUE test'
    groups_seen = set()
    for number, line in enumerate(lines, 2):
        label_text = _compact(line)
        if sectioned and (label_text == _DEVELOPMENT or label_text.startswith(_LEADERBOARD + '(')):
            next_group = 'GLUE dev / single model' if label_text == _DEVELOPMENT else 'GLUE test / ensemble'
            if next_group in groups_seen:
                return None
            matches = [i for i, tokens in enumerate(drawings)
                       if _compact(''.join(token['text'] for token in tokens)) == label_text]
            if len(matches) != 1 or matches[0] <= previous:
                return None
            previous, = matches
            groups_seen.add(next_group)
            group = next_group
            continue
        if not sectioned and number == 2 and re.fullmatch(r'(?:\d+(?:\.\d+)?k\s+){8}-', line):
            continue
        fields = line.rsplit(None, len(metrics))
        if group is None or len(fields) != len(metrics) + 1:
            return None
        model, *values = fields
        if not all(_PAIR.fullmatch(value) for value in values):
            return None
        score = values[metrics.index('QNLI')]
        if score != '-' and (not re.fullmatch(r'\d{1,3}(?:\.\d+)?', score) or float(score) > 100):
            return None
        matches = [i for i, tokens in enumerate(drawings)
                   if _row_match(tokens, model, values, centers)]
        if len(matches) != 1 or matches[0] <= previous:
            return None
        previous, = matches
        if score != '-':
            name = ''
            for token in drawings[previous]:
                name = (name + ' ' + token['text']).lstrip()
                if _compact(name) == _compact(model):
                    break
            verified.append([number, f'{name} / {group}', [score]])
    return verified


def verified_glue_tables(page, text):
    """Admit only tables whose plain text, physical columns and section labels agree."""
    if page.get('/Rotate', 0) % 360 or 'QNLI' not in text or 'GLUE' not in text:
        return []
    raw = [line.strip() for line in text.splitlines() if line.strip()]
    # Small-cap model suffixes can sit just below the numeric row baseline.
    drawn = [(group[0]['y'], _tokens(group)) for group in _line_groups(drawing_runs(page), tolerance=2.0)]
    accepted = []
    for index, line in enumerate(raw):
        header = next((profile for profile in (_TEST, _SECTIONED) if ''.join(profile) == _compact(line)), None)
        if header is None:
            continue
        end = next((i for i in range(index + 3, min(index + 26, len(raw))) if _CAPTION.match(raw[i])), None)
        if end is None:
            continue
        caption = _CAPTION.match(raw[end])
        if (header == _TEST) != caption[2].casefold().startswith('glue test'):
            continue
        for y, tokens in drawn:
            if ''.join(_compact(t['text']) for t in tokens) != ''.join(header):
                continue
            centers = _header_coordinates([{**token, 'text': _compact(token['text'])} for token in tokens], header)
            if centers is None:
                continue
            if header == _SECTIONED:
                centers = [centers[0] - 60, *centers]
            captions = [cy for cy, ct in drawn if 0 < cy - y < 300
                        and _compact(''.join(t['text'] for t in ct)).startswith(_compact(caption[0]))]
            if len(captions) != 1:
                continue
            rows = _rows(raw[index + 1:end], [row for ry, row in drawn if y < ry < captions[0]],
                         header, centers)
            if rows:
                table = {'number': caption[1], 'caption': raw[end], 'classificationProjection': True,
                         'glueProjection': True, 'tableData': {'groups': [['GLUE', ['QNLI']]], 'rows': rows}}
                if table not in accepted:
                    accepted.append(table)
    counts = Counter(table['number'] for table in accepted)
    return [table for table in accepted if counts[table['number']] == 1]
