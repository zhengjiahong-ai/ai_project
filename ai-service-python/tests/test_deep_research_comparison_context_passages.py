from services.deep_research import comparison_context_passages as evidence


MATERIAL = {'materialId': 'paper', 'contentHash': 'hash', 'versionId': 'edition'}
METHOD = ('The auxiliary branch generates reliable gradients to guide the main branch. '
          'The main branch is used for inference.')
INFERENCE = ('During inference, the detector only uses the main branch and discards '
             'the auxiliary branch without running its prediction head.')
TIMING = ('We measure latency on the COCO validation set. The exported plugin runs '
          'for post-processing and the I/Ooverhead is omitted. We report average latency.')
PLATFORM = ('The authors report that latency for all models was measured using '
            'an NVIDIA T4 GPU with TensorRT FP16 under the same evaluation setup.')


def test_short_exact_passages_preserve_training_inference_and_timing_separately():
    pages = [{'page': 4, 'text': METHOD + ' ' + INFERENCE},
             {'page': 12, 'text': TIMING}]
    table = {'sourceId': 'table', 'tableData': {'rows': []}}
    filler = {'sourceId': 'unrelated'}
    result = evidence.include([table, filler], pages, MATERIAL,
                              'training inference latency timing boundary', 3)
    assert len(result) == 3 and table in result and filler not in result
    passages = {row['location'][evidence.LOCATION]: row for row in result if row is not table}
    assert set(passages) == {evidence.METHOD, evidence.TIMING}
    assert 'generates reliable gradients' in passages[evidence.METHOD]['text']
    assert 'only uses the main branch' in passages[evidence.METHOD]['text']
    assert 'I/Ooverhead is omitted' in passages[evidence.TIMING]['text']
    for row in passages.values():
        loc = row['location']
        page = next(value for value in pages if value['page'] == loc['page'])
        assert page['text'].startswith(row['text'], loc['offset'])
        source = {**row, 'workId': 'paper', 'ownerMaterialId': 'paper'}
        assert evidence.owned_literal(source, loc, row['text'], [MATERIAL])
        assert not evidence.owned_literal({**source, 'versionId': 'other'}, loc, row['text'], [MATERIAL])
        assert not evidence.owned_literal(source, loc, row['text'][1:], [MATERIAL])


def test_inference_is_reserved_as_a_second_literal_passage_on_the_same_page():
    padding = 'The table reports author results. ' * 28
    pages = [{'page': 4, 'text': METHOD + ' ' + padding + INFERENCE},
             {'page': 9, 'text': 'Unrelated document section. ' + TIMING}]
    result = evidence.include([], pages, MATERIAL, 'training and inference design', 3)
    assert {(r['location'][evidence.LOCATION], r['location']['page']) for r in result} == {
        (evidence.METHOD, 4), (evidence.RETAINED_INFERENCE, 4),
    }
    assert evidence.include([], pages, MATERIAL, 'accuracy results', 3) == []
    assert evidence.include([], [{'page': 4, 'text': TIMING.replace('omitted', 'included')}],
                            MATERIAL, 'latency timing boundary', 3) == []


def test_platform_and_timing_context_remain_separate_citations():
    pages = [{'page': 6, 'text': PLATFORM}, {'page': 15, 'text': TIMING}]
    result = evidence.include([], pages, MATERIAL, 'latency hardware and timing boundaries', 2)
    assert {r['location'][evidence.LOCATION]: r['location']['page'] for r in result} == {
        evidence.PLATFORM: 6, evidence.TIMING: 15,
    }
    assert evidence.include([], [{'page': 6, 'text': PLATFORM.replace('latency', 'memory')}],
                            MATERIAL, 'latency hardware and timing boundaries', 2) == []


