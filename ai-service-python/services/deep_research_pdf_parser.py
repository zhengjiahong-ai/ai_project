"""Isolated public-PDF parsing worker; parent enforces a process deadline."""
import io
import json
import re
import sys
from collections import OrderedDict
from unicodedata import normalize

PdfReader = None  # Imported inside parse_pdf so startup failures receive a safe category.


def _control_count(text):
    from services.deep_research.text_quality import control_count
    return control_count(text)


FORM_CACHE_ENTRIES = 256
FORM_CACHE_BYTES = 2 * 1024 * 1024
_TEXT_SHOW_OPERATOR = re.compile(rb"""T[Jj]|['"]""")
_SHORT_ARROWS = {b'shortleftarrow': '←', b'shortrightarrow': '→'}
_COLON_PERCENTAGE = re.compile(r'(?<![\d.:])([0-9]{1,3}):([0-9]{1,4})%(?![\d%])')


def _recover_percentage_decimals(text, modern):
    """Copy only a decimal glyph confirmed by the same PDF page and context."""
    def compact(value):
        return ''.join(normalize('NFKC', value).split())

    old_page, modern_page = compact(text), compact(modern)

    def recover(match):
        start, end = match.span()
        before = compact(text[max(0, start - 100):start])[-24:]
        after = compact(text[end:end + 100])[:24]
        if min(len(before), len(after)) < 12:
            return match[0]
        corrected = match[1] + '.' + match[2] + '%'
        original = before + match[0] + after
        confirmed = before + corrected + after
        if old_page.count(original) != 1 or modern_page.count(confirmed) != 1 or original in modern_page:
            return match[0]
        return corrected

    return _COLON_PERCENTAGE.sub(recover, text)


def _font_arrows(font):
    """Read named slots from the PDF's own embedded Type 1 encoding."""
    from core.pdf_type1_encoding import declared_slots

    return {point: _SHORT_ARROWS[name] for point, name in declared_slots(font).items()
            if point < 32 and point not in (9, 10, 13) and name in _SHORT_ARROWS}


def _decode_font_arrows(page):
    original = []
    decoded = []
    fonts = {}

    def visit(text, _cm, _tm, font, _size):
        original.append(text)
        if _control_count(text):
            key = id(font)
            if key not in fonts:
                fonts[key] = (font, _font_arrows(font))
            text = text.translate(fonts[key][1])
        decoded.append(text)

    observed = page.extract_text(visitor_text=visit)
    if observed == ''.join(original):
        return ''.join(decoded)
    return ''


def _image_only_form(xform, data):
    if _TEXT_SHOW_OPERATOR.search(data):
        return False
    try:
        children = xform['/Resources']['/XObject']
        return bool(children) and all(children[name]['/Subtype'] == '/Image' for name in children)
    except (KeyError, TypeError, AttributeError):
        return False


def _extract_page_text(page):
    """Reuse Form text within this page without dropping repeated occurrences.

    A Form with no T-family operator, quote text operator, or Do invocation
    cannot contribute text or invoke a nested Form. A Form with only image
    children and no text-show operator cannot contribute text either. The raw-byte negative
    filter is conservative: markers in comments/strings only cause extra work.
    Text-bearing or nested Forms still use the original extractor. Visitor
    calls bypass both optimizations so their observable callbacks are retained.
    """
    original = page.extract_xform_text
    cache = OrderedDict()
    used_bytes = 0

    def extract(xform, orientations=(0, 90, 270, 360), space_width=200.0,
                visitor_operand_before=None, visitor_operand_after=None, visitor_text=None, **traversal):
        nonlocal used_bytes
        if any(v is not None for v in (visitor_operand_before, visitor_operand_after, visitor_text)):
            return original(xform, orientations, space_width, visitor_operand_before,
                            visitor_operand_after, visitor_text, **traversal)
        key = (id(xform), tuple(orientations), space_width)
        if key in cache:
            cache.move_to_end(key)
            return cache[key][1]
        data = xform.get_data()
        if isinstance(data, bytes) and (not any(mark in data for mark in (b'T', b"'", b'"', b'Do'))
                                        or _image_only_form(xform, data)):
            text = ''
        else:
            # New pypdf counts nested invocations and blocks cyclic references
            # for each call path. Only context-independent leaf text can be cached.
            if traversal and (not isinstance(data, bytes) or b'Do' in data):
                return original(xform, orientations, space_width, **traversal)
            text = original(xform, orientations, space_width, **traversal)
        size = len(text.encode('utf-8'))
        if size <= FORM_CACHE_BYTES:
            while cache and (len(cache) >= FORM_CACHE_ENTRIES or used_bytes + size > FORM_CACHE_BYTES):
                _, old = cache.popitem(last=False)
                used_bytes -= old[2]
            # Retain the object too, preventing Python id reuse within this page.
            cache[key] = (xform, text, size)
            used_bytes += size
        return text

    page.extract_xform_text = extract
    try:
        return page.extract_text() or ''
    finally:
        page.extract_xform_text = original
        cache.clear()


