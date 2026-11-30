"""Keep exact local passages for requested comparison context."""
from hashlib import sha256
import re
from unicodedata import normalize

from services.deep_research.quote_context import _sentence_cuts


MARKER = 'comparisonContextPassagesVersion'
LOCATION = 'comparisonContextRole'
METHOD = 'training_and_inference'
RETAINED_INFERENCE = 'retained_inference'
TIMING = 'latency_timing_boundary'
PLATFORM = 'latency_measurement_platform'
BATCH = 'latency_measurement_platform_and_batch'
PREDICTION = 'benchmark_prediction_formulation'
SUBMISSION = 'benchmark_model_aggregation'
_TRAINING = re.compile(r'\b(?:training|gradients?|supervision)\b|训练|梯度', re.I)
_TRAIN_OPERATION = re.compile(r'\bduring training\b|\b(?:generat\w*|suppl\w*)\s+(?:reliable\s+)?gradients?\s+to\b|训练时', re.I)
_INFERENCE = re.compile(r'\b(?:inference|deployment)\b|推理|部署', re.I)
_DIRECT_RETENTION = re.compile(r'\b(?:only\s+(?:uses?|keeps?|retains?)|discard\w*|remov\w*)\b|仅(?:保留|使用)|移除', re.I)
_RETAINED = re.compile(r'\b(?:used for inference|retains?)\b|保留', re.I)
_LATENCY = re.compile(r'\blatenc\w*|延迟|计时', re.I)
_TIMING = re.compile(r'\b(?:timing|boundar\w*|protocol\w*|hardware|post.processing)\b|边界|口径|硬件|计时', re.I)
_IO_EXCLUSION = re.compile(
    r'\bI/O\s*(?:overhead\s+)?(?:is\s+)?(?:omitted|excluded)\b|'
    r'\b(?:omit|exclude)\w*\s+(?:the\s+)?I/O\b', re.I)
_POSTPROCESS = re.compile(r'\bpost.processing\b|\bNMS\b', re.I)
_POSTPROCESS_EXCLUSION = re.compile(
    r'\b(?:post.processing|NMS\)?)\s+(?:time\s+)?(?:is|was)\s+(?:not included|excluded|omitted)\b'
    r'|\b(?:without|exclud\w*)\s+(?:the\s+)?(?:post.processing|NMS)\b', re.I)
_BATCH = re.compile(r'\b(?:inference|test(?:ing)?)\s+batch(?:\s+size)?\s*(?:is|was|of|=)\s*\d+\b', re.I)
_PRECISE_BATCH = re.compile(r'\bbatch(?:\s+size)?\s*=\s*\d+\b', re.I)
_LOCAL_TABLE = re.compile(r'\b(?:this|that|the above|the following) table\b', re.I)
_MEASURED = re.compile(r'\b(?:measur\w*|test\w*|evaluat\w*)\b|测量|测试', re.I)
_DEVICE = re.compile(r'\b(?:GPU|CPU)\b|显卡|处理器', re.I)
_INFERENCE_RUNTIME = re.compile(r'\b(?:TensorRT|ONNX Runtime|FP16|FP32|INT8)\b', re.I)
_LANGUAGE_BENCHMARK = re.compile(r'\b(?:GLUE|QNLI)\b', re.I)
_FORMULATION = re.compile(r'\b(?:prediction|formulation|ranking|classification)\b|预测|分类|排序', re.I)
_AGGREGATION = re.compile(r'\bsingle[-\s]*model\b|\bensembl\w*\b|单模型|集成', re.I)
_REPORTED_FORMULATION = re.compile(r'\b(?:classification (?:loss|layer|approach)|ranking approach)\b', re.I)
_BINARY_FORMULATION = re.compile(r'\bbinary classification task\b', re.I)
_RANKING_FORMULATION = re.compile(r'\bpairwise ranking formulation\b', re.I)
_REPORTED_AGGREGATION = re.compile(
    r'\bsingle[-\s]*model,?\s+single[-\s]*task\b|'
    r'\btest set are ense\s*mbles of single[-\s]*task models\b', re.I)