def test_benchmark_context_keeps_nms_and_batch_with_their_reported_scope():
    platform = PLATFORM + ' The inference batch size is 1.'
    exclusion = 'Non-Maximum Suppression (NMS) is not included in the latency calculation.'
    other_table = 'The latency and FPS in this table are measured without post-processing.'
    pages = [{'page': 1, 'text': other_table}, {'page': 6, 'text': platform + '\n' + exclusion}]
    query = 'latency hardware batch and NMS timing boundary'
    passages = evidence.include([], pages, MATERIAL, query, 3, benchmark_conditions=True)
    assert {row['location'][evidence.LOCATION]: row['text'] for row in passages} == {
        evidence.BATCH: platform, evidence.TIMING: exclusion,
    }
    for row in passages:
        assert evidence.owned_literal({**row, 'workId': 'paper', 'ownerMaterialId': 'paper'},
                                      row['location'], row['text'], [MATERIAL])
    unrelated = [{'page': 1, 'text': other_table}, {'page': 2, 'text': 'The inference batch size is 8.'},
                 {'page': 3, 'text': PLATFORM}]
    assert [row['location'][evidence.LOCATION] for row in evidence.include(
        [], unrelated, MATERIAL, query, 3, benchmark_conditions=True)] == [evidence.PLATFORM]
    assert [row['location'][evidence.LOCATION] for row in evidence.include(
        [], pages, MATERIAL, query, 3)] == [evidence.PLATFORM]


def test_language_benchmark_context_keeps_formulation_and_submission_from_owned_pdf():
    ranking = ('For QNLI we adopt a pairwise ranking approach for the test submission. '
               'RoBERTa results on the test set are ense mbles of single-task models.')
    pages = [{'page': 8, 'text': ranking}]
    question = '对照 QNLI 预测形式及单模型或集成'
    assert not evidence.include([], pages, MATERIAL, question, 3)
    table = {'sourceId': 'table', 'tableData': {'rows': []}}
    found = evidence.include([table], pages, MATERIAL, question, 3, prediction_protocol=True)
    assert table in found
    assert {row['location'][evidence.LOCATION] for row in found if row is not table} == {
        evidence.PREDICTION, evidence.SUBMISSION,
    }
    for row in found:
        if row is table:
            continue
        source = {**row, 'workId': 'paper', 'ownerMaterialId': 'paper'}
        assert ranking.startswith(row['text'], row['location']['offset'])
        assert evidence.owned_literal(source, row['location'], row['text'], [MATERIAL])
        assert not evidence.owned_literal(source, {**row['location'], 'comparisonContextRevision': 2},
                                          row['text'], [MATERIAL])
    assert not evidence.include([], pages, MATERIAL, 'QNLI 测试准确率', 3, prediction_protocol=True)
    classifier = 'For GLUE, the classiﬁcation layer reads the representation of the first token.'
    row, = evidence.include([], [{'page': 5, 'text': classifier}], MATERIAL,
                            'GLUE prediction formulation', 2, prediction_protocol=True)
    assert row['text'] == classifier and row['location'][evidence.LOCATION] == evidence.PREDICTION


def test_prediction_context_prefers_inputs_and_outputs_from_the_same_owned_passage():
    generic = 'For GLUE, the classification layer reads the representation of the first token.'
    binary = ('QNLI is a binary classification task. The positive examples are (question, sentence) pairs '
              'where the sentence contains the answer, and the negative examples do not contain it.')
    ranking = ('For QNLI we adopt a pairwise ranking formulation. Candidate answers are compared to one '
               'another, and a single (question, candidate) pair is classified as positive. '
               'We adopt the ranking approach for our test submission.')
    question = '对照 QNLI 预测任务形式'
    for precise in (binary, ranking):
        pages = [{'page': 5, 'text': generic}, {'page': 14, 'text': precise}]
        row, = evidence.include([], pages, MATERIAL, question, 2, prediction_protocol=True, prediction_objects=True)
        assert row['location']['page'] == 14
        assert row['location']['comparisonContextRevision'] == 4
        assert 'classified as positive' in row['text'] or 'negative examples' in row['text']
        source = {**row, 'workId': 'paper', 'ownerMaterialId': 'paper'}
        assert evidence.owned_literal(source, row['location'], row['text'], [MATERIAL])
        assert not evidence.owned_literal({**source, 'ownerMaterialId': 'other'}, row['location'], row['text'], [MATERIAL])
    legacy, = evidence.include([], [{'page': 5, 'text': generic}, {'page': 14, 'text': binary}],
                               MATERIAL, question, 2, prediction_protocol=True)
    assert legacy['text'] == generic
    assert legacy['location']['comparisonContextRevision'] == 3
