"""Verify slashed PSNR/SSIM/LPIPS columns from independently drawn PDF groups."""
from collections import Counter
import re

from core.pdf_benchmark_columns import _compact, _line_groups, _tokens
from core.pdf_model_table import horizontal_rules
from core.pdf_table_columns import drawing_runs


_CAPTION = re.compile(r'^Table\s+(\d+)[.:]', re.I)
_METRICS = 'PSNR↑/SSIM↑/LPIPS↓'
_NUMBER = re.compile(r'\d+\.\d+')
_VARIANT = re.compile(r'([A-Za-z0-9][\w.-]*?)(?:\s*\[\d+\])?[\s-]*(?:\((Random|SfM)\)|(Random|SfM)\.?)', re.I)


def _row_label(label):
    if match := _VARIANT.fullmatch(label):
        return f'{match[1]} / {(match[2] or match[3]).lower()}'
    return label


def _dataset(label):
    return re.sub(r'\s+\[\d+\]$', '', label)


def _within(x, edges):
    return next((i for i, (left, right) in enumerate(zip(edges, edges[1:])) if left <= x < right), None)


def _columns(tokens, edges):
    result = [[] for _ in edges[1:]]
    outside = []
    for t in tokens:
        index = _within(t['x'], edges)
        (outside if index is None else result[index]).append(t['text'])
    return outside, result


def _table_rows(physical, raw, edges):
    rows = []
    plain_count = Counter(_compact(line) for line in raw)
    drawing = {}
    for tokens in physical:
        if any(token['x'] >= edges[-1] for token in tokens):
            continue
        name, columns = _columns(tokens, edges)
        if not name or any(len(column) != 5 or column[1::2] != ['/', '/']
                           or not all(_NUMBER.fullmatch(value) for value in column[::2]) for column in columns):
            continue
        spelling = _compact(''.join([*name, *[v for column in columns for v in column]]))
        drawing.setdefault(spelling, []).append(
            (_row_label(' '.join(name)), [value for column in columns for value in column[::2]]))
    for number, line in enumerate(raw, 2):
        key = _compact(line)
        matched = drawing.get(key, [])
        if plain_count[key] == 1 and len(matched) == 1:
            label, values = matched[0]
            rows.append([number, label, values])
    counts = Counter(label for _, label, _ in rows)
    return [row for row in rows if counts[row[1]] == 1]


def verified_triplet_tables(page, text):
    if page.get('/Rotate', 0) % 360 or _METRICS not in _compact(text):
        return []
    plain = [line.strip() for line in text.splitlines() if line.strip()]
    lines = [(line[0]['y'], _tokens(line)) for line in _line_groups(drawing_runs(page))]
    drawn = [(y, tokens, _compact(''.join(t['text'] for t in tokens))) for y, tokens in lines if tokens]
    rules = horizontal_rules(page)
    tables = []
    for i, line in enumerate(plain):
        literal = _compact(line)
        count = literal.count(_METRICS)
        if not 2 <= count <= 6 or literal != _METRICS * count or i < 2:
            continue
        headers = [(y, tokens) for y, tokens, printed in drawn if printed == literal]
        captions = [j for j in range(max(0, i - 6), i - 1) if _CAPTION.match(plain[j])]
        if len(headers) != 1 or len(captions) != 1:
            continue
        caption_index, = captions
        y, metrics = headers[0]
        if len(metrics) != count * 8:
            continue
        starts = [metrics[j]['x'] for j in range(0, len(metrics), 8)]
        edges = [starts[0] - 18, *((metrics[j-1]['x'] + metrics[j]['x']) / 2
                                  for j in range(8, len(metrics), 8)), metrics[-1]['x'] + 14]
        if any(right - left < 26 for left, right in zip(edges, edges[1:])):
            continue
        dataset_heading = _compact(plain[i-1])
        datasets = [(at, tokens) for at, tokens, printed in drawn
                    if 3 < y - at < 19 and printed == dataset_heading]
        if len(datasets) != 1:
            continue
        dataset_y, dataset_tokens = datasets[0]
        outside, grouped = _columns(dataset_tokens, edges)
        names = [_dataset(' '.join(group)) for group in grouped]
        if outside or len(set(names)) != count or not all(names):
            continue
        starts_frame = [(left, right, top) for left, right, top in rules
                        if 0 < dataset_y - top <= 18 and left < edges[0] and right > metrics[-1]['x']]
        if len(starts_frame) != 1:
            continue
        left, right, top = starts_frame[0]
        caption_lines = [_compact(raw) for raw in plain[caption_index:i-1]]
        drawn_caption = [printed for at, _, printed in drawn if top-65 <= at < top]
        if len(caption_lines) > len(drawn_caption) or drawn_caption[-len(caption_lines):] != caption_lines:
            continue
        edges[-1] = min(edges[-1], right + 2)
        aligned_rules = sorted(at for x1, x2, at in rules if abs(x1-left)<=2 and abs(x2-right)<=2
                               and y < at <= y + 170)
        if len(aligned_rules) < 2 or aligned_rules[0] - y > 8:
            continue
        _, *stops = aligned_rules
        # The following numbered section bounds the table independently of
        # page-wide horizontal graphics. Accept only literal complete rows.
        end = next((j for j in range(i+1, min(i+32,len(plain)))
                    if _CAPTION.match(plain[j]) or re.match(r'^\d+(?:\.\d+)*\s+[A-Z]',plain[j])),
                   min(i+32,len(plain)))
        rows = _table_rows([ts for at, ts, _ in drawn if aligned_rules[0] < at < stops[-1]], plain[i+1:end], edges)
        if len(rows) >= 2:
            tables.append({'number': _CAPTION.match(plain[caption_index])[1],
                           'caption':' '.join(plain[caption_index:i-1]), 'tripletProjection':True,
                           'tableData':{'groups':[[name,['PSNR','SSIM','LPIPS']] for name in names], 'rows':rows}})
    counts = Counter(table['number'] for table in tables)
    return [table for table in tables if counts[table['number']] == 1]


