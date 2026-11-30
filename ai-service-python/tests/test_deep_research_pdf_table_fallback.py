from core.pdf_repeated_metric_tables import verified_metric_tables
from services.deep_research.table_note_index import matched_protocols


def draw(text, x, y):
    return {'text': text, 'x': x, 'y': y, 'tokens': [{'text': text, 'x': x}]}


def test_imagenet_accuracy_uses_the_aligned_column_and_keeps_the_dagger_note(monkeypatch):
    from core.pdf_imagenet_accuracy_tables import verified_imagenet_accuracy_tables
    from unittest.mock import Mock

    caption = 'Table 2: ImageNet-1K validation set.'
    note = '† denotes additional fine-tuning.'
    layout = '\n'.join((
        '                    image                    ImageNet',
        'Method               size       #param.      top-1 acc.',
        'Backbone-A           2562       28M          73.2' + ' ' * 24 + 'Side score 96.9',
        'Backbone-A†          2562       28M          76.4 +3.2',
        caption,
        note,
    ))
    plain = '\n'.join(('Methodimage', 'size#param.ImageNet', 'top-1 acc.',
                       'Backbone-A 256228M 73.2', 'Backbone-A† 256228M 76.4 +3.2', caption, note))
    page = Mock()
    page.get.return_value = 0
    page.extract_text.return_value = layout
    table, = verified_imagenet_accuracy_tables(page, plain)
    assert table['caption'] == f'{caption} {note}'
    assert table['tableData'] == {'groups': [['ImageNet-1K', ['Top-1 (%)']]],
                                  'rows': [[2, 'Backbone-A', ['73.2%']], [3, 'Backbone-A†', ['76.4%']]]}
    assert not verified_imagenet_accuracy_tables(page, plain + '\n' + caption)
    assert not verified_imagenet_accuracy_tables(page, plain.replace(note, 'Another condition.'))
    changed, = verified_imagenet_accuracy_tables(page, plain.replace('76.4', '74.6'))
    assert changed['tableData']['rows'] == [[2, 'Backbone-A', ['73.2%']]]


def test_imagenet_validation_columns_keep_quoted_accuracy_error_and_evaluation_splits(monkeypatch):
    from core import pdf_imagenet_validation_tables as parser
    from services.deep_research.local_sources import LocalTaskRetriever, _requested_metrics

    title = 'Table 5: Throughput on and accuracy on ImageNet, ImageNet Real and ImageNet V2 with no external data.'
    # Same printed top-1 headings, each assigned by the heading above it.
    header = 'Network #param. size (image/s) top-1 top-1 top-1'
    names = 'image throughput ImNet Real V2'
    x = [20, 130, 170, 210, 260, 295, 328]
    body = [('First-S', '22M', '224', '940.4', '79.8', '85.7', '68.5'),
            ('Second-S', '38M', '224', '660.4', '80.1', '87.3', '70.5')]
    plain = '\n'.join([names, header, 'First-S 22M 2242940.4 79.8 85.7 68.5',
                       'Second-S 38M 2242 660.4 80.1 87.3 70.5', title])
    drawn = [draw(title, 20, 88)]
    drawn += [draw(t, c, 30) for t, c in zip(names.split(), x[2:], strict=True)]
    drawn += [draw(t, c, 40) for t, c in zip(header.split(), x, strict=True)]
    for row, y in zip(body, (60, 70), strict=True):
        drawn += [draw(t, c, y) for t, c in zip(row, x, strict=True)]
        drawn.append(draw('2', 181, y - 3))
    monkeypatch.setattr(parser, 'drawing_runs', lambda _: drawn)
    monkeypatch.setattr(parser, 'horizontal_rules', lambda _: [(16, 352, 44)])
    accuracy, = parser.verified_imagenet_validation_tables({}, plain)
    assert accuracy['tableData']['groups'][1:] == [
        ['ImageNet-1K', ['Top-1 accuracy']], ['ImageNet ReaL', ['Top-1 accuracy']],
        ['ImageNet V2', ['Top-1 accuracy']]]
    assert accuracy['tableData']['rows'][0] == [2, 'First-S', ['22M', '224×224', '940.4', '79.8', '85.7', '68.5']]
    assert not parser.verified_imagenet_validation_tables({}, plain.replace('ImNet Real', 'Real ImNet'))
    assert not parser.verified_imagenet_validation_tables({}, plain.replace('79.8 85.7', '85.7 79.8'))
    assert not parser.verified_imagenet_validation_tables({}, '\n'.join([names, header, *reversed(plain.splitlines()[2:4]), title]))
    material = {'contentHash': 'fixed-hash', 'versionId': 'v1'}
    record = {'question': '报告 First-S 的 ImageNet 验证集 top-1 准确率。'}
    passages = LocalTaskRetriever._pdf_passages('owned', material, [{'page': 12, 'verifiedTables': [accuracy]}],
                                              record=record)
    table, = [item['tableData'] for item in passages if item.get('tableData')]
    assert table['groups'][-1] == ['ImageNet-1K', ['Top-1 accuracy']]
    assert table['rows'] == [[2, 'First-S', ['22M', '224×224', '940.4', '79.8']]]

    from copy import deepcopy
    from services.deep_research.authored_body import decode
    from services.deep_research.comparison_measurement_display import preserve_imagenet_score_spelling
    from services.deep_research.table_bindings import validate_comparison_measurements
    from services.deep_research.verification import precheck_claims

    passage, = [item for item in passages if item.get('tableData')]
    evidence = [{**passage, 'evidenceId': 'e1', 'quote': passage['text'],
                 'sourceWorkId': 'owned', 'sourceVersionId': 'v1', 'verification': {'literal': 'passed'}}]
    bindings = [{'evidenceId': 'e1', 'rowNumber': 2, 'groupIndex': group, 'metric': metric, 'value': value}
                for group, metric, value in ((0, 'Input size', '224×224'), (1, 'Top-1 accuracy', '79.8'))]
    report = {'claims': [{'claimId': 'a', 'kind': 'reported', 'detailLevel': 'fulltext',
                          'evidenceRefs': ['e1'], 'tableBindings': bindings,
                          'body': {'prose': {'text': 'First-S 的 top-1准确率为79.8%。',
                                            'conditions': {'原表测量': 'Input size 224×224；ImageNet-1K / First-S：Top-1 accuracy 79.8'}}}}],
              'comparisonCells': {'layout': [{'source': 'P1', 'axisTitle': '分类准确率', 'claimIds': ['a']}],
                                  'sources': {'P1': {'workId': 'owned', 'versionId': 'v1'}}}}
    initial = deepcopy(report)
    assert preserve_imagenet_score_spelling(deepcopy(report), [{**evidence[0], 'sourceVersionId': 'v2'}]) == []
    audit, = preserve_imagenet_score_spelling(report, evidence)
    assert audit['original'] == 'top-1准确率为79.8%' and audit['replacement'] == 'top-1准确率为79.8'
    assert initial['claims'][0]['body']['prose']['text'].endswith('79.8%。')
    claim, = report['claims']
    assert claim['tableBindings'] == bindings and claim['evidenceRefs'] == ['e1']
    decoded = decode(claim)
    assert precheck_claims([decoded], evidence, table_references_version=4)['candidates']
    assert validate_comparison_measurements(
        {**decoded, 'text': decoded['text'] + '模型 Size 224MB。'}, evidence) == 'unbound_table_measurement'

    title = 'Table 2: Image classification performance on the ImageNet validation set. Input scale is 224 × 224.'
    heading = ('Method', '#Param(M)', 'GFLOPs', 'Top-1Err(%)')
    body = [('Small (ours)', '24.5', '3.8', '20.2'), ('Large (ours)', '61.4', '9.8', '18.3')]
    drawn = [draw(title, 20, 88)]
    for row, y in zip((heading, *body), (40, 60, 70), strict=True):
        drawn += [draw(t, c, y) for t, c in zip(row, (20, 170, 225, 282), strict=True)]
    plain = '\n'.join([' '.join(heading), *(' '.join(row) for row in body), title])
    error, = parser.verified_imagenet_validation_tables({}, plain)
    assert error['tableData']['groups'][-1] == ['ImageNet-1K', ['Top-1 error (%)']]
    assert error['tableData']['rows'][0] == [2, 'Small (ours)', ['24.5', '3.8', '20.2%']]
    assert not parser.verified_imagenet_validation_tables({}, plain.replace('Top-1Err(%)', 'Top-1Acc(%)'))
    assert 'TOP1_ERROR' in _requested_metrics('top-1 错误率', classification=True, imagenet_validation=True)