def parse_pdf(body: bytes, max_pages: int, *, include_tables=False, include_named_tables=False,
              include_declared_arrows=False, include_threshold_tables=False,
              include_preceding_table_captions=False, include_efficiency_tables=False,
              include_detection_tables=False, include_triplet_tables=False,
              include_comparison_protocol_columns=False, include_plain_triplet_tables=False,
              include_sectioned_efficiency_tables=False, include_classification_tables=False,
              include_cifar_error_tables=False, include_glue_tables=False,
              include_imagenet_accuracy_tables=False, recover_percentage_decimals=False,
              include_imagenet_validation_tables=False) -> list[dict]:
    reader_type = PdfReader
    if reader_type is None:
        from PyPDF2 import PdfReader as reader_type
    reader = reader_type(io.BytesIO(body))
    if reader.is_encrypted or len(reader.pages) > max_pages:
        raise ValueError("Unsupported PDF")
    modern = None
    pages = []
    for index, page in enumerate(reader.pages):
        text = _extract_page_text(page)[:30000]
        controls = _control_count(text)
        row = {"page": index + 1, "text": text}
        percentage_probe = recover_percentage_decimals and _COLON_PERCENTAGE.search(text)
        if controls or percentage_probe:
            # Retry decoding the SAME bytes, not acquisition or generation.
            # The parent process deadline and original limits still apply.
            import pypdf
            if modern is None:
                modern = pypdf.PdfReader(io.BytesIO(body))
                if modern.is_encrypted or len(modern.pages) != len(reader.pages):
                    raise ValueError("Inconsistent PDF page identity")
            candidate = (modern.pages[index].extract_text() or "")[:30000]
            recovered_arrows = False
            if controls and include_declared_arrows and _control_count(candidate):
                decoded = _decode_font_arrows(modern.pages[index])[:30000]
                if decoded.strip() and not _control_count(decoded):
                    candidate, recovered_arrows = decoded, True
            if controls and candidate.strip() and not _control_count(candidate):
                row.update(text=candidate, extraction={"engine": "pypdf", "version": pypdf.__version__,
                    "reason": "unreadable_glyphs", "originalControlCount": controls})
                if recovered_arrows:
                    row['extraction']['encodingRecovery'] = 'embedded_type1_named_arrows'
            elif controls:
                # Keep the exact original page, including an unreadable figure.
                # New-run evidence admission rejects affected source windows;
                # readable pages/windows remain available, never invented glyphs.
                row['extraction']={"engine":"PyPDF2","fallbackEngine":"pypdf",
                    "fallbackVersion":pypdf.__version__,"status":"unreadable_glyphs",
                    "originalControlCount":controls}
            elif candidate.strip() and not _control_count(candidate):
                corrected = _recover_percentage_decimals(text, candidate)
                if corrected != text:
                    row.update(text=corrected, extraction={"engine": "PyPDF2", "fallbackEngine": "pypdf",
                               "fallbackVersion":pypdf.__version__, "reason": "verified_percentage_decimal"})
        if include_tables or include_named_tables:
            from core.pdf_repeated_metric_tables import verified_metric_tables
            from core.pdf_benchmark_columns import verified_percentage_tables, verified_ruled_two_tier_tables
            try:
                tables = (verified_metric_tables(page, text, include_preceding_captions=include_preceding_table_captions,
                                                 include_efficiency=include_efficiency_tables)
                          if include_tables else [])
                if include_named_tables:
                    recognized = {table['number'] for table in tables}
                    tables.extend(table for table in verified_percentage_tables(page, text)
                                  if table['number'] not in recognized)
                    recognized = {table['number'] for table in tables}
                    tables.extend(table for table in verified_ruled_two_tier_tables(page, row['text'])
                                  if table['number'] not in recognized)
            except (KeyError, ValueError, TypeError, ImportError, AttributeError, UnboundLocalError):
                tables = []  # Optional geometry cannot make readable PDF prose unavailable.
            if tables:
                row['verifiedTables'] = tables
        if include_detection_tables:
            from core.pdf_detection_tables import verified_detection_tables

            try:
                detection_tables = verified_detection_tables(page, row['text'],
                    **({'comparison_columns': include_comparison_protocol_columns} if include_comparison_protocol_columns else {}))
            except (KeyError, ValueError, TypeError, ImportError, AttributeError, UnboundLocalError):
                detection_tables = []
            if detection_tables:
                tables = row.setdefault('verifiedTables', [])
                recognized = {table['number'] for table in tables}
                tables.extend(table for table in detection_tables if table['number'] not in recognized)
        if include_cifar_error_tables:
            from core.pdf_cifar_error_tables import verified_cifar_error_tables

            try:
                cifar_tables = verified_cifar_error_tables(page, row['text'])
            except (AttributeError, TypeError, ValueError, ArithmeticError):
                cifar_tables = []
            if cifar_tables:
                tables = row.setdefault('verifiedTables', [])
                recognized = {table['number'] for table in tables}
                tables.extend(table for table in cifar_tables if table['number'] not in recognized)
        if include_glue_tables:
            from core.pdf_glue_tables import verified_glue_tables

            try:
                glue_tables = verified_glue_tables(page, row['text'])
            except (AttributeError, TypeError, ValueError, ArithmeticError):
                glue_tables = []
            if glue_tables:
                tables = row.setdefault('verifiedTables', [])
                recognized = {table['number'] for table in tables}
                tables.extend(table for table in glue_tables if table['number'] not in recognized)
        if include_classification_tables:
            from core.pdf_classification_tables import verified_classification_tables

            try:
                classification_tables = verified_classification_tables(page, row['text'])
            except (KeyError, ValueError, TypeError, ImportError, AttributeError, UnboundLocalError):
                classification_tables = []
            if classification_tables:
                tables = row.setdefault('verifiedTables', [])
                recognized = {table['number'] for table in tables}
                tables.extend(table for table in classification_tables if table['number'] not in recognized)
        if include_threshold_tables:
            from core.pdf_threshold_tables import verified_threshold_tables

            try:
                threshold_tables = verified_threshold_tables(page, row['text'])
            except (KeyError, ValueError, TypeError, ImportError, AttributeError, UnboundLocalError):
                threshold_tables = []
            if threshold_tables:
                tables = row.setdefault('verifiedTables', [])
                recognized = {table['number'] for table in tables}
                tables.extend(table for table in threshold_tables if table['number'] not in recognized)
        if include_triplet_tables:
            from core.pdf_triplet_benchmarks import verified_triplet_tables

            try:
                triplet_tables = verified_triplet_tables(page, row['text'])
            except (KeyError, ValueError, TypeError, ImportError, AttributeError, UnboundLocalError):
                triplet_tables = []
            if triplet_tables:
                tables = row.setdefault('verifiedTables', [])
                recognized = {table['number'] for table in tables}
                tables.extend(table for table in triplet_tables if table['number'] not in recognized)
        needs_triplets = include_plain_triplet_tables and all(
            metric in row['text'] for metric in ('PSNR', 'SSIM', 'LPIPS'))
        needs_sections = include_sectioned_efficiency_tables and all(
            metric in row['text'] for metric in ('PSNR', 'SSIM', 'Train Time', '# Params'))
        needs_imagenet_accuracy = include_imagenet_accuracy_tables and 'top-1' in row['text'] and 'ImageNet' in row['text']
        needs_imagenet_validation = include_imagenet_validation_tables and 'top-1' in row['text'].casefold()
        if needs_triplets or needs_sections or needs_imagenet_accuracy or needs_imagenet_validation:

            try:
                if modern is None:
                    import pypdf

                    candidate_reader = pypdf.PdfReader(io.BytesIO(body))
                    if candidate_reader.is_encrypted or len(candidate_reader.pages) != len(reader.pages):
                        raise ValueError("Inconsistent PDF page identity")
                    modern = candidate_reader
                geometry_page = modern.pages[index]
                recovered = []
                if needs_triplets:
                    from core.pdf_triplet_benchmarks import verified_plain_triplet_tables

                    recovered.extend(verified_plain_triplet_tables(geometry_page, row['text']))
                if needs_sections:
                    from core.pdf_sectioned_efficiency_tables import verified_sectioned_efficiency_tables

                    recovered.extend(verified_sectioned_efficiency_tables(geometry_page, row['text']))
                if needs_imagenet_accuracy:
                    from core.pdf_imagenet_accuracy_tables import verified_imagenet_accuracy_tables

                    recovered.extend(verified_imagenet_accuracy_tables(geometry_page, row['text']))
                if needs_imagenet_validation:
                    from core.pdf_imagenet_validation_tables import verified_imagenet_validation_tables

                    recovered.extend(verified_imagenet_validation_tables(geometry_page, row['text']))
            except (KeyError, ValueError, TypeError, ImportError, AttributeError, UnboundLocalError):
                recovered = []
            if recovered:
                tables = row.setdefault('verifiedTables', [])
                recognized = {table['number'] for table in tables}
                for table in recovered:
                    if table['number'] not in recognized:
                        tables.append(table)
                        recognized.add(table['number'])
        pages.append(row)
    return pages


