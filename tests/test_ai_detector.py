import unittest
import math
from types import SimpleNamespace
from unittest.mock import Mock, patch
from tools import check_ai_detector as detector
from tools.check_ai_detector import aggregate_scores, style_metrics, token_ranges


class DetectorTests(unittest.TestCase):
    def test_policy_peak_and_ratio(self):
        self.assertEqual(detector.review_decision(.3, [.05, .999], .5, .75, 1)['reasons'], ['peak_threshold'])
        self.assertEqual(detector.review_decision(.1, [.1], .5, .75, 0)['label'], 'within_policy')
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
        self.assertEqual(token_ranges(12, 5, 3), [(0,5),(3,8),(6,11),(9,12)])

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


if __name__ == '__main__':
    unittest.main()