def test_classification_columns_keep_device_latency_separate_from_adjacent_table(monkeypatch):
    from core import pdf_classification_tables as classification

    header = 'Network Top-1 MAdds Params P-1 P-2 P-3'
    first = 'Model-A 71.2 250 3.4M 62 72 52'
    second = 'Model-B 74.3 230 5.4M 50 60 40'
    caption = 'Table 3. ImageNet floating point. All latencies are in ms on a single large core.'
    positions = (50, 115, 145, 175, 205, 235, 265)
    runs = [draw(caption, 45, 90), draw('39', 340, 65)]
    for line, y in ((header, 40), (first, 55), (second, 65)):
        runs.extend(draw(value, x, y) for x, value in zip(positions, line.split(), strict=True))
    monkeypatch.setattr(classification, 'drawing_runs', lambda _: runs)
    monkeypatch.setattr(classification, 'horizontal_rules', lambda _: [(47, 284, 45), (47, 284, 77)])

    plain = '\n'.join((header, first, second, caption))
    table, = classification.verified_classification_tables({}, plain)
    rows = table['tableData']['rows']
    assert rows == [[2, 'Model-A', ['71.2', '250', '3.4M', '62', '72', '52']],
                    [3, 'Model-B', ['74.3', '230', '5.4M', '50', '60', '40']]]
    assert table['tableData']['groups'][0][1][3:] == [
        'Pixel 1 latency (ms)', 'Pixel 2 latency (ms)', 'Pixel 3 latency (ms)']
    assert not classification.verified_classification_tables({}, plain.replace('71.2', '99.0'))
    assert not classification.verified_classification_tables({}, '\n'.join((header, second, first, caption)))
    assert not classification.verified_classification_tables({}, plain.replace('in ms', 'in seconds'))


def test_split_classification_header_binds_device_latency_and_resolution(monkeypatch):
    from core import pdf_classification_tables as classification

    left, right, top, bottom = 48, 304, 100, 176
    positions = (52, 135, 165, 190, 217, 245, 275)
    names = ('Eval', 'Param', 'FLOPs', 'GPU', 'Mobile', 'Top-1')
    subheader = ('Image', 'Latency', 'Latency', 'Acc.')
    units = ('Size', '(M)', '(G)', '(ms)', '(ms)', '(%)')
    body = (
        ('Model-A', '256', '20.6', '3.8', '3.8', '2.6', '82.6'),
        ('Model-A', '384', '20.6', '7.4', '5.3', '3.7', '83.6'),
        ('Model-B', '224', '16.0', '3.1', '-', '2.9', '80.0'),
    )
    caption = ('Table 5: Comparison of different methods', 'on ImageNet-1k classification.')
    plain = '\n'.join([
        'adjacent prose ends on Model ' + ' '.join(names), ' '.join(subheader), ' '.join(units),
        *(' '.join(row) for row in body), *caption,
    ])
    rules = [(left, right, y) for y in (70, top, bottom)]
    fixed = [draw('Model', positions[0], 83),
             *(draw(word, positions[i], 88) for i, word in zip((1, 4, 5, 6), subheader, strict=True)),
             *(draw(word, x, 96) for x, word in zip(positions[1:], units, strict=True)),
             draw(caption[0], left - 8, 192), draw(caption[1], left - 8, 204)]
    for row, y in zip(body, (112, 130, 148), strict=True):
        fixed.extend(draw(word, x, y) for x, word in zip(positions, row, strict=True))
    monkeypatch.setattr(classification, 'horizontal_rules', lambda _: rules)

    def set_drawn_names(labels):
        monkeypatch.setattr(classification, 'drawing_runs', lambda _: fixed + [
            draw(word, x, 79) for x, word in zip(positions[1:], labels, strict=True)
        ])

    set_drawn_names(names)
    table, = classification.verified_classification_tables({}, plain)
    assert table['tableData']['groups'][0][1][-3:] == [
        'GPU latency (ms)', 'Mobile latency (ms)', 'Top-1 (%)',
    ]
    assert table['tableData']['rows'] == [[i, row[0], list(row[1:])] for i, row in enumerate(body, 2)]
    changed, = classification.verified_classification_tables({}, plain.replace('3.8 2.6', '2.6 3.8'))
    assert [row[0] for row in changed['tableData']['rows']] == [3, 4]
    set_drawn_names(('Eval', 'Param', 'FLOPs', 'Mobile', 'GPU', 'Top-1'))
    assert not classification.verified_classification_tables({}, plain)


def test_device_table_short_model_name_is_bound_to_requested_paper_family():
    from services.deep_research.local_sources import LocalTaskRetriever

    packet = {'groups': [['ImageNet-1K', ['Mobile latency (ms)', 'Top-1 (%)']]],
              'rows': [[2, 'Other-SA24', ['1.0', '72.9']],
                       [3, 'ExampleNet-SA24', ['2.6', '82.6']]]}
    pages = [{'page': 6, 'verifiedTables': [{'number': '5', 'caption': 'ImageNet-1K classification',
              'classificationProjection': True, 'classificationDeviceProjection': True, 'tableData': packet}]}]
    material = {'contentHash': 'a' * 64, 'title': 'ExampleNet: An efficient classifier'}

    table, = LocalTaskRetriever._pdf_passages('paper.pdf', material, pages,
        record={'question': '给出 ExampleNet 表5中 SA24 的手机延迟。'})
    assert table['tableData']['rows'] == packet['rows'][1:]
    assert table['location']['classificationResultRows'] == [3]
    assert not LocalTaskRetriever._pdf_passages('paper.pdf', material, pages,
        record={'question': '介绍 ExampleNet。SA24 的延迟是多少？'})
    assert not LocalTaskRetriever._pdf_passages('paper.pdf', material, pages,
        record={'question': '给出 Other 表5中 SA24 的手机延迟。'})


