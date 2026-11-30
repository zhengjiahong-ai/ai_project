"""Source-locating section references are not requested numeric answer objects."""
import re

from services.deep_research.publication_identity import owned_evidence_publication

_SECTION_NUMBER = r'[0-9]+(?:\.[0-9]+){0,3}'
_CITED_SECTION = re.compile(r'(?:§\s*|\bsection\s+)(' + _SECTION_NUMBER + r')(?![\d]|\.\d)', re.I)
_SECTION_HEADING = re.compile(r'^\s*(' + _SECTION_NUMBER + r')(?=\s+\S)')
_CITED_PAGE = re.compile(r'第\s*([1-9][0-9]*)\s*页|\b(?:page|p\.)\s*([1-9][0-9]*)(?![\d]|[.,]\d)', re.I)
_PAGE_NUMBER = r'([1-9][0-9]*)'
_PAGE_RANGE = _PAGE_NUMBER + r'[ \t]*[-–—−][ \t]*' + _PAGE_NUMBER
_CITED_PAGE_RANGE = re.compile(
    r'第[ \t]*' + _PAGE_RANGE + r'[ \t]*页|'
    r'\b(?:pages?|pp?\.)[ \t]*' + _PAGE_RANGE + r'(?![\d]|[.,]\d)', re.I)
_CITED_PAGE_LIST = re.compile(r'第[ \t]*[1-9][0-9]*(?:[ \t]*[、，,][ \t]*[1-9][0-9]*)+[ \t]*页')
_PAGE_LOCATORS = '|'.join(pattern.pattern for pattern in (_CITED_PAGE_RANGE, _CITED_PAGE_LIST, _CITED_PAGE))
_PINNED_ARXIV = re.compile(r'arxiv:[0-9]{4}\.[0-9]{4,5}v[1-9][0-9]*', re.I)
_REVISION_LOCATOR = re.compile(
    r'(?<![A-Za-z0-9_.-])(v[1-9][0-9]*)[ \t]*[,，、:：]?[ \t]*'
    r'(?=' + _PAGE_LOCATORS + r'|(?:pages?|pp?\.)[ \t]*[1-9]|§|section[ \t]+[1-9])', re.I)
_QUALIFIED_PAGE = re.compile(
    r'(?<![A-Za-z0-9_.-])(?P<version>' + _PINNED_ARXIV.pattern + r'|v[1-9][0-9]*)'
    r'[ \t]*[,，、:：]?[ \t]*'
    r'(?P<table>(?:表|Table[ \t]+)[ \t]*[1-9][0-9]*[a-z]?[ \t]*(?:及|和|and\b|[,，、:：])[ \t]*)?'
    r'(?P<page>' + _PAGE_LOCATORS + ')', re.I)


def _page_range(match):
    return tuple(value for value in match.groups() if value is not None)


def _explicit_pages(text):
    listed = {page for match in _CITED_PAGE_LIST.finditer(text) for page in re.findall(r'[0-9]+', match[0])}
    return listed | {match[1] or match[2] for match in _CITED_PAGE.finditer(text)}


def confirms_pinned_pages(text, version, cited_pages):
    """Require a visible pinned edition and only pages verified for that claim."""
    if not isinstance(text, str) or not cited_pages:
        return False
    versions = re.findall(r'(?<![A-Za-z0-9_.-])arxiv:[0-9]{4}\.[0-9]{4,5}v[1-9][0-9]*(?![A-Za-z0-9_.-])', text, re.I)
    if {identity.casefold() for identity in versions} != {version}:
        return False
    return _pages_supported(text, cited_pages)


def _pages_supported(text, cited_pages):
    pages = {str(page): page for page in cited_pages if type(page) is int and page > 0}
    ranges = [_page_range(match) for match in _CITED_PAGE_RANGE.finditer(text)]
    single_pages = _explicit_pages(_CITED_PAGE_RANGE.sub(' ', text))
    if not (ranges or single_pages) or any(page not in pages for page in single_pages):
        return False
    for first, last in ranges:
        if first not in pages or last not in pages:
            return False
        start, end = pages[first], pages[last]
        if start >= end or sum(start <= page <= end for page in pages.values()) != end - start + 1:
            return False
    return True


def _split_revision_pages(text, support, publications):
    works = {publication['workId'] for publication in publications}
    versions = {}
    for item, publication in zip(support, publications, strict=True):
        key = (publication['displayId'], publication['contentHash'])
        exact = versions.setdefault(key, set())
        location = item.get('location') or {}
        page = location.get('page')
        if location.get('pageResolution') == 'exact' and type(page) is int and page > 0:
            exact.add(page)
    unsupported = []

    def check(match):
        version = match['version'].casefold()
        matches = [pages for (identity, _), pages in versions.items()
                   if version == identity or (len(works) == 1 and version == 'v' + identity.rsplit('v', 1)[1])]
        if len(matches) != 1 or not _pages_supported(match['page'], matches[0]):
            unsupported.append(match[0].strip())
        return ' ' + (match['table'] or '')

    text = _QUALIFIED_PAGE.sub(check, text)
    unsupported.extend(match[0].strip() for match in _CITED_PAGE_RANGE.finditer(text))
    unsupported.extend(match[0].strip() for match in _CITED_PAGE_LIST.finditer(text))
    without_ranges_and_lists = _CITED_PAGE_LIST.sub(' ', _CITED_PAGE_RANGE.sub(' ', text))
    unsupported.extend(match[0].strip() for match in _CITED_PAGE.finditer(without_ranges_and_lists))
    return text, unsupported