def enabled(record):
    return type(record.get(MARKER)) is int and record[MARKER] in (1, 2, 3, 4)


def requested_roles(query, *, benchmark_conditions=False, prediction_protocol=False):
    roles = []
    if _TRAINING.search(query) and _INFERENCE.search(query):
        roles.append(METHOD)
    if _LATENCY.search(query) and _TIMING.search(query):
        roles.extend((TIMING, PLATFORM))
        if benchmark_conditions and re.search(r'\bbatch\b|批量|批大小', query, re.I):
            roles.append(BATCH)
    if prediction_protocol and _LANGUAGE_BENCHMARK.search(query):
        if _FORMULATION.search(query):
            roles.append(PREDICTION)
        if _AGGREGATION.search(query):
            roles.append(SUBMISSION)
    return roles


def _prediction_objects(text):
    folded = text.casefold()
    return bool(
        _BINARY_FORMULATION.search(folded) and 'positive examples' in folded and 'negative examples' in folded
        or _RANKING_FORMULATION.search(folded) and 'candidate answers' in folded and 'classified as positive' in folded
    )


def _matches(text, role, *, benchmark_conditions=False, prediction_objects=False):
    text = ' '.join(text.split())
    if role in (PREDICTION, SUBMISSION):
        text = normalize('NFKC', text)
    if role == METHOD:
        return _TRAINING.search(text) and _INFERENCE.search(text) and (
            _DIRECT_RETENTION.search(text) or _RETAINED.search(text))
    if role == RETAINED_INFERENCE:
        return _INFERENCE.search(text) and _DIRECT_RETENTION.search(text)
    if role == PLATFORM:
        return _LATENCY.search(text) and _MEASURED.search(text) and _DEVICE.search(text) and _INFERENCE_RUNTIME.search(text)
    if role == BATCH:
        return (benchmark_conditions and (_BATCH.search(text) or _PRECISE_BATCH.search(text))
                and _matches(text, PLATFORM))
    if role == PREDICTION:
        return _LANGUAGE_BENCHMARK.search(text) and (
            _REPORTED_FORMULATION.search(text) or prediction_objects and _prediction_objects(text))
    if role == SUBMISSION:
        return (_LANGUAGE_BENCHMARK.search(text) or re.search(r'\btest set\b', text, re.I)) and (
            _REPORTED_AGGREGATION.search(text))
    return _LATENCY.search(text) and (
        _IO_EXCLUSION.search(text) and _POSTPROCESS.search(text)
        or benchmark_conditions and _POSTPROCESS_EXCLUSION.search(text) and not _LOCAL_TABLE.search(text))


def _literal_candidate(pages, role, *, benchmark_conditions=False, prediction_objects=False):
    best = None
    minimum = _minimum_span(role, benchmark_conditions)
    for page in pages:
        text = page.get('text', '')
        if not _matches(text, role, benchmark_conditions=benchmark_conditions, prediction_objects=prediction_objects):
            continue
        cuts = sorted({0, *_sentence_cuts(text), len(text)})
        window = 7 if role == PREDICTION else 4
        for right in range(1, len(cuts)):
            for left in range(max(0, right - window), right):
                offset = cuts[left]
                raw = text[offset:cuts[right]]
                quote = raw.strip()
                if not minimum <= len(quote.encode('utf8')) <= 780 or not _matches(
                        quote, role, benchmark_conditions=benchmark_conditions, prediction_objects=prediction_objects):
                    continue
                text_window = ' '.join(quote.split())
                if role == METHOD:
                    priority = (not _TRAIN_OPERATION.search(text_window), not _DIRECT_RETENTION.search(text_window))
                elif role == TIMING:
                    priority = (not re.search(r'\b(?:val|validation)\s*set\b', text_window, re.I),
                                not re.search(r'\baverage\s+latency\b', text_window, re.I))
                elif role == PREDICTION:
                    priority = (not re.search(r'\bQNLI\b', text_window, re.I),
                                bool(re.search(r'\b(?:WNLI|SQuAD)\s*:', text_window, re.I)))
                    if prediction_objects:
                        normalized = normalize('NFKC', text_window)
                        priority = (priority[0], not _prediction_objects(normalized),
                                    not _REPORTED_FORMULATION.search(normalized), priority[1])
                else:
                    priority = ()
                key = priority, len(quote), page['page'], offset
                if best is None or key < best[0]:
                    best = key, quote, offset + len(raw) - len(raw.lstrip())
    return best