def test_cifar_error_table_preserves_model_configuration_and_explicit_metric_unit(monkeypatch):
    from core import pdf_cifar_error_tables as cifar
    from services.deep_research.local_sources import LocalTaskRetriever

    heading = ('Network', '# of Params', 'Output Feat. Dim.', 'Depth', 'Training Mem.', 'CIFAR-10', 'CIFAR-100')
    positions = (66, 203, 258, 335, 369, 436, 486)
    rows = [
        ('ResNet [7]', '1.7M', '64', '110', '547MB', '5.46', '24.33'),
        ('Wide ResNet (width×10) [34]', '36.5M', '640', '28', '1,383MB', '4.17', '20.50'),
        ('PyramidNet (bottleneck, α = 200)', '26.0M', '864', '272', '5,005MB', '3.31±0.08', '16.35±0.24'),
    ]
    caption = 'Table 4. Top-1 error rates (%) on CIFAR datasets.'
    runs = [draw(caption, 52, 124)]
    for row, y in zip([heading, *rows], (60, 74, 88, 102), strict=True):
        runs.extend(draw(value, x, y) for value, x in zip(row, positions, strict=True))
    monkeypatch.setattr(cifar, 'drawing_runs', lambda _: runs)
    monkeypatch.setattr(cifar, 'horizontal_rules', lambda _: [(60, 530, 65), (60, 530, 110)])
    text = '\n'.join([' '.join(heading), *(' '.join(row) for row in rows), caption])
    table, = cifar.verified_cifar_error_tables({}, text)
    assert not cifar.verified_cifar_error_tables({}, text.replace('16.35±0.24', '16.34±0.24'))
    assert not cifar.verified_cifar_error_tables({}, text.replace('error rates (%)', 'accuracy (%)'))

    pages = [{'page': 7, 'text': text, 'verifiedTables': [table]}]
    record = {'question': '报告 width×10 的 Wide ResNet 与深度 272、α=200 的 PyramidNet 在 CIFAR-100 的错误率。'}
    material = {'contentHash': 'hashed-version', 'versionId': 'version'}
    result, = [row for row in LocalTaskRetriever._pdf_passages('owned', material, pages, record=record)
               if row.get('tableData')]
    assert result['location']['page'] == 7 and result['location']['section'] == 'Table 4'
    assert result['tableData']['groups'][-1] == ['CIFAR-100', ['Top-1 error (%)']]
    assert len(result['tableData']['groups']) == 2
    assert [(label, values[-1]) for _, label, values in result['tableData']['rows']] == [
        (rows[1][0], '20.50'), (rows[2][0], '16.35±0.24')]


def test_glue_table_keeps_repeated_model_scores_in_their_reported_splits(monkeypatch):
    from core import pdf_glue_tables as glue
    from services.deep_research.local_sources import LocalTaskRetriever

    header = 'MNLI QNLI QQP RTE SST MRPC CoLA STS WNLI Avg'
    dev = 'Single-task single models on dev'
    leaderboard = 'Ensembles on test (from leaderboard)'
    caption = 'Table 5: Results on GLUE.'
    dev_row = 'Model-A 80.1/80.2 85.5 70.1 50.2 95.0 83.2 55.2 81.1 50.0 -'
    test_row = 'Model-A 81.0/81.1 89.2 72.2 51.3 96.1 84.0 56.3 82.4 51.0 70.1'
    runs = [draw(dev, 40, 40), draw(leaderboard, 40, 66), draw(caption, 40, 106)]
    columns = tuple(range(120, 520, 40))
    runs += [draw(value, x, 25) for value, x in zip(header.split(), columns, strict=True)]
    for row, y in ((dev_row, 52), (test_row, 79)):
        runs += [draw(value, x, y) for value, x in zip(row.split(), (40, *columns), strict=True)]
    monkeypatch.setattr(glue, 'drawing_runs', lambda _: runs)
    plain = '\n'.join((header, dev, dev_row, leaderboard, test_row, caption))
    table, = glue.verified_glue_tables({}, plain)
    assert table['tableData']['rows'] == [
        [3, 'Model-A / GLUE dev / single model', ['85.5']],
        [5, 'Model-A / GLUE test / ensemble', ['89.2']],
    ]
    assert not glue.verified_glue_tables({}, plain.replace('89.2', '85.5'))
    assert not glue.verified_glue_tables({}, plain.replace(dev_row, test_row).replace(leaderboard, dev))
    assert not glue.verified_glue_tables({}, plain.replace(leaderboard, 'Ensembles on dev (from leaderboard)'))

    pages = [{'page': 8, 'text': plain, 'verifiedTables': [table]}]
    material = {'contentHash': 'hashed-version'}
    for split, expected in [('测试', '89.2'), ('开发集', '85.5')]:
        rows = LocalTaskRetriever._pdf_passages(
            'owned', material, pages, record={'question': f'Model-A 的 QNLI {split}分数？'})
        passage, = [row for row in rows if row.get('tableData')]
        assert [values for _, _, values in passage['tableData']['rows']] == [[expected]]


def test_sectioned_efficiency_table_keeps_repeated_method_rows_in_their_dataset(monkeypatch):
    from core.pdf_sectioned_efficiency_tables import verified_sectioned_efficiency_tables
    from services.deep_research.named_table_scope import sectioned_efficiency_request_packet

    header = 'PSNR ↑ SSIM ↑ Train Time ↓ # Params ↓'
    first, second = 'NeRF [24] (static, synthetic)', 'LLFF [23] (static, real)'
    caption = 'Table 3. Efficiency and quality.'
    source_rows = ['Ours-hybrid 33.62 0.967 38 min 34M', 'Ours-hybrid 26.92 0.847 33 min 19M']
    drawn = [draw(first, 112, 61), draw(second, 112, 101), draw(caption, 30, 156)]
    for x, token in zip((120, 147, 155, 178, 188, 209, 229, 241, 246, 275),
                        header.split(), strict=True):
        drawn.append(draw(token, x, 45))
    for y, raw_row in zip((74, 114), source_rows, strict=True):
        for x, token in zip((52, 125, 160, 200, 211, 248), raw_row.split(), strict=True):
            drawn.append(draw(token, x, y))
        drawn.append(draw('Unrelated adjacent prose', 320, y))
    rules = [(52, 285, y) for y in (35, 50, 95, 140)]
    rules += [(left, right, y) for left, right in ((52, 114), (127, 285)) for y in (66, 106)]
    monkeypatch.setattr('core.pdf_sectioned_efficiency_tables.drawing_runs',
                        lambda _, *, modern_encoding: drawn if modern_encoding else [])
    monkeypatch.setattr('core.pdf_sectioned_efficiency_tables.horizontal_rules', lambda _: rules)
    text = '\n'.join([header, first, source_rows[0], second, source_rows[1], caption])
    table, = verified_sectioned_efficiency_tables({}, text)
    packet = table['tableData']
    assert packet['rows'] == [
        [3, f'Ours-hybrid / {first}', ['33.62', '0.967', '38 min', '34M']],
        [5, f'Ours-hybrid / {second}', ['26.92', '0.847', '33 min', '19M']],
    ]
    assert sectioned_efficiency_request_packet(packet, '3', {
        'question': '查看表 3 的 LLFF 小节中 Ours-hybrid 的 SSIM。',
    })['rows'] == [packet['rows'][1]]
    assert sectioned_efficiency_request_packet(packet, '3', {'question': '查看表 3 的 Ours-hybrid。'}) is None
    assert verified_sectioned_efficiency_tables({}, text.replace(second, first)) == []
    changed, = verified_sectioned_efficiency_tables({}, text.replace('33.62', '33.26'))
    assert changed['tableData']['rows'] == [packet['rows'][1]]