_COMPACT_METRIC_HEADER = re.compile(r'^Method((?:PSNR↑SSIM↑LPIPS↓){2,6})$')
_CLEAN_CELL = re.compile(r'(?:\d+\.\d+|[-–—])')


def _table_with_trailing_caption(plain, index, count, lines, rules):
    """Require a named caption, header separator, matching groups and every complete row."""
    if index == 0:
        return None
    captions = [row for row in range(index + 3, min(index + 24, len(plain))) if _CAPTION.match(plain[row])]
    headers = [(y, tokens) for y, tokens, text in lines if text == _compact(plain[index])]
    if len(headers) != 1 or len(captions) != 1:
        return None
    caption_index, = captions
    header_y, tokens = headers[0]
    caption = plain[caption_index]
    caption_measures = [y for y, _, text in lines if text == _compact(caption) and 0 < y - header_y < 235]
    if len(caption_measures) != 1:
        return None
    caption_y, = caption_measures
    metric_tokens = [t for t in tokens if t['text'] in ('PSNR', 'SSIM', 'LPIPS')]
    xs = [t['x'] for t in metric_tokens]
    if len(xs) != 3 * count or any(b - a < 10 for a,b in zip(xs, xs[1:])):
        return None
    stops = [(left, right, y) for left, right, y in rules if 0 < y - header_y <= 7 and left < xs[0] and right > xs[-1]]
    if len(stops) != 1:
        return None
    left, right, separator = stops[0]
    limits = [xs[0] - 4, *((a+b)/2 for a,b in zip(xs, xs[1:])), right + 1]
    down_arrows = [token['x'] for token in tokens if token['text'] == '↓']
    if len(down_arrows) != count or any(
        not xs[index * 3 - 1] < arrow < xs[index * 3]
        for index, arrow in enumerate(down_arrows[:-1], 1)
    ):
        return None
    bands = [limits[0], *((arrow + xs[index * 3]) / 2
                          for index, arrow in enumerate(down_arrows[:-1], 1)), limits[-1]]
    heads = sorted((t for y, tokens, _ in lines if 4 < header_y - y <= 17
                    for t in tokens if limits[0] <= t['x'] < limits[-1]), key=lambda t:t['x'])
    if _compact(''.join(t['text'] for t in heads)) != _compact(plain[index - 1]):
        return None
    groups = [' '.join(t['text'] for t in heads if a <= t['x'] < b) for a, b in zip(bands, bands[1:])]
    groups = [_dataset(name.replace(" ◦", "◦")) for name in groups]
    if len(groups) != count or len(set(groups)) != count or not all(groups):
        return None
    drawn = [(tokens, text) for y, tokens, text in lines if separator < y < caption_y]
    literals = list(map(_compact,plain[index + 1:caption_index]))
    if len(set(literals)) != len(literals) or [text for _, text in drawn] != literals:
        return None
    rows = []
    for ordinal, (tokens, _) in enumerate(drawn, 2):
        if any(t['x'] < left - 2 or t['x'] >= limits[-1] for t in tokens):
            return None
        label = _dataset(' '.join(t['text'] for t in tokens if t['x'] < limits[0]))
        values = [''.join(t['text'] for t in tokens if a <= t['x'] < b) for a, b in zip(limits, limits[1:])]
        if not label or not all(_CLEAN_CELL.fullmatch(v) for v in values):
            return None
        rows.append([ordinal, label, values])
    if not rows or len({row[1] for row in rows}) != len(rows):
        return None
    return {'number': _CAPTION.match(caption)[1], 'caption': caption, 'tripletProjection': True,
            'tableData': {'groups': [[name, ['PSNR', 'SSIM', 'LPIPS']] for name in groups], 'rows': rows}}


def verified_plain_triplet_tables(page, text):
    """Verify individually drawn triplets with a separator and a trailing caption."""
    if page.get('/Rotate', 0) % 360:
        return []
    plain = [line.strip() for line in text.splitlines() if line.strip()]
    candidates = [(i, len(match[1]) // len('PSNR↑SSIM↑LPIPS↓')) for i, line in enumerate(plain)
                if (match := _COMPACT_METRIC_HEADER.fullmatch(_compact(line)))]
    if not candidates or len(candidates) > 4:
        return []
    lines = [(line[0]['y'], tokens, _compact(''.join(t['text'] for t in tokens)))
           for line in _line_groups(drawing_runs(page, modern_encoding=True)) if (tokens := _tokens(line))]
    rules = horizontal_rules(page)
    tables = [table for i, count in candidates
              if (table := _table_with_trailing_caption(plain, i, count, lines, rules))]
    counts = Counter(table['number'] for table in tables)
    return [t for t in tables if counts[t['number']] == 1]
