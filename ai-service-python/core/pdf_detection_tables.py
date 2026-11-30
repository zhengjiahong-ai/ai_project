"""Verify object-detection speed and COCO AP in their original table rows."""
from collections import Counter
import re

from core.pdf_benchmark_columns import _compact, _line_groups, _tokens
from core.pdf_model_table import horizontal_rules
from core.pdf_table_columns import drawing_runs


_CAPTION = re.compile(r'^Table\s+(\d+)[.:]')
_AP_SUFFIX = r'APvalAPval'
_FPS_HEADER = 'ModelBackboneDataset#Params(M)FPSbs=1' + _AP_SUFFIX + '50'
_LATENCY_HEADER = 'Model#Params.GFLOPsLatency(ms)' + _AP_SUFFIX + '50APval75APvalSAPvalMAPvalL'
_GROUP = re.compile(r'^(?:Non-)?End-to-end Real-time Object Detectors(?: \(Pretrained on [^()]+\))?$', re.I)
_NUMBER = re.compile(r'\d+(?:\.\d+)?')
_FPS_ROW = re.compile(
    r'[A-Za-z][\w.-]+\s+\w+\s+\w+\s+\d+\s+\d+\s+\d+\.\d+'
    r'(?:\s*\([↑↓]\s*\d+\.\d+\))?\s*\d+\.\d+(?:\s*\([↑↓]\s*\d+\.\d+\))?')
_LATENCY_ROW = re.compile(
    r'[A-Za-z][\w.-]+(?: \(Ours\))?\s+\d+(?:\.\d+)?[MK]\s+\d+'
    r'\s+\d+\.\d+\s+\d+\.\d+(?:\s+(?:\d+\.\d+|-)){5}')
_AP_RANGE_COLUMNS = ('50:95', '50', '75', 'S', 'M', 'L')
_AP_RANGE_HEADER = 'Model#Param.(M)FLOPs(G)' + ''.join(f'APval{x}(%)' for x in _AP_RANGE_COLUMNS)
_FORWARD_HEADER = 'Model#Param.(M)FLOPs(G)APval(%)Latency(ms)Latencyf(ms)'
_CELL = r'(?:\d+(?:\.\d+)?|[-–—])'
_AP_RANGE_ROW = re.compile(rf'(?P<label>\S.{{0,85}}?)\s+{_CELL}\s+{_CELL}'
                           rf'\s+(?P<ap>\d+(?:\.\d+)?)(?:\s+{_CELL}){{5}}')
_FORWARD_ROW = re.compile(
    rf'(?P<label>\S.{{0,85}}?)\s+{_CELL}\s+{_CELL}\s+(?P<ap>{_CELL})'
    rf'(?:\s*/\s*(?P<marked>\d+(?:\.\d+)?)\s*†)?\s*(?P<total>{_CELL})\s+(?P<forward>{_CELL})')
_BATCH_HEADER = 'MethodInputSizeAPvalAPval50FPSFPSLatencyParamsFLOPs(bs=1)(bs=32)(bs=1)'
_ENGINE_HEADER = 'MethodBackboneSizeFPS(v100)APAP50AP75APSAPMAPLw/oTRTwithTRT'
_BATCH_TITLES = ('Method', 'Input', 'Size', 'AP', 'AP', 'FPS', 'FPS', 'Latency', 'Params', 'FLOPs')
_ENGINE_TITLES = ('Method', 'Backbone', 'Size', 'AP', 'AP', '50', 'AP', '75', 'AP', 'S', 'AP', 'M', 'AP', 'L')
_PERCENT = r'\d+(?:\.\d+)?%'
_BATCH_AP = rf'(?:{_PERCENT}(?:‡|\s*/\s*{_PERCENT}‡)?|-)'
_BATCH_ROW = re.compile(rf'.+?\s+\d+\s+(?P<ap>{_BATCH_AP})\s+(?P<ap50>{_BATCH_AP})\s+')
_ENGINE_AP = re.compile(rf'(?:{_PERCENT}|-)')