def test_individual_triplet_columns_require_matching_rows_and_a_trailing_caption(monkeypatch):
    from core.pdf_triplet_benchmarks import verified_plain_triplet_tables
    from services.deep_research.named_table_scope import triplet_request_packet

    caption = 'Table 1: Benchmark results.'
    header = 'Method PSNR ↑ SSIM ↑ LPIPS ↓ PSNR ↑ SSIM ↑ LPIPS ↓'
    drawn = [draw('Synthetic 360', 108, 40), draw('◦', 173, 37),
             draw('Forward-Facing', 203, 40), draw(caption, 30, 110)]
    for x, token in zip((30, 100, 117, 130, 147, 160, 180, 200, 217, 230, 247, 260, 280),
                        header.split(), strict=True):
        drawn.append(draw(token, x, 50))
    for y, row in ((72, 'LLFF 24.13 0.909 0.212 22.10 0.811 0.310'),
                   (88, 'Ours 26.50 0.935 0.250 24.01 0.899 0.255')):
        for x, token in zip((30, 104, 134, 164, 204, 234, 264), row.split(), strict=True):
            drawn.append(draw(token, x, y))
    monkeypatch.setattr('core.pdf_triplet_benchmarks.drawing_runs',
                        lambda _, *, modern_encoding: drawn if modern_encoding else [])
    monkeypatch.setattr('core.pdf_triplet_benchmarks.horizontal_rules', lambda _: [(28, 300, 54)])
    text = '\n'.join(['Synthetic 360 ◦ Forward-Facing', header,
                      'LLFF 24.13 0.909 0.212 22.10 0.811 0.310',
                      'Ours 26.50 0 .935 0.250 24.01 0.899 0.255', caption])
    table, = verified_plain_triplet_tables({}, text)
    assert table['tableData'] == {
        'groups': [['Synthetic 360◦', ['PSNR', 'SSIM', 'LPIPS']],
                   ['Forward-Facing', ['PSNR', 'SSIM', 'LPIPS']]],
        'rows': [[2, 'LLFF', ['24.13', '0.909', '0.212', '22.10', '0.811', '0.310']],
                 [3, 'Ours', ['26.50', '0.935', '0.250', '24.01', '0.899', '0.255']]],
    }
    assert verified_plain_triplet_tables({}, text.replace('0 .935', '0 .953')) == []
    assert verified_plain_triplet_tables({}, text.removesuffix(caption)) == []
    assert verified_plain_triplet_tables({}, text.replace('Synthetic 360', 'Wrong group')) == []
    selection = triplet_request_packet(table['tableData'], {
        'question': '核对表 1 的 Forward-Facing，比较 Ours 和 LLFF。',
        'namedTablePdfFallbackVersion': 3,
    })
    assert selection == {
        'groups': [['Forward-Facing', ['PSNR', 'SSIM', 'LPIPS']]],
        'rows': [[2, 'LLFF', ['22.10', '0.811', '0.310']],
                 [3, 'Ours', ['24.01', '0.899', '0.255']]],
    }


def test_triplet_table_checks_each_dataset_and_row_against_the_original_drawing(monkeypatch):
    from core.pdf_triplet_benchmarks import verified_triplet_tables
    from services.deep_research.named_table_scope import triplet_request_packet

    caption = 'Table 1: Results with the same number of Gaussians.'
    header = ['PSNR', '↑', '/', 'SSIM', '↑', '/', 'LPIPS', '↓']
    rows = [
        ['3DGS', '[9]-Random.', '33.42', '/', '0.97', '/', '0.04', '27.89', '/', '0.84', '/', '0.26'],
        ['Ours', '(Random)', '33.85', '/', '0.97', '/', '0.04', '29.58', '/', '0.89', '/', '0.19'],
        ['Ours', '(SfM)', '33.90', '/', '0.97', '/', '0.03', '29.83', '/', '0.89', '/', '0.19'],
    ]
    drawn = [draw(caption, 23, 27), draw('NeRF Synthetic [1]', 93, 60), draw('MipNeRF 360 [2]', 172, 60)]
    for offset in (0, 80):
        drawn.extend(draw(token, 100 + offset + 7*i, 70) for i, token in enumerate(header))
    xs = [30, 50, 95, 107, 116, 130, 142, 175, 187, 196, 210, 222]
    for y, row in zip((83, 93, 103), rows, strict=True):
        drawn.extend(draw(token, x, y) for x, token in zip(xs, row, strict=True))
    monkeypatch.setattr('core.pdf_triplet_benchmarks.drawing_runs', lambda _: drawn)
    monkeypatch.setattr('core.pdf_triplet_benchmarks.horizontal_rules', lambda _: [(29, 250, y) for y in (50, 75, 109)])
    text = '\n'.join([caption, 'NeRF Synthetic [1] MipNeRF 360 [2]', ' '.join(header * 2),
                      *(' '.join(row) for row in rows)])
    table, = verified_triplet_tables({}, text)
    projected = triplet_request_packet(table['tableData'], {
        'question': '核对表 1 的 MipNeRF 360，原始 3DGS 和作者方法随机初始化的 PSNR 与 LPIPS。'})
    assert projected == {'groups': [['MipNeRF 360', ['PSNR', 'SSIM', 'LPIPS']]], 'rows': [
        [2, '3DGS / random', ['27.89', '0.84', '0.26']], [3, 'Ours / random', ['29.58', '0.89', '0.19']],
    ]}
    altered, = verified_triplet_tables({}, text.replace('29.58', '29.72'))
    assert not any(row[1] == 'Ours / random' for row in altered['tableData']['rows'])
    assert not verified_triplet_tables({}, text.replace('MipNeRF 360 [2]', 'Another Dataset [2]'))


