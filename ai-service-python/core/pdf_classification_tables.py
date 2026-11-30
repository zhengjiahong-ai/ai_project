"""Verify printed classification accuracy and device latency against PDF columns."""
import re
from collections import Counter

from core.pdf_benchmark_columns import _compact, _line_groups, _tokens
from core.pdf_model_table import horizontal_rules
from core.pdf_table_columns import drawing_runs


_LAYOUTS = {
    "NetworkTop1ParamsMAddsCPU": (
        ("Network", "Top1", "Params", "MAdds", "CPU"),
        ("Top-1 (%)", "Params", "MAdds", "CPU latency (ms)"),
        (r"\d+(?:\.\d+)?", r"\d+(?:\.\d+)?[MK]", r"\d+(?:\.\d+)?[MK]", r"\d+(?:\.\d+)?ms|-"),
        ("ImageNet", "milliseconds", "singlelargecore"),
    ),
    "NetworkTop-1MAddsParamsP-1P-2P-3": (
        ("Network", "Top-1", "MAdds", "Params", "P-1", "P-2", "P-3"),
        ("Top-1 (%)", "MAdds", "Params", "Pixel 1 latency (ms)", "Pixel 2 latency (ms)", "Pixel 3 latency (ms)"),
        (r"\d+(?:\.\d+)?", r"\d+(?:\.\d+)?", r"\d+(?:\.\d+)?[MK]",
         r"\d+(?:\.\d+)?", r"\d+(?:\.\d+)?", r"\d+(?:\.\d+)?"),
        ("ImageNet", "Alllatenciesareinms", "singlelargecore"),
    ),
}
_CAPTION = re.compile(r"^Table\s+([1-9]\d*)[.:]\s")
_DEVICE_HEADER = ("Eval", "Param", "FLOPs", "GPU", "Mobile", "Top-1")
_DEVICE_SUBHEADER = ("Image", "Latency", "Latency", "Acc.")
_DEVICE_UNITS = ("Size", "(M)", "(G)", "(ms)", "(ms)", "(%)")
_DECIMAL = r"\d+(?:\.\d+)?"


def _header_coordinates(tokens, fields):
    positions = []
    remaining = iter(tokens)
    for field in fields:
        label = ""
        for cell in remaining:
            if not label:
                positions.append(cell["x"])
            label += cell["text"]
            if label == field:
                break
            if not field.startswith(label):
                return None
        else:
            return None
    return positions


def _confirmed_rows(raw, drawings, centers, formats, *, allow_partial=False):
    gap = centers[2] - centers[1]
    edges = [centers[1] - gap * .45, *((left + right) / 2 for left, right in zip(centers[1:], centers[2:])),
             centers[-1] + (centers[-1] - centers[-2]) / 2]
    confirmed = []
    literals = Counter(map(_compact, raw))
    by_text = {}
    for index, tokens in enumerate(drawings):
        literal = _compact(" ".join(t["text"] for t in tokens))
        by_text.setdefault(literal, []).append((index, tokens))
    previous = -1
    for row_index, text in enumerate(raw, 2):
        literal = _compact(text)
        matches = by_text.get(literal, [])
        if len(matches) != 1 or literals[literal] != 1 or len(matches[0][1]) <= len(formats):
            if allow_partial:
                continue
            return None
        position, tokens = matches[0]
        if position <= previous:
            return None
        prefix, fields = tokens[:-len(formats)], tokens[-len(formats):]
        label = " ".join(cell["text"] for cell in prefix)
        values = [_compact(cell["text"]) for cell in fields]
        if (not all(re.fullmatch(form, value) for form, value in zip(formats, values, strict=True))
                or not all(low <= cell["x"] < high for cell, low, high in zip(fields, edges[:-1], edges[1:], strict=True))):
            if allow_partial:
                continue
            return None
        previous = position
        confirmed.append([row_index, label, [value.removesuffix("ms") for value in values]])
    if allow_partial:
        variants = Counter((_compact(label), values[0]) for _, label, values in confirmed)
        return [row for row in confirmed if variants[_compact(row[1]), row[2][0]] == 1]
    return confirmed if len({r[1] for r in confirmed}) == len(confirmed) else None


