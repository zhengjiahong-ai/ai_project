"""Bind new local prose evidence to the physical pages of its frozen PDF."""
import subprocess
import requests
from contextlib import contextmanager
from time import monotonic
from services.deep_research.contracts import DeepResearchError
from services.deep_research.verification import make_evidence


def located_evidence_factory(repo, run_id, local, *, cache_failed_batches=False):
    if type(cache_failed_batches) is not bool:raise ValueError('Invalid page failure reuse policy')
    # LocalTaskRetriever owns the per-run PDF cache. Nothing is written back to
    # historical sources/reports, and evidence identity includes the new location.
    batch_pages = None
    batch_diagnostics = None
    last_diagnostics = None
    failed_pages = set()

    @contextmanager
    def physical_page_batch():
        """Only for a local extraction bracketed by live scope validation."""
        nonlocal batch_pages, batch_diagnostics, last_diagnostics
        if batch_pages is not None:
            raise DeepResearchError('invalid_page_batch', '不能嵌套正文页码回查批次。')
        batch_pages = {}
        failed_pages.clear()
        from services.deep_research.page_diagnostics import PageDiagnostics
        batch_diagnostics = PageDiagnostics()
        try:
            yield
        finally:
            # A later read or provider send cannot inherit this permission window.
            batch_pages = None
            failed_pages.clear()
            last_diagnostics = batch_diagnostics.snapshot()
            batch_diagnostics = None

    def create(source, quote, original, *, location, obligation_ids, conditions=None):
        from services.deep_research.quote_pages import resolve_quote_location
        audit=batch_diagnostics if batch_pages is not None else None
        started=monotonic()
        record = repo.require_run(run_id)
        if audit:
            audit.value['quotes']+=1
            audit.value['repositorySeconds']+=monotonic()-started
        material = next((m for m in record.get('materials', [])
                         if m.get('materialId') == source.get('workId')), None)
        if material and source.get('accessLevel') == 'fulltext':
            # A parser-serialized table cannot be matched against prose.
            from services.deep_research.table_evidence import visible_table_packet
            verified_pdf_tables = (record.get('comparisonPdfTableFallbackVersion') in (2, 3, 4, 5, 6)
                                   or record.get('namedTablePdfFallbackVersion') in (1, 2, 3, 4))
            indexed_table_pages = record.get('namedTableIndexedPageVersion') == 1
            table_row = False
            for item in record.get('state', {}).get('sources', []):
                if (item.get('workId') != source.get('workId') or
                        item.get('contentHash') != source.get('contentHash') or
                        item.get('versionId') != source.get('versionId')):
                    continue
                packet = visible_table_packet(item.get('tableData'), original)
                if packet:
                    verified_lines = {f'Table row {n}: ' + ' | '.join([method, *values])
                                      for n, method, values in packet['rows']}
                    if indexed_table_pages:
                        indexed_page = _indexed_table_quote_page(item, material, quote, original,
                                                                location, verified_lines)
                        if indexed_page is not None:
                            location = {**location, 'page': indexed_page, 'pageIndex': indexed_page - 1,
                                        'pageResolution': 'exact'}
                            table_row = True
                            break
                    table_row = quote in verified_lines and not indexed_table_pages
                    if not table_row and verified_pdf_tables:
                        table_row = _verified_pdf_table_passage(item, material, quote, original, location)
                if table_row:
                    break
            if not table_row:
                key = (material['materialId'], material.get('contentHash'))
                try:
                    if batch_pages is not None and key in batch_pages:
                        pages = batch_pages[key]
                        if audit:audit.value['cacheHits']+=1
                        if audit and key in failed_pages:audit.value['failedCacheHits']+=1
                    else:
                        started=monotonic()
                        if audit:audit.value['loads']+=1
                        try:
                            _, pages = local.load_pages(source['workId'])
                        finally:
                            if audit:audit.value['loadSeconds']+=monotonic()-started
                        if batch_pages is not None and pages:
                            batch_pages[key] = pages
                except DeepResearchError as exc:
                    if audit:audit.failure(exc)
                    if exc.code in {'scope_revoked', 'source_changed', 'source_missing'}:
                        raise
                    # A transient file/parse failure must never endorse the old
                    # section page. Evidence text is still checked independently.
                    pages = []
                    if cache_failed_batches and batch_pages is not None and exc.code=='source_parse_failed':
                        batch_pages[key]=[]
                        failed_pages.add(key)
                except (requests.RequestException, subprocess.TimeoutExpired) as exc:
                    if audit:audit.failure(exc)
                    pages = []
                started=monotonic()
                location = resolve_quote_location(quote, pages, location,
                    typography=record.get('physicalPageDiagnosticsContractVersion') == 2)
                if audit:audit.value['resolveSeconds']+=monotonic()-started
        if audit:audit.resolution(location)
        return make_evidence(source, quote, original, location=location,
                             obligation_ids=obligation_ids, conditions=conditions)
    create.physical_page_batch = physical_page_batch
    def diagnostics():
        from copy import deepcopy
        return batch_diagnostics.snapshot() if batch_diagnostics else deepcopy(last_diagnostics)
    create.physical_page_diagnostics = diagnostics
    return create