def main():
    try:
        max_pages, max_bytes = int(sys.argv[1]), int(sys.argv[2])
        if not 1 <= max_pages <= 100 or not 1 <= max_bytes <= 64 * 1024 * 1024:
            return 2
        body = sys.stdin.buffer.read(max_bytes + 1)
        if len(body) > max_bytes:
            return 2
        flags = sys.argv[3:]
        result = parse_pdf(body, max_pages, include_tables='--verified-tables' in flags,
                           include_named_tables='--verified-percentage-tables' in flags,
                           include_declared_arrows='--declared-font-arrows' in flags,
                           include_threshold_tables='--verified-threshold-tables' in flags,
                           include_preceding_table_captions='--verified-preceding-table-captions' in flags,
                           include_efficiency_tables='--verified-efficiency-tables' in flags,
                           include_detection_tables='--verified-detection-tables' in flags,
                           include_comparison_protocol_columns=(2 if '--verified-comparison-protocol-columns-v2' in flags
                                                                else '--verified-comparison-protocol-columns' in flags),
                           include_triplet_tables='--verified-triplet-tables' in flags,
                           include_plain_triplet_tables='--verified-plain-triplet-tables' in flags,
                           include_sectioned_efficiency_tables='--verified-sectioned-efficiency-tables' in flags,
                           include_imagenet_accuracy_tables='--verified-imagenet-accuracy-tables' in flags,
                           recover_percentage_decimals='--verified-percentage-decimals' in flags,
                           include_classification_tables='--verified-classification-tables' in flags,
                           include_cifar_error_tables='--verified-cifar-error-tables' in flags,
                           include_glue_tables='--verified-glue-tables' in flags,
                           include_imagenet_validation_tables='--verified-imagenet-validation-tables' in flags)
        sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode('utf-8'))
        return 0
    except Exception as error:
        # Never forward document data or parser diagnostics into the UI/logs.
        from services.deep_research.pdf_worker_errors import encode_failure
        sys.stderr.write(encode_failure(error))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
