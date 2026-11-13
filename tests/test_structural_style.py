import unittest
from collections import Counter

from tools.structural_style import (clean_prose, load_morph, markdown_blocks, split_sentences,
                                    structural_report)


def codes(report):
    return Counter(finding['code'] for finding in report['findings'])


class BlockTests(unittest.TestCase):
    def test_only_prose_blocks_are_measured(self):
        document = ('# Глава\n\nПервый абзац прозы. Второе предложение.\n\n'
                    '| A | B |\n|---|---|\n| ячейка | ячейка |\n\n'
                    '- пункт списка\n  продолжение\n\n```python\nx = 1\n```\n\n'
                    'Таблица 1 - Подпись\n\n> Цитата.\n\nПоследний абзац.')
        kinds = [block['kind'] for block in markdown_blocks(document)]
        self.assertEqual(kinds, ['heading', 'prose', 'table', 'list', 'code', 'caption', 'quote', 'prose'])
        report = structural_report(document, use_default_analyzer=False)
        self.assertEqual(report['paragraph_count'], 2)
        self.assertEqual(report['sentence_count'], 3)

    def test_offsets_and_sections(self):
        document = '# Введение\n\nТекст.\n\n## 1.1 Раздел\n\nДругой текст.'
        prose = [b for b in markdown_blocks(document) if b['kind'] == 'prose']
        self.assertEqual(document[prose[1]['start']:prose[1]['end']], 'Другой текст.')
        self.assertEqual((prose[0]['section'], prose[1]['section']), ('Введение', '1.1 Раздел'))
        self.assertEqual(prose[1]['chapter'], 'Введение')


class SentenceTests(unittest.TestCase):
    def test_abbreviations_initials_and_markers(self):
        text = clean_prose('По оценке В. В. Зайцева в ст. 368 ГК РФ закреплено понятие [S001, с. 5]. '
                           'Код `Application` хранит заявки [R001]; [S003]. Т. е. всё.')
        self.assertNotIn('S001', text)
        self.assertNotIn('`', text)
        sentences = split_sentences(text)
        self.assertEqual(len(sentences), 3)
        self.assertTrue(sentences[0].startswith('По оценке В. В. Зайцева'))


class FindingTests(unittest.TestCase):
    def test_parallel_series_and_internal_ids(self):
        document = ('Вопрос RQ01 определяет правила. Вопрос RQ02 касается видов. '
                    'Вопрос RQ03 отделяет учёт. Глава решает задачи T01–T03 [S001].')
        report = structural_report(document, use_default_analyzer=False)
        found = codes(report)
        self.assertEqual(found['PARALLEL_SERIES'], 1)
        self.assertEqual(found['INTERNAL_ID_LEAK'], 1)
        self.assertEqual(report['internal_ids'], {'rq_codes': 3, 'task_codes': 1, 's_markers': 1})

    def test_code_spans_are_not_leaks(self):
        report = structural_report('Поле `T01` описано в коде.\n\n```\nRQ01\n```', use_default_analyzer=False)
        self.assertEqual(report['internal_ids'], {})

    def test_punchline_closer_skips_table_reference(self):
        long = ' '.join(['слово'] * 22)
        document = (f'Первое {long}. Второе {long}. На этом достоинства заканчиваются.\n\n'
                    f'Первое {long}. Второе {long}. Перечень собран в таблице 1.')
        report = structural_report(document, use_default_analyzer=False)
        closers = [f for f in report['findings'] if f['code'] == 'PUNCHLINE_CLOSER']
        self.assertEqual([f['excerpt'] for f in closers], ['На этом достоинства заканчиваются.'])

    def test_contrast_and_intensifier_budgets(self):
        filler = ' '.join(['текст'] * 20)
        document = (f'Сервер проверяет не форму, а команду {filler}. Именно {filler}. '
                    f'Клиент хранит данные, тогда как сервер их проверяет {filler}. Прежде всего {filler}.')
        found = codes(structural_report(document, use_default_analyzer=False))
        self.assertEqual(found['CONTRAST_FRAME'], 1)
        self.assertEqual(found['INTENSIFIER'], 1)

    def test_code_enumeration_and_meta_assurance(self):
        document = ('Агрегат хранит обращения (BankRequest), гарантии (Guarantee) и историю '
                    '(ApplicationStatusChange). Это правило мы проверили по коду репозитория.')
        found = codes(structural_report(document, use_default_analyzer=False))
        self.assertEqual(found['EXHAUSTIVE_ENUMERATION'], 1)
        self.assertEqual(found['META_ASSURANCE'], 1)

    def test_scenario_openings_over_budget(self):
        sections = ''.join(f'## {n}\n\nЕсли менеджер меняет заявку, сервер её проверяет. Это общий случай.\n\n'
                           for n in range(1, 5))
        report = structural_report(sections, use_default_analyzer=False)
        self.assertEqual(report['opening_types'], {'scenario': 4})
        self.assertEqual(codes(report)['HOOK_PIVOT'], 2)


@unittest.skipIf(load_morph()[0] is None, 'pymorphy3 is not installed')
class MorphologyTests(unittest.TestCase):
    def test_gerund_tail(self):
        document = ('Сервер ведёт заявки и обращения в банки, управляя переходами между состояниями. '
                    'Опираясь на требования, мы выбрали монолит для учёта.')
        report = structural_report(document)
        tails = [f['excerpt'] for f in report['findings'] if f['code'] == 'GERUND_TAIL']
        self.assertEqual(tails, ['управляя переходами между состояниями.'])
        self.assertIsNotNone(report['syntax']['adjacent_same_start_scheme_ratio'])


if __name__ == '__main__':
    unittest.main()