def _verified_pdf_table_passage(item, material, quote, original, location):
    from hashlib import sha256
    import re
    from services.deep_research.table_evidence import visible_table_packet

    anchor = item.get('location') or {}
    page = anchor.get('page')
    table_id = anchor.get('table')
    table = re.fullmatch(r'pdf-page-([1-9]\d*)-table-([1-9]\d*)', table_id) if isinstance(table_id, str) else None
    if (type(page) is not int or not table or table[1] != str(page)
            or anchor.get('pageResolution') != 'exact' or anchor.get('pageIndex') != page - 1
            or anchor.get('tableColumnMappingUnverified') is not False
            or anchor.get('section') != f'Table {table[2]}'
            or any(location.get(k) != v for k, v in anchor.items())
            or not material.get('contentHash') or item.get('contentHash') != material['contentHash']
            or item.get('text') != original or quote not in original):
        return False
    identity = f"{material['materialId']}:{material['contentHash']}:{anchor}"
    return (item.get('sourceId') == 'src_' + sha256(identity.encode()).hexdigest()
            and visible_table_packet(item.get('tableData'), quote) is not None)


def _indexed_table_quote_page(item, material, quote, original, location, verified_lines):
    """Use parser-established page anchors for exact rows in the owned PDF index."""
    from hashlib import sha256
    import re
    from services.deep_research.publication_identity import validated

    anchor = item.get('location') or {}
    owner, digest = material['materialId'], material.get('contentHash')
    page, chunk = anchor.get('page'), anchor.get('chunk')
    source_id = item.get('sourceId')
    if (not digest or owner != digest + '.pdf' or type(page) is not int or page < 1
            or type(chunk) is not int or chunk < 0
            or not isinstance(anchor.get('table'), str)
            or item.get('ownerMaterialId') != owner or item.get('versionId') != digest
            or not validated(item.get('publicationIdentity'), digest)
            or item.get('text') != original or item.get('contentHash') != sha256(original.encode()).hexdigest()
            or not isinstance(source_id, str)
            or not re.fullmatch(re.escape(owner) + rf'-v[0-9a-f]{{16}}-chunk-{chunk}', source_id)):
        return None
    table = re.fullmatch(rf'pdf-page-{page}-table-([1-9]\d*)', anchor['table'])
    if (not table or anchor.get('section') != f'Table {table[1]}'
            or any(location.get(key) != anchor[key] for key in ('page', 'chunk', 'table', 'section'))
            or location.get('pageIndex', page - 1) != page - 1):
        return None
    lines = quote.splitlines()
    if not lines or quote not in original:
        return None
    caption = re.compile(rf'^Table caption:\s*Table\s*{table[1]}\s*[:.]', re.I)
    original_lines = set(original.splitlines())
    if not all(line in verified_lines or line in original_lines and caption.match(line) for line in lines):
        return None
    return page
