"""Verify PDF tables with dataset separators and quality and efficiency columns."""
from collections import Counter
import re

from core.pdf_benchmark_columns import _line_groups, _tokens, _compact
from core.pdf_model_table import horizontal_rules
from core.pdf_table_columns import drawing_runs

HEADER = 'PSNR↑SSIM↑TrainTime↓#Params↓'
CAPTION = re.compile(r'^Table\s*(\d+)[.:]', re.I)
DATASET = re.compile(r'^[A-Za-z][\w .-]+\s*\[\d+\]\s*\([^()]+\)$')
NUMBER = r'\d+(?:\.\d+)?'
ROW = re.compile(rf'(?P<label>[A-Za-z].*?)\s+(?P<psnr>{NUMBER}|-)\s+(?P<ssim>{NUMBER}|-)\s+'
                 rf'(?P<time>{NUMBER}\s*(?:ms|s|min|hrs?|hours?)|-)\s+'
                 rf'(?P<params>[∼~]?\s*{NUMBER}(?:\s*-\s*{NUMBER})?\s*[KMB]|-)')


def verified_sectioned_efficiency_tables(page, text):
    """Use the ruled dataset boundaries to qualify each independently verified row."""
    if page.get('/Rotate', 0) % 360:
        return []
    raw = [line.strip() for line in text.splitlines() if line.strip()]
    if HEADER not in map(_compact, raw):
        return []
    lines = [(line[0]['y'], tokens) for line in _line_groups(drawing_runs(page, modern_encoding=True))
             if (tokens := _tokens(line))]
    rules = [rule for rule in horizontal_rules(page) if rule[1] - rule[0] > 45]
    tables = []
    for i, raw_header in enumerate(raw):
        if _compact(raw_header) != HEADER:
            continue
        candidates = [(y, tokens) for y, tokens in lines
                      if _compact(''.join(t['text'] for t in tokens)).startswith(HEADER)]
        if len(candidates) != 1:
            continue
        header_y, header_tokens = candidates[0]
        for j in range(i + 3, min(i + 63, len(raw))):
            caption = CAPTION.match(raw[j])
            if caption is None:
                continue
            caption_lines = [(y, tokens) for y, tokens in lines if 0 < y - header_y < 500
                             and _compact(''.join(t['text'] for t in tokens)) == _compact(raw[j])]
            if len(caption_lines) != 1:
                continue
            cap_y, _ = caption_lines[0]
            anchor = [rule for rule in rules if 2 < rule[2] - header_y < 9 and rule[1] - rule[0] > 150
                      and _compact(''.join(t['text'] for t in header_tokens
                                           if rule[0] <= t['x'] <= rule[1])) == HEADER]
            if len(anchor) != 1:
                continue
            left, right, header_rule = anchor[0]
            same_width = lambda rule: abs(rule[0] - left) <= 2 and abs(rule[1] - right) <= 2
            lower = [y for x, x2, y in rules if header_rule < y < cap_y and same_width((x, x2, y))]
            if not lower or not any(same_width(rule) and 5 <= header_y - rule[2] <= 15 for rule in rules):
                continue
            bottom = max(lower)
            if not 0 < cap_y - bottom <= 105:
                continue
            bounded = [(y, [t for t in ts if left - 1 <= t['x'] <= right + 1])
                       for y, ts in lines if header_rule < y < bottom]
            dataset_rows = [value for value in raw[i + 1:j] if DATASET.fullmatch(value)]
            dataset_text = {_compact(value): value for value in dataset_rows}
            sections = []
            for y, ts in bounded:
                name = dataset_text.get(_compact(''.join(t['text'] for t in ts)))
                paired_rules = sorted(rule for rule in rules if 2 < rule[2] - y < 9
                                      and (abs(rule[0] - left) < 2 or abs(rule[1] - right) < 2))
                if name and len(paired_rules) == 2:
                    a, b = paired_rules
                    if (abs(a[0] - left) > 2 or abs(b[1] - right) > 2
                            or not 3 < b[0] - a[1] < 24 or abs(a[2] - b[2]) >= 1):
                        continue
                    sections.append((y,name))
            if (len(sections) < 2 or len(dataset_rows) != len(dataset_text)
                    or [name for _, name in sections] != dataset_rows):
                continue
            headers = [t for t in header_tokens if left <= t['x'] <= right]
            if [t['text'] for t in headers] != ['PSNR', '↑', 'SSIM', '↑', 'Train', 'Time', '↓', '#', 'Params', '↓']:
                continue
            xs = [t['x'] for t in headers]
            edges = [xs[0] - 4, (xs[1] + xs[2]) / 2, (xs[3] + xs[4]) / 2, (xs[6] + xs[7]) / 2]
            rows = []
            for (start, name), (stop, _) in zip(sections, sections[1:] + [(bottom, '')]):
                ordinal = next(k for k in range(i + 1, j) if raw[k] == name)
                region = [(y, ts) for y, ts in bounded if start + 6 < y < stop]
                literals = Counter(_compact(''.join(t['text'] for t in ts)) for _,ts in region)
                for k, raw_row in enumerate(raw[ordinal + 1:j], ordinal + 1):
                    if DATASET.fullmatch(raw_row):
                        break
                    match = ROW.fullmatch(raw_row)
                    if not match or literals[_compact(raw_row)] != 1:
                        continue
                    ts = next(ts for _, ts in region if _compact(''.join(t['text'] for t in ts)) == _compact(raw_row))
                    columns = [[] for _ in range(5)]
                    for token in ts:
                        columns[sum(token['x'] >= edge for edge in edges)].append(token['text'])
                    if list(map(_compact, match.groups())) != [_compact(''.join(c)) for c in columns]:
                        continue
                    label = f"{match['label']} / {name}"
                    rows.append([k - i + 1, label, list(match.groups()[1:])])
            if rows:
                tables.append({'number': caption[1], 'caption': raw[j], 'sectionedEfficiencyProjection': True,
                               'tableData': {'groups': [['', ['PSNR', 'SSIM', 'Train Time', '# Params']]],
                                             'rows': rows}})
            break
    counts = Counter(table['number'] for table in tables)
    return [table for table in tables if counts[table['number']] == 1]
