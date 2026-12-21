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

    def test_comma_a_ne_counts_as_contrast(self):
        report = structural_report('Система поддерживает поиск решения, а не выдаёт готовый ответ.',
                                   use_default_analyzer=False)
        self.assertEqual(report['budgets']['contrast_frame']['count'], 1)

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
        hooks = [f for f in report['findings'] if f['code'] == 'HOOK_PIVOT']
        self.assertEqual(len(hooks), 4)
        self.assertEqual([f['over_budget'] for f in hooks], [False, False, True, True])
        self.assertTrue(all(f['pivot_to_generalization'] for f in hooks))

    def test_scenario_without_pivot_counts_only_budget(self):
        sections = ''.join(f'## {n}\n\nЕсли менеджер меняет заявку, сервер её проверяет. '
                           f'Статья 368 ГК РФ задаёт форму.\n\n' for n in range(1, 5))
        hooks = [f for f in structural_report(sections, use_default_analyzer=False)['findings']
                 if f['code'] == 'HOOK_PIVOT']
        self.assertEqual(len(hooks), 2)

    def test_opening_types_use_plan_vocabulary(self):
        cases = {
            'Согласно ст. 368 ГК РФ гарантия выдаётся банком.': ('normative_fact', 'high'),
            'Банковской гарантией называется обязательство гаранта.': ('definition_or_quote', 'high'),
            'Анализ ограничен заявками одного банка за полгода.': ('data_limitation', 'high'),
            'В таблице 2 собраны статусы заявки.': ('table_or_figure', 'high'),
            'Класс `BankRequest` хранит обращения.': ('code_or_config', 'high'),
            'Среднее время обработки составило 140 мс при десяти клиентах.': ('measured_result', 'high'),
            'Можно ли проверять заявку на клиенте?': ('scenario', 'high'),
            'В 2021 году рынок вырос.': ('normative_fact', 'low'),
            'Сервер хранит заявки в базе.': ('unclassified', None),
        }
        for sentence, expected in cases.items():
            with self.subTest(sentence=sentence):
                report = structural_report(f'## Раздел\n\n{sentence} Второе предложение раздела.',
                                           use_default_analyzer=False)
                opening = report['section_openings'][0]
                self.assertEqual((opening['type'], opening['confidence']), expected)

    def test_planned_opening_mismatch_is_advisory(self):
        document = ('## 1.1 Понятие\n\nСогласно ст. 368 ГК РФ гарантия выдаётся банком. Текст.\n\n'
                    '## 1.2 Виды\n\nСервер хранит заявки в базе. Текст.')
        split = document.index('## 1.2')
        planned = [{'section_id': '01_01', 'opening': 'definition_or_quote', 'markdown_start': 0, 'markdown_end': split},
                   {'section_id': '01_02', 'opening': 'measured_result', 'markdown_start': split,
                    'markdown_end': len(document)}]
        report = structural_report(document, use_default_analyzer=False, planned_openings=planned)
        self.assertEqual([c['status'] for c in report['opening_check']], ['mismatch', 'not_verified'])
        mismatch = next(f for f in report['findings'] if f['code'] == 'OPENING_MISMATCH')
        self.assertFalse(mismatch['ranking'])
        paragraph = report['paragraphs'][mismatch['paragraph_index']]
        self.assertNotIn('OPENING_MISMATCH', paragraph['codes'])
        self.assertIn('OPENING_MISMATCH', paragraph['advisory_codes'])

    def test_opening_candidates_allow_mixed_markers(self):
        document = '## 1.1\n\nСогласно ст. 368 ГК РФ банковская гарантия — это обязательство гаранта. Текст.'
        planned = [{'section_id': '01_01', 'opening': 'definition_or_quote', 'markdown_start': 0,
                    'markdown_end': len(document)}]
        report = structural_report(document, use_default_analyzer=False, planned_openings=planned)
        self.assertEqual(report['section_openings'][0]['type'], 'normative_fact')
        self.assertEqual(report['opening_check'][0]['status'], 'match')

    def test_single_camel_case_name_is_not_code_opening(self):
        report = structural_report('## Раздел\n\nСервис GitHub хранит репозитории проекта. Текст.\n\n'
                                   '## Другой\n\nЗаписи хранит модуль. Поле `status` меняется позже.',
                                   use_default_analyzer=False)
        self.assertEqual([o['type'] for o in report['section_openings']], ['unclassified', 'unclassified'])

    def test_originals_keep_source_markers(self):
        document = 'Гарантия выдаётся банком [S001, с. 5] и учитывается в отчёте [R001]. Задача T01 решена.'
        export = structural_report(document, use_default_analyzer=False)
        originals = structural_report(document, use_default_analyzer=False, id_policy='originals')
        leak = lambda report: [f['counts'] for f in report['findings'] if f['code'] == 'INTERNAL_ID_LEAK']
        self.assertEqual(leak(export), [{'s_markers': 1, 'r_markers': 1, 'task_codes': 1}])
        self.assertEqual(leak(originals), [{'task_codes': 1}])
        self.assertEqual(originals['internal_ids'], export['internal_ids'])

    def test_requirement_codes_leak_in_originals(self):
        document = ('Требование FR-3 задаёт учёт заявок [S001].\n\n'
                    '| № | Требование |\n|---|---|\n| NFR-2 | Время ответа |\n\nПоле `FR-1` описано в коде.')
        report = structural_report(document, use_default_analyzer=False, id_policy='originals')
        leaks = [f['counts'] for f in report['findings'] if f['code'] == 'INTERNAL_ID_LEAK']
        self.assertEqual(leaks, [{'requirement_codes': 1}, {'requirement_codes': 1}])
        self.assertEqual(report['internal_ids']['requirement_codes'], 2)

    def test_project_meta_leak(self):
        document = ('Правила описаны в `CLAUDE.md` проекта.\n\n'
                    'Использована версия (коммит) 2316482 из C:\\Dev\\garant-flow и /home/user/app.\n\n'
                    'Документация доступна по адресу https://fastapi.tiangolo.com/c/docs/ и в файле README.md.')
        report = structural_report(document, use_default_analyzer=False)
        meta = [f['counts'] for f in report['findings'] if f['code'] == 'PROJECT_META_LEAK']
        self.assertEqual(meta, [{'agent_instruction_files': 1}, {'commit_refs': 1, 'local_paths': 2}])
        self.assertEqual(report['project_meta'], {'agent_instruction_files': 1, 'commit_refs': 1, 'local_paths': 2})
        self.assertTrue(all(not f['ranking'] for f in report['findings'] if f['code'] == 'PROJECT_META_LEAK'))

    def test_misplaced_table_citations(self):
        document = ('Таблица 1 - Хронология изменений [S001; S002]\n\n'
                    '| Дата | Событие [S003] | Основание |\n|---|---|---|\n'
                    '| 2021 | Понятие заменено | [S001, ст. 45] |\n| 2022 | Реестр расширен | [S002] |\n\n'
                    'Таблица 2 - Технологии\n\n'
                    '| Задача | Технология | Ссылки |\n|---|---|---|\n| API | FastAPI | [4]; [5] |\n\n'
                    'Сравнение составлено по описаниям продуктов [S004] (таблица 3).\n\n'
                    'Таблица 3 - Аналоги\n\n'
                    '| Функция | Продукт |\n|---|---|\n| Учёт | есть [S004] |\n| Отчёт \\| выгрузка | нет |')
        report = structural_report(document, use_default_analyzer=False)
        found = [f['pattern'] for f in report['findings'] if f['code'] == 'TABLE_CITATION']
        self.assertEqual(found, ['caption', 'header', 'source_column', 'source_column'])
        self.assertTrue(all(not f['ranking'] for f in report['findings'] if f['code'] == 'TABLE_CITATION'))

    def test_weak_modals_over_budget(self):
        filler = ' '.join(['текст'] * 30)
        document = (f'Можно предположить, что {filler}. По-видимому, {filler}.\n\n'
                    + ' '.join(['слово'] * 320) + '. Не исключено, что это так.')
        found = [f for f in structural_report(document, use_default_analyzer=False)['findings']
                 if f['code'] == 'EXCESSIVE_NEUTRALITY']
        self.assertEqual([f['excerpt'] for f in found], ['По-видимому'])

    def test_conclusion_closers_are_document_candidate(self):
        paragraph = 'Сервер проверяет заявку по правилам. Таким образом, заявка остаётся корректной.'
        report = structural_report('\n\n'.join([paragraph] * 3 + ['Сервер хранит заявки. Клиент их читает.']),
                                   use_default_analyzer=False)
        found = [f for f in report['findings'] if f['code'] == 'TEMPLATE_CONCLUSION']
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0]['requires_confirmation'])
        self.assertEqual(found[0]['paragraph_indices'], [0, 1, 2])
        self.assertIsNone(found[0]['paragraph_index'])
        self.assertEqual(report['budgets']['conclusion_closer']['count'], 3)

    def test_repeated_phrases_and_templates(self):
        paragraphs = [f'Модуль {name} обрабатывает входящие заявки банка быстро. Важно отметить роль модуля.'
                      for name in ('учёта', 'отчётов', 'расчётов')]
        paragraphs.append('С одной стороны, сервер надёжен. С другой стороны, он дорог.')
        report = structural_report('\n\n'.join(paragraphs), use_default_analyzer=False)
        repeated = [f for f in report['findings'] if f['code'] == 'REPEATED_PHRASE']
        texts = [f['excerpt'] for f in repeated if f['scope'] == 'document']
        self.assertIn('обрабатывает входящие заявки банка быстро', texts)
        self.assertEqual(codes(report)['TEMPLATE_PHRASE'], 2)
        self.assertNotIn('входящие заявки банка', texts)
        self.assertEqual([f['pattern'] for f in repeated if f['scope'] == 'paragraph'], ['balance_pair'])
        self.assertGreater(report['repeated_phrases']['candidate_occurrence_share'], 0)


    def test_announcements_are_template_intro(self):
        document = ('В данном разделе мы рассмотрим виды гарантий. Целью данной работы является рассмотрение '
                    'роли гарантий. Целью работы является разработка модуля учёта заявок.')
        found = [f['phrase'].lower() for f in structural_report(document, use_default_analyzer=False)['findings']
                 if f['code'] == 'TEMPLATE_INTRO']
        self.assertEqual(found, ['в данном разделе мы рассмотрим', 'целью данной работы является рассмотрение'])

    def test_varied_cliches_over_budget(self):
        document = ('Следует отметить, что сервер хранит заявки. Нельзя не отметить роль клиента. '
                    'Подводя итог, модуль работает.\n\n' + ' '.join(['слово'] * 520) + '. Как известно, всё просто.')
        found = [f['excerpt'] for f in structural_report(document, use_default_analyzer=False)['findings']
                 if f['code'] == 'TEMPLATE_PHRASE']
        self.assertEqual(found, ['Нельзя не отметить', 'Подводя итог'])

    def test_parenthetical_modals_and_false_balance(self):
        document = ('Это, по всей видимости, влияет на учёт. Всё, вероятно, зависит от банка. '
                    'Сделать это возможно, если банк согласен.\n\n'
                    'Одни считают модуль полезным. Другие считают его лишним. Истина, видимо, где-то посередине.')
        report = structural_report(document, use_default_analyzer=False)
        neutral = [f for f in report['findings'] if f['code'] == 'EXCESSIVE_NEUTRALITY']
        self.assertEqual(report['budgets']['weak_modal']['count'], 3)
        self.assertEqual([f.get('pattern') for f in neutral], ['false_balance', None, None])

    def test_specificity_candidate(self):
        vague = ' '.join(['Обучение становится более гибким и удобным для каждого обучающегося.'] * 40)
        concrete = ('По данным [S001, с. 4] в 2023 году сервис Moodle обслуживал 140 тыс. студентов ДГТУ, '
                    'а «индивидуальная траектория» закреплена приказом № 12. ') * 3
        vague_report = structural_report(vague, use_default_analyzer=False)
        concrete_report = structural_report(concrete + vague[:400], use_default_analyzer=False)
        found = [f for f in vague_report['findings'] if f['code'] == 'LOW_CONTEXT_SPECIFICITY']
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0]['requires_confirmation'])
        self.assertEqual(vague_report['specificity']['anchors'], 0)
        self.assertNotIn('LOW_CONTEXT_SPECIFICITY', codes(concrete_report))
        self.assertGreater(concrete_report['specificity']['citations'], 0)