def _protocol_header(physical, batch):
    titles = _BATCH_TITLES if batch else _ENGINE_TITLES
    matches = [(y, tokens) for y, tokens, _ in physical if tuple(t['text'] for t in tokens) == titles]
    if len(matches) != 1:
        return None
    y, tokens = matches[0]
    x = [t['x'] for t in tokens]
    annotations = [(text, [t['x'] for t in line]) for yy, line, text in physical if y < yy < y + 6]
    if batch:
        groups = [positions for text, positions in annotations if text == '(bs=1) (bs=32) (bs=1)']
        subscripts = [[t['x'] for t in line] for yy, line, text in physical if 0 < y - yy < 6 and text == 'val val']
        ap50 = [line[0]['x'] for yy, line, text in physical if 0 < yy - y < 6 and text == '50']
        if (len(groups) != 1 or len(subscripts) != 1
                or len(ap50) != 1 or not x[4] < ap50[0] < x[5]
                or not all(left < position < right for position, left, right in zip(groups[0], x[5:8], x[6:9]))
                or not all(left < position < right for position, left, right in zip(subscripts[0], x[3:5], x[4:6]))):
            return None
        return y, [x[0], (x[1] + x[2]) / 2, *x[3:]]
    groups = [positions for text, positions in annotations if text == 'w/o TRT with TRT']
    engines = [line for yy, line, text in physical if 0 < y - yy < 6 and text == 'FPS (v100)']
    if len(groups) != 1 or len(engines) != 1:
        return None
    without, trt_left, with_engine, trt_right = groups[0]
    if not (x[2] < without < trt_left < engines[0][0]['x'] < engines[0][1]['x']
            < with_engine < trt_right < x[3]):
        return None
    return y, [*x[:3], (without + trt_left) / 2, (with_engine + trt_right) / 2, x[3], *x[4::2]]


def _protocol_cells(tokens, centers, batch):
    boundaries = [(left + right) / 2 for left, right in zip(centers, centers[1:])]
    boundaries[0] = centers[1] - (13 if batch else 4)
    if not batch:
        boundaries[1] = centers[2] - 11
    cells = [[] for _ in centers]
    for token in tokens:
        index = sum(token['x'] >= boundary for boundary in boundaries)
        cells[index].append(token['text'])
    return [' '.join(cell) for cell in cells]


def _batch_results(values, raw):
    size, ap, ap50, fps1, fps32, latency, params, flops = values
    literal = _BATCH_ROW.match(raw)
    if (not size.isdecimal() or not literal
            or any(_compact(literal[key].replace('‡', '')) != _compact(cell)
                   for key, cell in (('ap', ap), ('ap50', ap50)))
            or not all(_NUMBER.fullmatch(v) or v == '-' for v in (fps1, fps32))
            or not re.fullmatch(rf'(?:{_NUMBER.pattern} ms|-)', latency)
            or not re.fullmatch(rf'{_NUMBER.pattern} M', params) or not re.fullmatch(rf'{_NUMBER.pattern} G', flops)):
        return None
    # The plain layer preserves the superscript even when the drawing layer
    # emits its font glyph separately. Its AP values already match by column.
    first, sep, second = literal['ap'].removesuffix('‡').partition('/')
    if sep:
        ap, distilled = first.strip(), second.strip()
    elif literal['ap'].endswith('‡'):
        ap, distilled = '-', first
    else:
        ap, distilled = first, '-'
    return [ap, distilled, fps1, fps32, latency.removesuffix(' ms')]


def _engine_results(values):
    backbone, size, without, with_engine, ap, *specific_ap = values
    if (not backbone or not size.isdecimal() or not all(_ENGINE_AP.fullmatch(v) for v in (ap, *specific_ap))
            or not all(_NUMBER.fullmatch(v) or v == '-' for v in (without, with_engine))):
        return None
    return [ap, without, with_engine]