def _split_device_tables(plain, drawings, rules):
    """Bind the two latency columns to their distinct, physically aligned headers."""
    unit_signature = "".join(_DEVICE_UNITS)
    formats = (r"[1-9]\d{2,3}", _DECIMAL, _DECIMAL, rf"{_DECIMAL}|-", rf"{_DECIMAL}|-", _DECIMAL)
    accepted = []
    for start, line in enumerate(plain):
        if _compact(line) != unit_signature:
            continue
        end = next((i for i in range(start + 1, min(len(plain), start + 85))
                    if _CAPTION.match(plain[i])), None)
        if end is None or "onimagenet-1kclassification" not in _compact(" ".join(plain[end:end + 2])).casefold():
            continue
        for left, right, top in rules:
            # The header and body have the same ruling width. Search for the
            # unit line immediately above the first body rule.
            cropped = [(y, [t for t in tokens if left - 10 <= t["x"] <= right + 10])
                       for y, tokens in drawings if top - 25 <= y <= top + 580]
            positions = {}
            for fields, near, far in ((_DEVICE_UNITS, 0, 8), (_DEVICE_SUBHEADER, 8, 16),
                                       (("Model",), 14, 20), (_DEVICE_HEADER, 17, 25)):
                matches = [_header_coordinates(tokens, fields) for y, tokens in cropped
                           if near < top - y <= far and
                           _compact("".join(t["text"] for t in tokens)) == "".join(fields)]
                if len(matches) == 1 and matches[0] is not None:
                    positions[fields] = matches[0]
            if len(positions) != 4:
                continue
            units = positions[_DEVICE_UNITS]
            if (any(b - a < 16 for a, b in zip(units, units[1:]))
                    or any(abs(a - b) > 8 for a, b in zip(positions[_DEVICE_HEADER], units, strict=True))
                    or any(abs(a - units[index]) > 8
                           for a, index in zip(positions[_DEVICE_SUBHEADER], (0, 3, 4, 5), strict=True))
                    or units[0] - positions[("Model",)][0] < 28):
                continue
            captions = [y for y, tokens in cropped if y > top and
                        _compact("".join(t["text"] for t in tokens)) == _compact(plain[end])]
            if len(captions) != 1:
                continue
            caption_y, = captions
            if not any(5 < y - caption_y < 20 and
                       _compact("".join(t["text"] for t in tokens)) == _compact(plain[end + 1])
                       for y, tokens in cropped):
                continue
            closing_rules = [y for l, r, y in rules if (l, r) == (left, right) and top < y < caption_y]
            if not closing_rules or caption_y - max(closing_rules) > 30:
                continue
            body_end = max(closing_rules)
            physical = [[t for t in tokens if left <= t["x"] <= right]
                        for y, tokens in cropped if top < y < body_end]
            rows = _confirmed_rows(plain[start + 1:end], physical, positions[("Model",)] + units, formats,
                                   allow_partial=True)
            if not rows or len(rows) < 2 or any(float(row[-1][-1]) > 100 for row in rows):
                continue
            accepted.append({"number": _CAPTION.match(plain[end])[1], "caption": " ".join(plain[end:end + 2]),
                             "classificationProjection": True,
                             "classificationDeviceProjection": True,
                             "tableData": {"groups": [["ImageNet-1K", [
                                 "Eval image size", "Params (M)", "FLOPs (G)", "GPU latency (ms)",
                                 "Mobile latency (ms)", "Top-1 (%)"]]], "rows": rows}})
    return accepted


def verified_classification_tables(page, text):
    compact = _compact(text)
    split_device = "".join(_DEVICE_UNITS) in compact and "".join(_DEVICE_HEADER) in compact
    if page.get("/Rotate", 0) % 360 or not (split_device or any(key in compact for key in _LAYOUTS)):
        return []
    plain = [line.strip() for line in text.splitlines() if line.strip()]
    drawings = [(group[0]["y"], _tokens(group)) for group in _line_groups(drawing_runs(page))]
    rules = horizontal_rules(page)
    accepted = _split_device_tables(plain, drawings, rules) if split_device else []
    for start, signature in enumerate(map(_compact, plain)):
        if signature not in _LAYOUTS:
            continue
        fields, labels, formats, required_caption = _LAYOUTS[signature]
        end = next((i for i in range(start + 1, min(len(plain), start + 25)) if _CAPTION.match(plain[i])), None)
        if end is None or end < start + 3:
            continue
        for header_y, tokens in drawings:
            for left, right, rule_y in rules:
                if not 0 < rule_y - header_y < 105:
                    continue
                header = [token for token in tokens if left <= token["x"] <= right]
                if _compact(" ".join(token["text"] for token in header)) != signature:
                    continue
                centers = _header_coordinates(header, fields)
                if centers is None:
                    continue
                caption_rows = [
                    y for y, line in drawings if rule_y < y <= header_y + 180
                    and _compact(" ".join(token["text"] for token in line if left - 7 <= token["x"] <= right + 7))
                    == _compact(plain[end])
                ]
                if len(caption_rows) != 1:
                    continue
                caption_y, = caption_rows
                drawing_caption = [
                    _compact(" ".join(token["text"] for token in line if left - 7 <= token["x"] <= right + 7))
                    for y, line in drawings if caption_y <= y <= caption_y + 72
                ]
                drawing_caption = [line for line in drawing_caption if line]
                caption_lines = []
                for line, drawn in zip(plain[end:end + 6], drawing_caption):
                    if _compact(line) != drawn:
                        break
                    caption_lines.append(line)
                caption = " ".join(caption_lines)
                if not all(term in _compact(caption) for term in required_caption):
                    continue
                raw_rows = [[token for token in line if left <= token["x"] <= right]
                            for y, line in drawings if header_y < y < caption_y]
                rows = _confirmed_rows(plain[start + 1:end], raw_rows, centers, formats)
                if rows:
                    table = {"number": _CAPTION.match(plain[end])[1], "caption": caption,
                             "classificationProjection": True,
                             "tableData": {"groups": [["ImageNet", list(labels)]], "rows": rows}}
                    if table not in accepted:
                        accepted.append(table)
    count = Counter(t["number"] for t in accepted)
    return [table for table in accepted if count[table["number"]] == 1]