def test_detection_table_retains_primary_ap_and_printed_training_groups(monkeypatch):
    from core.pdf_detection_tables import verified_detection_tables

    caption = 'Table 1: Detection benchmark on COCO val2017.'
    original_group = 'End-to-end Real-time Object Detectors'
    pretrained_group = original_group + ' (Pretrained on Objects365)'
    baseline = ['Baseline-L', '42M', '136', '9.15', '53.4', '71.6', '57.4', '36.1', '57.9', '70.8']
    own = ['Detector-L', '(Ours)', '31M', '91', '8.07', '54.0', '71.6', '58.4', '36.5', '58.0', '71.9']
    pretrained = [*own[:5], '57.1', *own[6:]]
    header = ['Model', '#Params.', 'GFLOPs', 'Latency', '(ms)', *(['AP'] * 6)]
    header_x = [113, 186, 227, 268, 297, 323, 354, 385, 416, 447, 478]
    value_x = [194, 238, 283, 326, 357, 388, 419, 450, 481]
    drawn = [draw(caption, 119, 98), draw(original_group, 113, 141),
             draw(pretrained_group, 113, 200)]
    for tokens, x, y in [(header, header_x, 126), (baseline, [113, *value_x], 152),
                         (own, [113, 153, *value_x], 165), (pretrained, [113, 153, *value_x], 211)]:
        drawn.extend(draw(value, column, y) for value, column in zip(tokens, x, strict=True))
    monkeypatch.setattr('core.pdf_detection_tables.drawing_runs', lambda _: drawn)
    monkeypatch.setattr('core.pdf_detection_tables.horizontal_rules', lambda _: [(108, 504, 134), (108, 504, 191)])
    text = '\n'.join([caption, 'Model #Params. GFLOPs Latency (ms) APvalAPval', '50 APval',
                      '75 APval', 'S APval', 'M APval', 'L', original_group,
                      ' '.join(baseline), ' '.join(own), pretrained_group, ' '.join(pretrained)])
    result, = verified_detection_tables({}, text)
    assert result['tableData']['groups'] == [['', ['Latency (ms)', 'APval']]]
    rows = result['tableData']['rows']
    assert [(label, values) for _, label, values in rows] == [
        ('Baseline-L / ' + original_group, ['9.15', '53.4']),
        ('Detector-L (Ours) / ' + original_group, ['8.07', '54.0']),
        ('Detector-L (Ours) / ' + pretrained_group, ['8.07', '57.1']),
    ]
    changed, = verified_detection_tables({}, text.replace('9.15 53.4', '9.15 71.6', 1))
    assert changed['tableData']['rows'] == rows[1:]
    copied, = verified_detection_tables({}, text.replace('8.07 54.0', '8.07 57.1', 1))
    assert copied['tableData']['rows'] == [rows[0], rows[2]]
    monkeypatch.setattr('core.pdf_detection_tables.horizontal_rules', lambda _: [(108, 504, 134)])
    assert not verified_detection_tables({}, text)


def test_pdf_only_table_requires_same_group_headers_and_matching_drawn_rows(monkeypatch):
    runs = [draw('Dataset A', 185, 54), draw('Dataset B', 285, 54),
            draw('FPS', 170, 61), draw('Size', 220, 61), draw('FPS', 270, 61), draw('Size', 320, 61),
            draw('Base', 132, 69), draw('100', 170, 69), draw('50MB', 220, 69),
            draw('150', 270, 69), draw('60MB', 320, 69),
            draw('Ours', 132, 76), draw('200', 170, 76), draw('20MB', 220, 76),
            draw('230', 270, 76), draw('30MB', 320, 76),
            draw('Table 1: Comparison.', 132, 94)]
    monkeypatch.setattr('core.pdf_repeated_metric_tables.drawing_runs', lambda _: runs)
    monkeypatch.setattr('core.pdf_model_table.horizontal_rules', lambda _: [(130, 355, 45), (130, 355, 85)])
    text = ('Methods Dataset A Dataset B\nFPS↑ Size↓ FPS↑ Size↓\n'
            'Base 100 50MB 150 60MB\nOurs 200 20MB 230 30MB\nTable 1: Comparison.')
    table, = verified_metric_tables({}, text)
    assert table['number'] == '1'
    assert table['tableData'] == {
        'groups': [['Dataset A', ['FPS', 'Size']], ['Dataset B', ['FPS', 'Size']]],
        'rows': [[2, 'Base', ['100', '50MB', '150', '60MB']], [3, 'Ours', ['200', '20MB', '230', '30MB']]],
    }
    assert table['metricDirections'] == ('↑', '↓', '↑', '↓')
    assert not verified_metric_tables({}, text.replace('200 20MB', '20MB 200'))
    assert not verified_metric_tables({'/Rotate': 90}, text)


def test_detection_table_distinguishes_end_to_end_forward_and_marked_ap(monkeypatch):
    from core.pdf_detection_tables import verified_detection_tables
    from services.deep_research.local_sources import LocalTaskRetriever

    caption = 'Table 1: COCO baseline comparison.'
    note = 'Latency denotes time without post-processing. † means the alternate variant.'
    header = ['Model', '#Param.(M)', 'FLOPs(G)', 'AP', '(%)', 'Latency(ms)', 'Latency', '(ms)']
    runs = [draw(caption, 101, 70), draw(note, 101, 81),
            draw('val', 318, 103), draw('f', 449, 103), draw('†', 341, 133)]
    runs.extend(draw(v, x, 108) for v, x in zip(header, [100, 185, 240, 300, 330, 360, 418, 465], strict=True))
    for y, row, xs in [
        (124, ['Base-B', '[4]', '25.3', '102.1', '52.5', '10.57', '6.13'],
         [100, 137, 191, 248, 309, 373, 444]),
        (137, ['New-B', '(Ours)', '19.1', '92.0', '52.5', '/', '52.7', '5.74', '5.67'],
         [100, 136, 191, 248, 296, 316, 325, 373, 444]),
    ]:
        runs.extend(draw(v, x, y) for v, x in zip(row, xs, strict=True))
    monkeypatch.setattr('core.pdf_detection_tables.drawing_runs', lambda _: runs)
    monkeypatch.setattr('core.pdf_detection_tables.horizontal_rules', lambda _: [(96, 490, 115), (96, 490, 150)])
    text = '\n'.join([
        caption, note, 'Model #Param.(M) FLOPs(G) APval(%) Latency(ms) Latencyf(ms)',
        'Base-B [4] 25.3 102.1 52.5 10.57 6.13', 'New-B (Ours) 19.1 92.0 52.5 /52.7†5.74 5.67',
    ])
    table, = verified_detection_tables({}, text, comparison_columns=True)
    assert table['tableData'] == {
        'groups': [['', ['APval', 'Latency (ms)', 'Latencyf (ms)', 'APval †']]],
        'rows': [[2, 'Base-B [4]', ['52.5', '10.57', '6.13', '-']],
                 [3, 'New-B (Ours)', ['52.5', '5.74', '5.67', '52.7']]],
    }
    material = {'contentHash': 'hash', 'versionId': 'v1'}
    page = {'page': 7, 'text': '', 'verifiedTables': [table]}
    row, = LocalTaskRetriever._pdf_passages('paper', material, [page],
        record={'question': '比较 Base-B 和 New-B，New-B 只用不带 † 的结果。'})
    assert row['tableData']['groups'] == [['', ['APval', 'Latency (ms)', 'Latencyf (ms)']]]
    assert row['tableData']['rows'][1][2] == ['52.5', '5.74', '5.67']
    assert '52.7' not in row['text']
    assert not verified_detection_tables({}, text)
    assert not verified_detection_tables({}, text.replace('5.74 5.67', '5.67 5.74'), comparison_columns=True)
    runs[:] = [r for r in runs if r['text'] != '†']
    assert not verified_detection_tables({}, text, comparison_columns=True)