def _protocol_results(plain, physical, rules, batch):
    signature = _BATCH_HEADER if batch else _ENGINE_HEADER
    indices = [i for i, line in enumerate(plain) if _compact(line) == signature]
    header = _protocol_header(physical, batch)
    if len(indices) != 1 or header is None:
        return None
    start, = indices
    header_y, centers = header
    end = next((i for i in range(start + 1, len(plain)) if _CAPTION.match(plain[i])), None)
    if end is None:
        return None
    caption_positions = [y for y, _, text in physical if _compact(text) == _compact(plain[end])]
    if len(caption_positions) != 1:
        return None
    caption_y, = caption_positions
    spans = sorted(y for x1, x2, y in rules if x1 <= centers[0] < centers[-1] <= x2)
    top = next((y for y in spans if header_y < y <= header_y + 15), None)
    bottom = next((y for y in reversed(spans) if 0 < caption_y - y <= 26), None)
    if top is None or bottom is None or bottom <= top:
        return None
    caption = ' '.join(plain[end:end + 5])
    protocol = (('COCO2017val', 'TeslaT4', 'FP16-precision', 'TensorRT', 'self-distillation') if batch else
                ('COCO2017test-dev', 'FP32forw/otrt', 'FP16forwithtrt'))
    if not all(term in _compact(caption) for term in protocol):
        return None
    eligible = {}
    for y, tokens, text in physical:
        if top < y < bottom and abs(tokens[0]['x'] - centers[0]) <= 3:
            eligible.setdefault(_compact(text), []).append((y, tokens))
    rows = []
    previous_y = top
    for number, raw in enumerate(plain[start + 1:end], 2):
        matches = eligible.get(_compact(raw.replace('‡', '') if batch else raw), ())
        if len(matches) != 1:
            continue
        y, tokens = matches[0]
        if y <= previous_y:
            return None
        previous_y = y
        label, *values = _protocol_cells(tokens, centers, batch)
        result = _batch_results(values, raw) if batch else _engine_results(values)
        if result:
            label = re.sub(r'\[\s*(\d+)\s*\]$', r'[\1]', label)
            rows.append([number, label, result])
    if len(rows) < 2:
        return None
    metrics = (['APval (%)', 'APval (%) with self-distillation', 'FPS bs=1', 'FPS bs=32', 'Latency (ms) bs=1'] if batch
               else ['AP (%)', 'FPS V100 without TensorRT (FP32)', 'FPS V100 with TensorRT (FP16)'])
    return {'number': _CAPTION.match(plain[end])[1], 'caption': caption, 'detectionProjection': True,
            'comparisonProtocolProjection': True, 'tableData': {'groups': [['', metrics]], 'rows': rows}}


def _lines(page):
    for line in _line_groups(drawing_runs(page)):
        tokens = _tokens(line)
        if tokens:
            yield line[0]['y'], tokens, ' '.join(t['text'] for t in tokens)


def _below_rule(top, bottom, left, right, rules):
    return any(top < y < bottom and x1 <= left and x2 >= right for x1, x2, y in rules)


def _latency_rows(body, physical, header, rules):
    _, columns, _ = header
    if [t['text'] for t in columns] != [
            'Model', '#Params.', 'GFLOPs', 'Latency', '(ms)', 'AP', 'AP', 'AP', 'AP', 'AP', 'AP']:
        return []
    x = [t['x'] for t in columns]
    group = None
    y = header[0]
    group_end = None
    rows = []
    for number, raw in enumerate(body, 2):
        if _GROUP.fullmatch(raw):
            matches = [line_y for line_y, _, literal in physical
                       if line_y > y and _compact(literal) == _compact(raw)]
            if len(matches) != 1 or not _below_rule(y, matches[0], x[0], x[-1], rules):
                return []
            y, = matches
            group_end = next((line_y for line_y, _, literal in physical
                              if line_y > y and _GROUP.fullmatch(literal)), float('inf'))
            group = raw
            continue
        if not (group and _LATENCY_ROW.fullmatch(raw)):
            continue
        matches = [(line_y, tokens) for line_y, tokens, literal in physical
                   if y < line_y < group_end and _compact(literal) == _compact(raw)]
        if len(matches) != 1:
            continue
        row_y, tokens = matches[0]
        label = tokens[:-9]
        if not label:
            continue
        _, _, latency, ap, *other = tokens[-9:]
        # Read the first AP column, before any AP50/75 or size-specific column.
        if (abs(label[0]['x'] - x[0]) > 3 or not x[3] <= latency['x'] < x[4] + 12
                or not x[5] - 6 <= ap['x'] < x[6] - 6
                or any(abs(token['x'] - reference) > 14 for token, reference in zip(other, x[6:]))):
            continue
        y = row_y
        rows.append([number, ' '.join(t['text'] for t in label) + ' / ' + group,
                     [latency['text'], ap['text']]])
    return rows