class CommandLineTests(unittest.TestCase):
    def test_thesis_root_reads_outline_order(self):
        import json
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'plan' / 'sections').mkdir(parents=True)
            (root / 'chapters').mkdir()
            (root / 'plan' / 'outline.md').write_text('order: 01_02, 01_01\n', encoding='utf-8')
            for section_id, opening, text in (
                    ('01_01', 'normative_fact', '## 1.1 Норма\n\nСогласно ст. 368 ГК РФ гарантия выдаётся банком.\n'),
                    ('01_02', 'normative_fact', '## 1.2 Виды\n\nВ таблице 2 собраны виды гарантий.\n')):
                (root / 'plan' / 'sections' / f'{section_id}.md').write_text(
                    f'id: {section_id}\ntext_path: chapters/{section_id}.md\nopening: {opening}\n', encoding='utf-8')
                (root / 'chapters' / f'{section_id}.md').write_text(text, encoding='utf-8')
            output = root / 'structural.json'
            tool = Path(__file__).resolve().parents[1] / 'tools' / 'structural_style.py'
            subprocess.run([sys.executable, '-X', 'utf8', str(tool), '--thesis-root', str(root),
                            '--output', str(output)], check=True)
            report = json.loads(output.read_text(encoding='utf-8'))
        self.assertEqual([s['section_id'] for s in report['sources']], ['01_02', '01_01'])
        self.assertEqual([c['status'] for c in report['opening_check']], ['mismatch', 'match'])
        self.assertEqual(report['schema_version'], 2)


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