def _minimum_span(role, benchmark_conditions):
    if role in (PREDICTION, SUBMISSION):
        return 45
    return 24 if benchmark_conditions and role == TIMING else 80


def reserve(rows, candidates, limit, *, already_read=()):
    """Use existing slots, protecting verified tables and occupied context slots."""
    result = list(rows)
    retained = {row['sourceId'] for row in result}
    for candidate in candidates:
        identity = candidate['sourceId']
        if identity in retained or (identity, candidate.get('contentHash')) in already_read:
            continue
        if len(result) >= limit:
            index = next((i for i in range(len(result) - 1, -1, -1)
                          if not result[i].get('tableData') and not result[i].get('location', {}).get(LOCATION)), None)
            if index is None:
                break
            retained.remove(result.pop(index)['sourceId'])
        result.insert(0, candidate)
        retained.add(identity)
    return result


def include(rows, pages, material, query, limit, *, benchmark_conditions=False, prediction_protocol=False,
            prediction_objects=False):
    candidates = []
    roles = requested_roles(query, benchmark_conditions=benchmark_conditions, prediction_protocol=prediction_protocol)
    matches = [(role, _literal_candidate(pages, role, benchmark_conditions=benchmark_conditions,
                                        prediction_objects=prediction_objects)) for role in roles]
    if any(role == BATCH and match for role, match in matches):
        matches = [(role, match) for role, match in matches if role != PLATFORM]
    for role, match in tuple(matches):
        if role == METHOD and match and not _matches(match[1], RETAINED_INFERENCE):
            same_page = [page for page in pages if page['page'] == match[0][2]]
            matches.append((RETAINED_INFERENCE, _literal_candidate(same_page, RETAINED_INFERENCE)))
    for role, match in matches:
        if not match:
            continue
        (_, _, page, _), quote, offset = match
        owner = material['materialId']
        content_hash = material['contentHash']
        key = f'{owner}:{content_hash}:{page}:{offset}:{role}'
        revision = 3 if role in (PREDICTION, SUBMISSION) else 2 if benchmark_conditions else None
        if role == PREDICTION and prediction_objects:
            revision = 4
        if revision:
            key += f':{len(quote)}:{revision}'
        candidates.append({'sourceId': 'src_' + sha256(key.encode()).hexdigest(),
                           'pdfId': owner, 'text': quote, 'accessLevel': 'fulltext',
                           'versionId': material.get('versionId') or content_hash, 'contentHash': content_hash,
                           'title': material.get('title', owner), 'retrievalMode': 'pdf_comparison_context',
                           'location': {'page': page, 'offset': offset, LOCATION: role,
                                        **({'comparisonContextRevision': revision} if revision else {})}})
    return reserve(rows, candidates, limit)


def owned_literal(source, location, body, materials):
    role = location.get(LOCATION)
    revision = location.get('comparisonContextRevision')
    benchmark_conditions = revision == 2
    known_roles = (METHOD, RETAINED_INFERENCE, TIMING, PLATFORM, BATCH)
    if revision in (3, 4):
        known_roles += (PREDICTION, SUBMISSION)
    minimum = _minimum_span(role, benchmark_conditions)
    if (role not in known_roles or source.get('accessLevel') != 'fulltext'
            or source.get('tableData') or body != source.get('text')
            or not minimum <= len(body.encode('utf8')) <= 780
            or not _matches(body, role, benchmark_conditions=benchmark_conditions, prediction_objects=revision == 4)):
        return False
    return any(source.get('ownerMaterialId') == source.get('workId') == m['materialId']
               and source.get('contentHash') == m['contentHash']
               and source.get('versionId') == (m.get('versionId') or m['contentHash']) for m in materials)