def _fps_rows(body, physical, header):
    _, columns, _ = header
    if [t['text'] for t in columns] != [
            'Model', 'Backbone', 'Dataset', '#Params', '(M)', 'FPS', 'bs', '=1', 'AP', 'AP']:
        return []
    x = [t['x'] for t in columns]
    rows = []
    for number, raw in enumerate(body, 2):
        if not _FPS_ROW.fullmatch(raw):
            continue
        matches = [tokens for _, tokens, text in physical if _compact(text) == _compact(raw)]
        if len(matches) != 1:
            continue
        tokens = matches[0]
        name, backbone, dataset, parameters, fps, ap = tokens[:6]
        if (abs(name['x'] - x[0]) > 3 or abs(backbone['x'] - x[1]) > 4
                or abs(dataset['x'] - x[2]) > 6 or not x[3] <= parameters['x'] < x[4] + 6
                or not x[5] <= fps['x'] < x[7] + 5 or not x[8] - 14 <= ap['x'] <= x[8] + 12
                or not _NUMBER.fullmatch(fps['text']) or not _NUMBER.fullmatch(ap['text'])):
            continue
        rows.append([number, name['text'], [dataset['text'], fps['text'], ap['text']]])
    return rows


def _comparison_columns(header, physical, *, forward):
    y, tokens, _ = header
    labels = [t['text'] for t in tokens]
    base = ['Model', '#Param.', '(M)', 'FLOPs', '(G)']
    if forward:
        if labels != ['Model', '#Param.(M)', 'FLOPs(G)', 'AP', '(%)', 'Latency(ms)', 'Latency', '(ms)']:
            return ()
        bounds = [tokens[i]['x'] for i in (3, 5, 6, 7)]
        subscripts = [(t['text'], t['x']) for yy, line, _ in physical if 0 < y - yy < 6 for t in line]
        if not (any(word == 'val' and bounds[0] < x < bounds[1] for word, x in subscripts)
                and any(word == 'f' and bounds[2] < x < bounds[3] for word, x in subscripts)):
            return ()
        return bounds
    if labels != base + ['AP', '(%)'] * 6:
        return ()
    delimiters = [(t['text'], t['x']) for yy, line, _ in physical if 0 < yy - y < 6 for t in line]
    ap_positions = [t['x'] for t in tokens if t['text'] == 'AP']
    if (tuple(word for word, _ in delimiters) != _AP_RANGE_COLUMNS or
            not all(x < actual < x + 20 for x, (_, actual) in zip(ap_positions, delimiters))):
        return ()
    return ap_positions[:2]


def _comparison_rows(body, physical, header, rules, *, forward):
    bounds = _comparison_columns(header, physical, forward=forward)
    if not bounds:
        return []
    header_y, headings, _ = header
    left, right = headings[0]['x'], headings[-1]['x']
    rules = sorted(y for x1, x2, y in rules if x1 <= left < right <= x2 and y > header_y)
    if len(rules) < 2:
        return []
    first, last = rules[0], rules[-1]
    drawn = {}
    for y, tokens, line in physical:
        if first < y < last and abs(tokens[0]['x'] - left) <= 3:
            drawn.setdefault(_compact(line), []).append((y, tokens))
    rows = []
    pattern = _FORWARD_ROW if forward else _AP_RANGE_ROW
    prior_y = header_y
    for index, raw in enumerate(body, 2):
        match = pattern.fullmatch(raw)
        if not match:
            break
        physical_rows = drawn.get(_compact(raw.replace('†', '')) if forward else _compact(raw), ())
        if len(physical_rows) != 1:
            continue
        y, tokens = physical_rows[0]
        if y <= prior_y:
            return []
        prior_y = y
        if forward:
            ap, total, latency_only, end = bounds
            ap_cells = [t for t in tokens if ap - 5 <= t['x'] < total and t['text'] != '/']
            tail = tokens[-2:]
            primary, marked = match['ap'], match['marked']
            if ([t['text'] for t in ap_cells] != ([primary, marked] if marked else [primary])
                    or [t['text'] for t in tail] != [match['total'], match['forward']]
                    or not (total <= tail[0]['x'] < latency_only <= tail[1]['x'] < end)):
                continue
            if marked and not any(text == '†' and 0 < y - yy < 6
                                  and ap_cells[-1]['x'] < line[0]['x'] < total
                                  for yy, line, text in physical):
                continue
            rows.append([index, match['label'], [primary, match['total'], match['forward'], marked or '-']])
        else:
            ap = [t['text'] for t in tokens if bounds[0] <= t['x'] < bounds[1]]
            if ap == [match['ap']]:
                rows.append([index, match['label'], ap])
    return rows