def split_cited_locators(text, support, *, qualified_revisions=False):
    """Validate explicit locators against the claim's cited revision and locations."""
    if not support or any(item.get('accessLevel') != 'fulltext' for item in support):
        return text, []
    locations = [item.get('location') or {} for item in support]
    publications = [owned_evidence_publication(item) for item in support]
    short_revision = None
    if all(publications):
        # Verified passages may have different chunk hashes but share a PDF.
        owners = {(p['displayId'], p['contentHash']) for p in publications}
        if len(owners) != 1:
            return _split_revision_pages(text, support, publications) if qualified_revisions else (text, [])
        locations = [location for location in locations if location.get('pageResolution') == 'exact']
        if not locations:
            return text, []
        short_revision = publications[0]['revision']
    else:
        identities = {(item.get('sourceVersionId'), item.get('contentHash')) for item in support}
        if len(identities) != 1:
            return text, []
        revision, digest = next(iter(identities))
        if not digest or not _PINNED_ARXIV.fullmatch(revision or ''):
            return text, []
    pages = {str(location['page']) for location in locations
             if type(location.get('page')) is int and location['page'] > 0}
    sections = {match[1] for location in locations
                for heading in (location.get('section') or '').split(' / ')
                if (match := _SECTION_HEADING.match(heading))}
    unsupported = []

    def remove_locator(match, known):
        value = next(value for value in match.groups() if value is not None)
        if value.casefold() not in known:
            unsupported.append(match[0].strip())
        return ' '

    def remove_page_range(match):
        first, last = _page_range(match)
        if first not in pages or last not in pages:
            unsupported.append(match[0].strip())
            return ' '
        start, end = int(first), int(last)
        # A citation to each endpoint alone does not establish the intervening pages.
        if start >= end or sum(start <= int(page) <= end for page in pages) != end - start + 1:
            unsupported.append(match[0].strip())
        return ' '

    def remove_page_list(match):
        if not set(re.findall(r'[0-9]+', match[0])) <= pages:
            unsupported.append(match[0].strip())
        return ' '

    if short_revision:
        text = _REVISION_LOCATOR.sub(lambda match: remove_locator(match, {short_revision}), text)
    text = _CITED_SECTION.sub(lambda match: remove_locator(match, sections), text)
    text = _CITED_PAGE_RANGE.sub(remove_page_range, text)
    text = _CITED_PAGE_LIST.sub(remove_page_list, text)
    text = _CITED_PAGE.sub(lambda match: remove_locator(match, pages), text)
    return text, unsupported


def without_section_locators(text):
    # A direct request for the section identity keeps the existing exact check.
    if re.search(r'章节号|章号|节号|第几[章节]|编号|\b(?:section|chapter)\s+(?:number|identifier)|\bwhich\s+(?:section|chapter)\b',text,re.I):
        return text
    number=r'\d+(?:\.\d+){0,3}'
    text=re.sub(r'第\s*'+number+r'\s*[节章](?=中|里|内|的|所)', '',text)
    text=re.sub(r'\b(?:in|within|from|under)\s+(?:section|chapter)\s+'+number+r'(?![\d.])\b','',text,flags=re.I)
    return re.sub(r'\b(?:section|chapter)\s+'+number+r"(?![\d.])(?:'s|’s)\s*",'',text,flags=re.I)


_TABLE_IDENTITY_REQUEST = re.compile(
    r'表(?:格)?(?:的)?(?:编号|序号|号)|第几(?:张|个)?表|哪(?:一?[张个])?表|'
    r'\btable\s+(?:number|identifier|id)\b|\bwhich\s+table\b', re.I)
_TABLE_LOCATIVE = re.compile(
    r'表[ \t]*[1-9][0-9]*(?=[ \t]*(?:中|内|里|的|所))|'
    r'\b(?:in|within|from|under|according to)\s+table\s+[1-9][0-9]*(?![\w]|\.\d)|'
    r"\btable\s+[1-9][0-9]*(?:'s|’s)\s*", re.I)


def without_table_locators(text):
    """Remove a table selector from numeric answer-object checks."""
    return text if _TABLE_IDENTITY_REQUEST.search(text) else _TABLE_LOCATIVE.sub(' ', text)


def changes_pinned_locators(original, edited, evidence, *, qualified_revisions=False):
    """Keep known source coordinates through a prose-only edit."""
    support = [row for row in evidence if row.get('evidenceId') in original.get('evidenceRefs', ())]
    text = original['text']
    stripped, unknown = split_cited_locators(text, support, qualified_revisions=qualified_revisions)
    if unknown or text == stripped:
        return False

    def coordinates(value):
        return ({match.group().lower() for match in _PINNED_ARXIV.finditer(value)},
                {match[1].lower() for match in _REVISION_LOCATOR.finditer(value)},
                {match[1] for match in _CITED_SECTION.finditer(value)},
                _explicit_pages(_CITED_PAGE_RANGE.sub(' ', value)),
                {_page_range(match) for match in _CITED_PAGE_RANGE.finditer(value)})

    if qualified_revisions:
        def version_pages(value):
            return {(match['version'].casefold(), tuple(re.findall(r'[0-9]+', match['page'])))
                    for match in _QUALIFIED_PAGE.finditer(value)}

        if version_pages(text) != version_pages(edited['text']):
            return True
    return coordinates(text) != coordinates(edited['text'])