def test_detection_table_verifies_the_primary_ap_range_against_its_subscript(monkeypatch):
    from core.pdf_detection_tables import verified_detection_tables

    caption = 'Table 2. COCO validation scores.'
    range_labels = ['50:95', '50', '75', 'S', 'M', 'L']
    columns = [256, 298, 340, 382, 424, 466]
    base = ['Model', '#Param.', '(M)', 'FLOPs', '(G)']
    runs = [draw(caption, 101, 72)]
    runs.extend(draw(v, x, 97) for x, v in zip([100, 156, 181, 206, 234], base, strict=True))
    for x, label in zip(columns, range_labels, strict=True):
        runs.extend([draw('AP', x, 97), draw('(%)', x + 20, 97), draw(label, x + 7, 100)])
    model_rows = [
        ['Base-C', '25.5', '102.8', '53.0', '70.2', '57.8', '36.2', '58.5', '69.3'],
        ['New-C', '23.4', '99.8', '54.0', '71.2', '58.8', '38.2', '58.5', '71.3'],
    ]
    for y, values in zip([115, 128], model_rows, strict=True):
        runs.extend(draw(v, x, y) for x, v in zip([100, 162, 213, *[x+10 for x in columns]], values, strict=True))
    monkeypatch.setattr('core.pdf_detection_tables.drawing_runs', lambda _: runs)
    monkeypatch.setattr('core.pdf_detection_tables.horizontal_rules', lambda _: [(95, 496, 106), (95, 496, 137)])
    text = '\n'.join([caption, ' '.join(base) + ' APval',
                     *[f'{x}(%) APval' for x in range_labels[:-1]], 'L(%)',
                     *(' '.join(values) for values in model_rows)])
    table, = verified_detection_tables({}, text, comparison_columns=True)
    assert table['tableData'] == {'groups': [['', ['APval']]],
                                 'rows': [[2, 'Base-C', ['53.0']], [3, 'New-C', ['54.0']]]}
    assert not verified_detection_tables({}, text.replace('53.0 70.2', '70.2 53.0'), comparison_columns=True)
    runs[:] = [r for r in runs if r['text'] != '50:95']
    assert not verified_detection_tables({}, text, comparison_columns=True)


def test_detection_caption_below_keeps_batch_and_self_distillation_columns(monkeypatch):
    from core.pdf_detection_tables import verified_detection_tables
    from services.deep_research.local_sources import LocalTaskRetriever

    caption = ('Table 2: Comparisons on COCO 2017val. FPS and latency are measured in FP16-precision '
               'on a Tesla T4 with TensorRT. ‡ represents self-distillation.')
    header = 'Method Input Size APval APval50 FPS FPS Latency Params FLOPs(bs=1) (bs=32) (bs=1)'
    titles = 'Method Input Size AP AP FPS FPS Latency Params FLOPs'
    rows = ['Detector-A 640 51.8% / 52.8%‡ 69.2% / 70.3%‡ 98 116 10.3 ms 59.6 M 150.7 G',
            'Detector-B 640 51.4% 68.6% 101 127 10.1 ms 52.2 M 110.1 G']
    drawn = [draw(caption, 50, 152), draw('50', 308, 89)]
    for text, xs, y in [
        (titles, [94, 170, 192, 233, 297, 344, 370, 396, 436, 475], 87),
        ('val val', [244, 308], 84), ('(bs=1) (bs=32) (bs=1)', [346, 371, 405], 92),
        (rows[0].replace('‡', ''), [94, 182, 217, 241, 245, 280, 304, 309, 347, 371, 397, 414, 437, 454, 474, 495], 111),
        (rows[1], [94, 182, 233, 296, 345, 371, 397, 414, 437, 454, 474, 495], 125),
    ]:
        drawn.extend(draw(token, x, y) for token, x in zip(text.split(), xs, strict=True))
    monkeypatch.setattr('core.pdf_detection_tables.drawing_runs', lambda _: drawn)
    monkeypatch.setattr('core.pdf_detection_tables.horizontal_rules', lambda _: [(89, 506, y) for y in (73, 97, 137)])
    text = '\n'.join([header, *rows, caption])
    table, = verified_detection_tables({}, text, comparison_columns=True)
    assert table['tableData'] == {
        'groups': [['', ['APval (%)', 'APval (%) with self-distillation', 'FPS bs=1', 'FPS bs=32', 'Latency (ms) bs=1']]],
        'rows': [[2, 'Detector-A', ['51.8%', '52.8%', '98', '116', '10.3']],
                 [3, 'Detector-B', ['51.4%', '-', '101', '127', '10.1']]],
    }
    material = {'contentHash': 'hash', 'versionId': 'v1'}
    evidence, = LocalTaskRetriever._pdf_passages('paper', material, [{'page': 4, 'verifiedTables': [table]}],
                                                  record={'question': 'Detector-A 的 AP 与两个 batch 的测速是多少？'})
    assert evidence['location']['table'] == 'pdf-page-4-table-2'
    assert evidence['tableData']['rows'] == table['tableData']['rows'][:1]
    assert not verified_detection_tables({}, text)
    assert not verified_detection_tables({}, text.replace('98 116', '116 98'), comparison_columns=True)
    drawn[:] = [row for row in drawn if row['text'] != '50']
    assert not verified_detection_tables({}, text, comparison_columns=True)


def test_detection_caption_below_keeps_engine_precision_and_primary_ap(monkeypatch):
    from core.pdf_detection_tables import verified_detection_tables
    from services.deep_research.local_sources import _include_metric_tables

    caption = ('Table 4: Results on COCO 2017 test-dev. '
               'The default precision of speed is FP32 for w/o trt and FP16 for with trt.')
    header = 'Method Backbone Size FPS (v100) AP AP 50 AP75 APS APM APLw/o TRT with TRT'
    labels = 'Method Backbone Size AP AP 50 AP 75 AP S AP M AP L'
    rows = ['Detector-A RepNet 640 78.1 149.2 51.4% 68.9% 55.6% 31.4% 55.3% 66.1%',
            'Detector-B RepNet 640 45.0 95.2 52.2% 69.9% 56.3% 33.3% 56.5% 67.0%']
    drawn = [draw(caption, 50, 150)]
    numeric_x = [57, 143, 235, 275, 325, 360, 392, 423, 454, 485, 516]
    for text, xs, y in [
        ('FPS (v100)', [285, 301], 79), ('w/o TRT with TRT', [268, 282, 318, 334], 88),
        (labels, [57, 143, 234, 366, 394, 404, 425, 436, 457, 468, 487, 498, 520, 530], 84),
        (rows[0], numeric_x, 110), (rows[1], numeric_x, 120),
    ]:
        drawn.extend(draw(token, x, y) for token, x in zip(text.split(), xs, strict=True))
    monkeypatch.setattr('core.pdf_detection_tables.drawing_runs', lambda _: drawn)
    monkeypatch.setattr('core.pdf_detection_tables.horizontal_rules', lambda _: [(52, 543, y) for y in (72, 92, 137)])
    text = '\n'.join([header, *rows, caption])
    table, = verified_detection_tables({}, text, comparison_columns=True)
    assert table['tableData'] == {
        'groups': [['', ['AP (%)', 'FPS V100 without TensorRT (FP32)', 'FPS V100 with TensorRT (FP16)']]],
        'rows': [[2, 'Detector-A', ['51.4%', '78.1', '149.2']], [3, 'Detector-B', ['52.2%', '45.0', '95.2']]],
    }
    source = {'sourceId': 'table', 'text': 'Detector-A AP', 'tableData': table['tableData'],
              'location': {'detectionResultRows': [2, 3]}}
    assert _include_metric_tables([], [source], 'Detector-A AP', {'AP'}, 3) == [source]
    assert not verified_detection_tables({}, text.replace('78.1 149.2', '149.2 78.1'), comparison_columns=True)
    assert not verified_detection_tables({}, text.replace('FP32 for w/o trt', 'FP16 for w/o trt'), comparison_columns=True)