def verified_detection_tables(page, text, *, comparison_columns=False):
    protocol_headers = comparison_columns and any(header in _compact(text) for header in (_BATCH_HEADER, _ENGINE_HEADER))
    from core import pdf_detection_measurement_tables as measurement

    measurement_header = comparison_columns == 2 and measurement.applies(text)
    if (page.get('/Rotate', 0) % 360 or not (protocol_headers or measurement_header
            or re.search(r'\bModel\s+(?:#Params?\.|Backbone\s+Dataset)', text))):
        return []
    plain = [line.strip() for line in text.splitlines() if line.strip()]
    physical = list(_lines(page))
    rules = horizontal_rules(page)
    tables = ([table for batch in (True, False) if (table := _protocol_results(plain, physical, rules, batch))]
              if protocol_headers else [])
    if measurement_header and (table := measurement.project(plain, physical, rules)):
        tables.append(table)
    for i, caption in enumerate(plain):
        number = _CAPTION.match(caption)
        if not number:
            continue
        caption_positions = [y for y, _, text in physical if _compact(text) == _compact(caption)]
        if len(caption_positions) != 1:
            continue
        caption_y, = caption_positions
        for j in range(i + 1, min(i + (7 if comparison_columns else 4), len(plain))):
            signature = _compact(''.join(plain[j:j + 2]))
            latency = _compact(''.join(plain[j:j + 6])) == _LATENCY_HEADER
            forward = comparison_columns and _compact(plain[j]) == _FORWARD_HEADER
            average_precision = comparison_columns and _compact(''.join(plain[j:j + 7])) == _AP_RANGE_HEADER
            if forward or average_precision:
                headers = [row for row in physical if caption_y < row[0] <= caption_y + 72
                           and row[2].startswith('Model ')]
                if len(headers) != 1:
                    continue
                header, = headers
                if forward and not ('†' in ' '.join(plain[i:j]) and
                                    any('without post-processing' in line and '†' in line
                                        for y, _, line in physical if caption_y < y < header[0])):
                    continue
                rows = _comparison_rows(plain[j + (1 if forward else 7):], physical, header, rules,
                                        forward=forward)
                if len(rows) >= 2:
                    metrics = ['APval', 'Latency (ms)', 'Latencyf (ms)', 'APval †'] if forward else ['APval']
                    tables.append({'number': number[1], 'caption': ' '.join(plain[i:j]),
                        'detectionProjection': True, 'comparisonProtocolProjection': True,
                        'tableData': {'groups': [['', metrics]], 'rows': rows}})
                continue
            if not latency and signature != _FPS_HEADER:
                continue
            headers = [row for row in physical if caption_y < row[0] <= caption_y + 72
                       and row[2].startswith('Model ') and ' AP AP' in row[2]]
            if len(headers) != 1:
                continue
            header, = headers
            caption_lines = [_compact(line) for line in plain[i:j]]
            drawn_caption = [_compact(literal) for y, _, literal in physical if caption_y <= y < header[0]]
            if drawn_caption[:len(caption_lines)] != caption_lines:
                continue
            first = j + (6 if latency else 2)
            if latency:
                end = next((k for k in range(first, len(plain)) if not (
                    _GROUP.fullmatch(plain[k]) or _LATENCY_ROW.fullmatch(plain[k])
                    or '⋆' in plain[k] and len(plain[k]) < 130 and re.search(r'\d+\.\d+\s+\d+\.\d+', plain[k]))),
                    len(plain))
                eligible = [row for row in physical if header[0] < row[0] <= header[0] + 460]
                rows = _latency_rows(plain[first:end], eligible, header, rules)
                metrics = ['Latency (ms)', 'APval']
            else:
                end = next((k for k in range(first, len(plain))
                            if not _FPS_ROW.fullmatch(plain[k].replace('∗', ' '))),
                           len(plain))
                limit = next((y for y, _, content in physical if y > header[0]
                              and re.match(r'^(?:Table\s+\d+[.:]|\d+\.\d+\s+[A-Z])', content)), header[0] + 160)
                eligible = [row for row in physical if header[0] < row[0] < limit]
                rows = _fps_rows(plain[first:end], eligible, header)
                metrics = ['Dataset', 'FPS bs=1', 'APval']
            if len(rows) >= 2:
                tables.append({'number': number[1], 'caption': ' '.join(plain[i:j]), 'detectionProjection': True,
                               'tableData': {'groups': [['', metrics]], 'rows': rows}})
    counts = Counter(table['number'] for table in tables)
    return [table for table in tables if counts[table['number']] == 1]
