import unittest
import math
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch
from tools import check_ai_detector as detector
from tools.check_ai_detector import aggregate_scores, style_metrics, token_ranges


class DetectorTests(unittest.TestCase):
    def test_policy_peak_and_ratio(self):
        self.assertEqual(detector.review_decision(.3, [.05, .999], .5, .75, 1)['reasons'], ['peak_threshold'])
        self.assertEqual(detector.review_decision(.1, [.1], .5, .75, 0)['label'], 'threshold_not_exceeded')
        self.assertEqual(detector.review_decision(.3, [.6, .1], .5, .75, 0)['reasons'], ['window_ratio_limit'])

    def test_policy_boundaries(self):
        self.assertEqual(detector.review_decision(.5, [.75], .5, .75, 1)['reasons'], ['mean_threshold', 'peak_threshold'])
        self.assertFalse(detector.review_decision(.2, [.6, .1], .5, .75, .5)['requires_review'])
        with self.assertRaises(ValueError):
            detector.review_decision(.2, [.1], .5, float('nan'), 0)

    def test_overlapping_offsets(self):
        offsets = [(i, i+1) for i in range(6)]
        result = detector.window_offsets(offsets, offsets, 4, [(0,4),(2,6)])
        self.assertEqual([(r['markdown_start'],r['markdown_end']) for r in result], [(0,4),(2,6)])

    def test_loader_missing_dependency(self):
        detector.load_lemmatizer.cache_clear()
        try:
            with patch.dict('sys.modules', {'pymorphy3': None}):
                self.assertEqual(detector.load_lemmatizer()[1], 'dependency_missing')
        finally:
            detector.load_lemmatizer.cache_clear()

    def test_loader_initializes_once_and_handles_missing_dictionary(self):
        for error in (None, FileNotFoundError('Russian dictionary missing')):
            detector.load_lemmatizer.cache_clear()
            module = SimpleNamespace(MorphAnalyzer=Mock(side_effect=error))
            try:
                with patch.dict('sys.modules', {'pymorphy3': module}):
                    first = detector.load_lemmatizer()
                    self.assertIs(first, detector.load_lemmatizer())
                module.MorphAnalyzer.assert_called_once_with(lang='ru')
                self.assertEqual(first[1], 'initialization_error' if error else None)
            finally:
                detector.load_lemmatizer.cache_clear()

    def test_three_inflections(self):
        analyzer = Mock()
        analyzer.parse.return_value = [SimpleNamespace(normal_form='книга')]
        with patch.object(detector, 'load_lemmatizer', return_value=(analyzer, None, None)):
            self.assertAlmostEqual(style_metrics('Книга книги книг')['lexical_density'], 1/3)

    def test_sentence_std(self):
        result = style_metrics('Раз два. Раз два три четыре. Раз два три четыре пять шесть.')
        self.assertAlmostEqual(result['sentence_length_std'], math.sqrt(8/3))
        self.assertEqual(style_metrics('Раз два. Три четыре.')['sentence_length_std'], 0)
        self.assertEqual(style_metrics('Раз.')['sentence_length_std'], 0)
        self.assertIsNone(style_metrics('')['sentence_length_std'])

    def test_lemma_ttr_and_cache(self):
        analyzer = Mock()
        analyzer.parse.return_value = [SimpleNamespace(normal_form='книга')]
        with patch.object(detector, 'load_lemmatizer', return_value=(analyzer, None, None)):
            result = style_metrics('Книга книги книг КНИГА API api')
        self.assertAlmostEqual(result['lexical_density'], 2/6)
        self.assertEqual(result['lexical_density_details']['unique_lemmas'], 2)
        self.assertEqual(result['lexical_density_details']['non_russian_words'], 2)
        self.assertEqual(analyzer.parse.call_count, 3)

    def test_lexical_unavailable(self):
        for status in ('dependency_missing', 'initialization_error'):
            with self.subTest(status=status), patch.object(detector, 'load_lemmatizer', return_value=(None, status, 'test reason')):
                result = style_metrics('Книга книги книг')
            self.assertIsNone(result['lexical_density'])
            self.assertEqual(result['lexical_density_details']['status'], status)
            self.assertEqual(result['word_count'], 3)

    def test_lexical_analysis_error(self):
        analyzer = Mock()
        analyzer.parse.side_effect = ValueError('broken analysis')
        with patch.object(detector, 'load_lemmatizer', return_value=(analyzer, None, None)):
            result = style_metrics('Книга')
        self.assertIsNone(result['lexical_density'])
        self.assertEqual(result['lexical_density_details']['status'], 'analysis_error')

    def test_empty_lexical(self):
        result = style_metrics('')
        self.assertIsNone(result['lexical_density'])
        self.assertEqual(result['lexical_density_details']['status'], 'empty_text')

    def test_short_tail(self):
        result = aggregate_scores([0.2, 0.8], [(0, 510), (510, 529)], 529, 0.5)
        self.assertAlmostEqual(result['token_weighted_mean'], (510*.2+19*.8)/529)
        self.assertAlmostEqual(result['flagged_token_fraction'], 19/529)

    def test_overlap_counts_unique_tokens(self):
        result = aggregate_scores([0.8, 0.2], [(0, 4), (2, 6)], 6, .5)
        self.assertAlmostEqual(result['token_weighted_mean'], .5)
        self.assertAlmostEqual(result['flagged_token_fraction'], 4/6)

    def test_ranges_cover_tail(self):
        self.assertEqual(token_ranges(12, 5, 3), [(0,5),(3,8),(6,11),(7,12)])

    def test_no_isolated_short_tail(self):
        ranges = token_ranges(5212, 510, 510)
        self.assertEqual(ranges[-1], (4702, 5212))
        self.assertTrue(all(end-start == 510 for start, end in ranges))
        self.assertEqual(token_ranges(510, 510, 510), [(0, 510)])
        self.assertEqual(token_ranges(112, 510, 255), [(0, 112)])
        self.assertEqual(token_ranges(0, 510, 255), [])

    def test_ranges_are_unique_cover_all_tokens_and_respect_width(self):
        for count in (1, 4, 5, 6, 10, 11, 12, 24):
            for stride in (1, 3, 5):
                ranges = token_ranges(count, 5, stride)
                self.assertEqual(len(ranges), len(set(ranges)))
                self.assertEqual({i for start, end in ranges for i in range(start, end)}, set(range(count)))
                self.assertTrue(all(end-start == min(count, 5) for start, end in ranges))

    def test_configured_native_context_can_exceed_local_window(self):
        self.assertEqual(detector.configured_widths({'max_length': 512, 'read_length': 8192}), (510, 8190))
        self.assertEqual(detector.configured_widths({'max_length': 512}), (510, 510))
        with self.assertRaises(ValueError):
            detector.configured_widths({'max_length': 512, 'read_length': 256})

    def test_unstable_result_overrides_negative_main_verdict(self):
        negative = detector.review_decision(.01, [.01], .5, .75, 0)
        positive = detector.review_decision(.03, [.01, .99], .5, .75, 0)
        for first, second in ((negative, positive), (positive, negative)):
            result = detector.finalize_decision(first, second, .02)
            self.assertEqual(result['label'], 'unstable')
            self.assertTrue(result['requires_review'])
            self.assertIn('segmentation_decision_changed', result['reasons'])
        self.assertEqual(negative['reasons'], [])

    def test_score_shift_and_short_context_are_not_human_verdicts(self):
        negative = detector.review_decision(.01, [.01], .5, .75, 0)
        self.assertEqual(detector.finalize_decision(negative, negative, -.2)['label'], 'unstable')
        self.assertEqual(detector.finalize_decision(negative, negative, .01)['label'], 'threshold_not_exceeded')
        result = detector.finalize_decision(negative, insufficient_context=True)
        self.assertEqual(result['label'], 'insufficient_context')
        self.assertTrue(result['requires_review'])

    def test_comparison_keeps_disagreement_visible(self):
        negative = {'decision': detector.finalize_decision(detector.review_decision(.01, [.01], .5, .75, 0))}
        positive = {'decision': detector.finalize_decision(detector.review_decision(.9, [.9], .5, .75, 0))}
        self.assertFalse(detector.compare_decisions([negative, negative])['requires_review'])
        result = detector.compare_decisions([negative, positive])
        self.assertEqual(result['status'], 'disagreement')
        self.assertTrue(result['requires_review'])
        self.assertTrue(detector.compare_decisions([positive, positive])['requires_review'])

    def test_bibliography_heading_variants_and_offsets(self):
        for heading in ('# Список литературы', 'Список литературы', '## Список использованных источников',
                        '5. СПИСОК ИСПОЛЬЗОВАННОЙ ЛИТЕРАТУРЫ', 'Библиографический список',
                        '## Список использованных источников и литературы ##'):
            with self.subTest(heading=heading):
                document = 'Текст.\r\n\r\n' + heading + '\r\nИсточник.'
                raw, details = detector.split_body(document)
                self.assertEqual(raw, 'Текст.\r\n\r\n')
                self.assertEqual(document[details['start']:], heading + '\r\nИсточник.')
                body, origins = detector.prepare_body(document, [])
                self.assertEqual(body, 'Текст.')
                self.assertEqual(origins[-1], (5, 6))

    def test_bibliography_mention_toc_and_fenced_example_are_not_headings(self):
        for document in ('Нужен список литературы.', 'Список литературы .... 30',
                         '```markdown\n# Список литературы\n```\nОсновной текст.',
                         '> Список литературы\nЦитата.'):
            self.assertEqual(detector.split_body(document)[0], document)
            self.assertFalse(detector.split_body(document)[1]['found'])

    def test_stability_enabled_by_default_and_explicitly_disableable(self):
        parser = detector.argument_parser()
        self.assertTrue(parser.parse_args(['draft.md', '--output', 'report.json']).stability)
        self.assertFalse(parser.parse_args(['draft.md', '--output', 'report.json', '--no-stability']).stability)

    def test_main_comparison_preserves_independent_primary_result(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            draft = root / 'draft.txt'
            draft.write_text('Текст.', encoding='utf-8')
            model_dirs = [root / 'first', root / 'second']
            for model_dir in model_dirs:
                model_dir.mkdir()
                (model_dir / 'inference.json').write_text('{}', encoding='utf-8')
            args = detector.argument_parser().parse_args([
                str(draft), '--output', str(root / 'report.json'),
                '--model-dir', str(model_dirs[0]), '--compare-model-dir', str(model_dirs[1])])
            reports = []
            for model_dir, score in zip(model_dirs, (.01, .99)):
                decision = detector.finalize_decision(detector.review_decision(score, [score], .5, .75, 0))
                reports.append({'model': {'directory': str(model_dir)}, 'decision': decision, 'label': decision['label']})
            with patch.object(detector, 'analyze_document', side_effect=reports) as analyze:
                report = detector.run_analysis(args)
            self.assertEqual(analyze.call_count, 2)
            self.assertTrue(report['decision']['requires_review'])
            self.assertEqual(report['label'], 'model_disagreement')
            self.assertFalse(report['primary_decision']['requires_review'])
            self.assertEqual(report['comparison']['models'][0]['label'], 'requires_review')
            self.assertEqual(analyze.call_args_list[0].args[2], analyze.call_args_list[1].args[2])

    def test_invalid_policies_fail_before_model_loading(self):
        for extra in (['--stability-tolerance', 'nan'], ['--stability-tolerance', '0'],
                      ['--min-context-tokens', '0'], ['--overlap-ratio', '1']):
            args = detector.argument_parser().parse_args(['draft.txt', '--output', 'report.json', *extra])
            with patch.object(detector, 'analyze_document') as analyze, self.assertRaises(ValueError):
                detector.run_analysis(args)
            analyze.assert_not_called()

    def test_style_short_text(self):
        self.assertIsNone(style_metrics('Привет.')['mattr'])
        self.assertEqual(style_metrics('')['word_count'], 0)

    def test_invalid_ranges(self):
        with self.assertRaises(ValueError):
            token_ranges(12, 0, 1)

    def test_nonfinite_score_rejected(self):
        with self.assertRaises(ValueError):
            aggregate_scores([float('nan')], [(0, 1)], 1, .5)

    def test_mattr_and_repetition(self):
        result = style_metrics(' '.join(['один'] * 50))
        self.assertAlmostEqual(result['mattr'], 1/50)
        self.assertEqual(result['repeated_ngrams']['3']['candidates'][0]['count'], 48)

    def test_partial_coverage_uses_evaluated_denominator(self):
        result = aggregate_scores([.8], [(1, 3)], 5, .5)
        self.assertEqual(result['evaluated_tokens'], 2)
        self.assertEqual(result['flagged_token_fraction'], 1)

    def test_internal_markers_are_normalized_with_offsets(self):
        from collections import Counter
        counts = Counter(s_markers=0, r_markers=0, needs_evidence=0)
        document = 'Гарантия [S003]; [S001, с. 5]. Код [S008]; [R001]. Ещё [S001] [NEEDS_EVIDENCE:C-1].'
        body, origins = detector.prepare_body(document, detector.marker_rules(counts))
        self.assertEqual(body, 'Гарантия [1]; [2, с. 5]. Код [3]. Ещё [2].')
        self.assertEqual(dict(counts), {'s_markers': 4, 'r_markers': 1, 'needs_evidence': 1})
        start = body.index('[2, с. 5]')
        self.assertEqual(origins[start][0], document.index('[S001, с. 5]'))

    def test_marker_normalization_is_on_by_default(self):
        parser = detector.argument_parser()
        args = parser.parse_args(['draft.md', '--output', 'report.json'])
        self.assertTrue(args.normalize_markers and args.paragraph_scores and args.structural)
        self.assertFalse(parser.parse_args(['draft.md', '--output', 'r.json', '--no-normalize-markers']).normalize_markers)

    def test_paragraph_ranges_include_previous_block_as_context(self):
        document = '# Раздел\n\nПервый абзац.\n\nВторой абзац.'
        blocks = detector.markdown_blocks(document)
        second = document.index('Второй')
        positions = [document.index('Первый'), document.index('абзац.'), second, second + 7]
        targets = detector.paragraph_ranges(blocks, positions, width=3)
        self.assertEqual([t['ranges'] for t in targets], [[(0, 2)], [(1, 4)]])
        self.assertEqual(targets[1]['context_block_index'], targets[0]['block']['index'])
        long_targets = detector.paragraph_ranges(blocks, positions, width=1)
        self.assertEqual(long_targets[1]['ranges'], [(2, 3), (3, 4)])

    def test_paragraph_ranking_prefers_agreement_with_structure(self):
        reports = [{'model': {'name': name}, 'paragraph_scores': [
            {'markdown_start': 0, 'section': 'A', 'score': first},
            {'markdown_start': 50, 'section': 'B', 'score': second},
            {'markdown_start': 90, 'section': 'C', 'score': .1}]}
            for name, first, second in (('mini-frida', .9, .99), ('modernbert', .8, .2))]
        structural = {'paragraphs': [{'markdown_start': 0, 'section': 'A', 'codes': ['GERUND_TAIL']},
                                     {'markdown_start': 50, 'section': 'B', 'codes': []},
                                     {'markdown_start': 90, 'section': 'C', 'codes': ['INTENSIFIER']}]}
        ranking = detector.paragraph_ranking(reports, structural, .75)['paragraphs']
        self.assertEqual([(item['markdown_start'], item['tier']) for item in ranking], [(0, 'A'), (50, 'C'), (90, 'C')])
        self.assertEqual(ranking[1]['models_at_or_above_high_threshold'], ['mini-frida'])


if __name__ == '__main__':
    unittest.main()