def test_detection_percent_inherits_its_column_unit_and_keeps_the_measured_latency(monkeypatch):
    from core.pdf_detection_tables import verified_detection_tables

    caption = 'Table 3. Detection results on COCO val2017. The speeds are measured in the same environment.'
    header = 'Model Input shape Params(M) ↓ FLOPs(G) ↓ Latency(ms) ↓ AP(%) ↑ AP50(%) ↑'
    drawn_header = 'Model Input shape Params(M) # FLOPs(G) # Latency(ms) # AP(%) " AP50(%) "'
    rows = ['Detector-A 640×640 54.2 77.8 2.19 49.7 68.0', 'Detector-B 640×640 52.3 80.2 2.40 51.5 68.8']
    xs = [135, 198, 211, 218, 261, 310, 362, 407, 445]
    drawn = [draw(caption, 50, 75)]
    for text, positions, y in [
        (drawn_header, [142, 195, 215, 246, 286, 296, 334, 344, 389, 398, 426, 432, 469], 130),
        (rows[0].replace('×', ' \x02 '), xs, 150), (rows[1].replace('×', ' \x02 '), xs, 165),
    ]:
        drawn.extend(draw(token, x, y) for token, x in zip(text.split(), positions, strict=True))
    monkeypatch.setattr('core.pdf_detection_tables.drawing_runs', lambda _: drawn)
    monkeypatch.setattr('core.pdf_detection_tables.horizontal_rules', lambda _: [(121, 474, y) for y in (134, 180)])
    text = '\n'.join([caption, header, *rows])
    result, = verified_detection_tables({}, text, comparison_columns=2)
    assert result['tableData'] == {'groups': [['COCO val2017', ['Input shape', 'Latency (ms)', 'AP (%)']]],
                                   'rows': [[2, 'Detector-A', ['640×640', '2.19', '49.7%']],
                                            [3, 'Detector-B', ['640×640', '2.40', '51.5%']]]}
    assert not verified_detection_tables({}, text, comparison_columns=True)
    assert not verified_detection_tables({}, text.replace('2.19 49.7 68.0', '2.19 68.0 49.7'), comparison_columns=2)
    assert not verified_detection_tables({}, text.replace('AP(%)', 'AP'), comparison_columns=2)


def test_detection_fps_header_does_not_supply_an_unprinted_precision(monkeypatch):
    from core.pdf_detection_tables import verified_detection_tables

    caption = 'Table 6: Detection results on COCO 2017 test-dev. All models trained for 300 epochs.'
    header = 'Method Backbone Size FPS AP (%) AP50 AP75 APS APM APL'
    labels = 'Method Backbone Size FPS AP (%) AP 50 AP 75 AP S AP M AP L'
    rows = ['Detector-A RepNet 640 69.0 50.0 68.5 54.5 29.8 54.5 64.4',
            'Detector-B RepNet 640 57.8 51.2 69.6 55.7 31.2 56.1 66.1']
    numeric_x = [83, 183, 265, 292, 326, 363, 394, 424, 454, 484]
    drawn = [draw(caption, 50, 153), draw('(V100)', 293, 94)]
    for text, positions, y in [
        (labels, [83, 183, 264, 291, 319, 334, 361, 373, 392, 404, 423, 436, 452, 464, 484, 496], 89),
        (rows[0], numeric_x, 116), (rows[1], numeric_x, 129),
    ]:
        drawn.extend(draw(token, x, y) for token, x in zip(text.split(), positions, strict=True))
    monkeypatch.setattr('core.pdf_detection_tables.drawing_runs', lambda _: drawn)
    monkeypatch.setattr('core.pdf_detection_tables.horizontal_rules', lambda _: [(77, 518, y) for y in (98, 140)])
    text = '\n'.join([header, '(V100)', *rows, caption])
    result, = verified_detection_tables({}, text, comparison_columns=2)
    assert result['tableData'] == {'groups': [['COCO 2017 test-dev', ['Input size', 'FPS V100', 'AP (%)']]],
                                   'rows': [[2, 'Detector-A', ['640', '69.0', '50.0%']],
                                            [3, 'Detector-B', ['640', '57.8', '51.2%']]]}
    drawn[1]['tokens'][0]['x'] = 319
    assert not verified_detection_tables({}, text, comparison_columns=2)


def test_directional_pdf_headers_retain_original_rows_and_remain_searchable():
    from services.deep_research.local_sources import LocalTaskRetriever, _include_metric_tables

    table = {'number': '1', 'caption': 'Table 1: Measurements.',
             'tableData': {'groups': [['Data', ['FPS', 'PSNR']]],
                           'rows': [[2, 'Reference', ['10', '27']], [3, 'Ours', ['20', '26']]]},
             'metricDirections': ('↑', '↑')}
    material = {'contentHash': 'hash', 'versionId': 'version'}
    page = {'page': 1, 'text': '', 'verifiedTables': [table]}
    old, = LocalTaskRetriever._pdf_passages('paper', material, [page], record={})
    revised, = LocalTaskRetriever._pdf_passages('paper', material, [page],
        record={'comparisonBenchmarkSpeedScopeContractVersion': 7})
    assert old['tableData'] == table['tableData']
    assert revised['tableData']['groups'] == [['Data', ['FPS↑', 'PSNR↑']]]
    assert revised['tableData']['rows'] == old['tableData']['rows']
    assert _include_metric_tables([], [revised], 'PSNR', {'PSNR'}, 2, marked_headers=True) == [revised]


def test_split_resolution_groups_and_wider_caption_preserve_physical_column_identity(monkeypatch):
    labels = [['503', '×', '381', 'Resolution'], ['1006', '×', '762', 'Resolution']]
    columns = [170, 196, 222, 248, 280, 306, 332, 358]
    metrics = ['FPS', 'PSNR', 'SSIM', 'LPIPS'] * 2
    base_values = ['10', '20', '0.6', '0.4', '12', '21', '0.5', '0.5']
    own_values = ['18', '25', '0.7', '0.3', '16', '24', '0.6', '0.4']
    runs = [
        *[draw(token, x, 54) for tokens, start in zip(labels, (174, 284), strict=True)
          for token, x in zip(tokens, range(start, start + 48, 12), strict=True)],
        *[draw(metric, x, 61) for metric, x in zip(metrics, columns, strict=True)],
        draw('Base', 132, 69),
        *[draw(value, x, 69) for value, x in zip(base_values, columns, strict=True)],
        draw('Ours', 132, 76),
        *[draw(value, x, 76) for value, x in zip(own_values, columns, strict=True)],
        draw('Table 1.', 55, 94), draw('Resolution comparison.', 155, 94),
    ]
    monkeypatch.setattr('core.pdf_repeated_metric_tables.drawing_runs', lambda _: runs)
    monkeypatch.setattr('core.pdf_model_table.horizontal_rules', lambda _: [(130, 390, 45), (130, 390, 85)])
    text = ('Methods503×381Resolution 1006×762Resolution\n'
            'FPS↑ PSNR↑ SSIM↑ LPIPS↓ FPS↑ PSNR↑ SSIM↑ LPIPS↓\n'
            + 'Base ' + ' '.join(base_values) + '\nOurs ' + ' '.join(own_values)
            + '\nTable 1. Resolution comparison.')
    table, = verified_metric_tables({}, text)
    assert table['tableData']['groups'] == [
        ['503 × 381 Resolution', metrics[:4]], ['1006 × 762 Resolution', metrics[4:]]]
    assert table['tableData']['rows'][-1] == [3, 'Ours', own_values]
    assert not verified_metric_tables({}, text.replace('503×381', '503×999'))
    assert not verified_metric_tables({}, text.replace('Resolution comparison.', 'Unrelated caption.'))


def test_efficiency_table_keeps_only_complete_physically_bound_rows(monkeypatch):
    header = 'Method FPS Time GPU Mem PSNR↑ LPIPS↓ SSIM↑'
    caption = 'Table 3. Runtime measurements.'
    complete = 'Ours 300 3.5 min 2 GB 19.12 0.294 0.591'
    incomplete = '24 GB 19.71 0.322 0.603'
    runs = [
        *[draw(token, x, 80) for token, x in zip(
            ('Method', 'FPS', 'Time', 'GPU', 'Mem', 'PSNR', '↑', 'LPIPS', '↓', 'SSIM', '↑'),
            (55, 115, 143, 169, 184, 206, 222, 234, 251, 262, 277), strict=True)],
        *[draw(token, x, 94) for token, x in zip(
            ('24', 'GB', '19.71', '0.322', '0.603'), (174, 183, 208, 236, 264), strict=True)],
        *[draw(token, x, 105) for token, x in zip(
            complete.split(), (55, 116, 140, 150, 176, 181, 208, 236, 264), strict=True)],
        draw(caption, 52, 124),
    ]
    monkeypatch.setattr('core.pdf_repeated_metric_tables.drawing_runs', lambda _: runs)
    monkeypatch.setattr('core.pdf_model_table.horizontal_rules', lambda _: [(50, 285, 72), (50, 285, 110)])
    text = '\n'.join((header, incomplete, complete, caption))
    assert not verified_metric_tables({}, text)
    table, = verified_metric_tables({}, text, include_efficiency=True)
    assert table == {'number': '3', 'caption': caption, 'tableData': {
        'groups': [['', ['FPS', 'Time', 'GPU Mem', 'PSNR↑', 'LPIPS↓', 'SSIM↑']]],
        'rows': [[3, 'Ours', ['300', '3.5 min', '2 GB', '19.12', '0.294', '0.591']]],
    }}
    assert not verified_metric_tables({}, text.replace('300 3.5 min', '3.5 min 300'), include_efficiency=True)
    assert not verified_metric_tables({}, text.replace(caption, 'Table 3. Unrelated.'), include_efficiency=True)
    assert not verified_metric_tables({}, text.replace(complete, complete + '\n' + complete), include_efficiency=True)


def test_preceding_caption_with_mixed_arrows_requires_physical_row_and_column_matches(monkeypatch):
    runs = [draw('Table 1. Comparison.', 132, 34),
            draw('Dataset A', 185, 58), draw('Dataset B', 285, 58),
            draw('FPS', 170, 66), draw('SSIM', 220, 66), draw('FPS', 270, 66), draw('SSIM', 320, 66),
            draw('Base', 132, 74), draw('100', 170, 74), draw('0.8', 220, 74),
            draw('150', 270, 74), draw('0.7', 320, 74),
            draw('Ours', 132, 83), draw('200', 170, 83), draw('0.9', 220, 83),
            draw('230', 270, 83), draw('0.8', 320, 83)]
    monkeypatch.setattr('core.pdf_repeated_metric_tables.drawing_runs', lambda _: runs)
    monkeypatch.setattr('core.pdf_model_table.horizontal_rules', lambda _: [(130, 355, 69)])
    text = ('Table 1. Comparison.\nDataset Dataset A Dataset B\nMethod|Metric FPS 𝑆𝑆𝐼𝑀↑ FPS 𝑆𝑆𝐼𝑀↑\n'
            'Base 100 0.8 150 0.7\nOurs 200 0.9 230 0.8\nFigure 1 illustrates a scene.')
    assert not verified_metric_tables({}, text)
    table, = verified_metric_tables({}, text, include_preceding_captions=True)
    assert table['tableData'] == {
        'groups': [['Dataset A', ['FPS', 'SSIM']], ['Dataset B', ['FPS', 'SSIM']]],
        'rows': [[2, 'Base', ['100', '0.8', '150', '0.7']], [3, 'Ours', ['200', '0.9', '230', '0.8']]],
    }
    assert 'metricDirections' not in table
    assert not verified_metric_tables({}, text.replace('200 0.9', '0.9 200'), include_preceding_captions=True)
    assert not verified_metric_tables({}, text.replace('100 0.8', '100†0.8'), include_preceding_captions=True)


def test_multiple_markers_require_one_visible_baseline_twin_and_one_explicit_note():
    labels = ['Base', 'Base∗', 'Another∗', 'Ours']
    rows = [[index, label, [str(index)]] for index, label in enumerate(labels, 2)]
    table = {
        'evidenceId': 'table', 'location': {'tableColumnMappingUnverified': False},
        'quote': '\n'.join(f'Table row {n}: {label} | {values[0]}' for n, label, values in rows),
        'tableData': {'groups': [['Dataset', ['FPS']]], 'rows': rows},
    }
    note = {'evidenceId': 'note',
            'quote': 'We re-trained Base and Another using original code on our GPU, with results marked by ∗.'}
    owners = {'table': ('paper', 'v1'), 'note': ('paper', 'v1')}
    assert matched_protocols([table, note], owners) == {'table': {'rowNumber': 3, 'noteEvidenceId': 'note'}}
    assert not matched_protocols([{**table, 'location': {}}, note], owners)
    assert not matched_protocols([table, {**note, 'quote': note['quote'].replace('Base and ', '')}], owners)
    assert not matched_protocols([table, note], {**owners, 'note': ('paper', 'v2')})
