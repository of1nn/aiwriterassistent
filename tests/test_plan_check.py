import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from tools.plan_check import check_context, check_manifest, check_plan, list_status, load_plan, parse_fields


def card(section_id, opening=None, mode=None, parent=None, budget=None, prerequisites=None, title=None):
    lines = [f'# {title or "Раздел " + section_id}', '', f'id: {section_id}']
    if parent:
        lines.append(f'parent_id: {parent}')
    lines += [f'text_path: chapters/{section_id}.md', f'context_path: chapters/{section_id}_context.md',
              f'summary_path: chapters/{section_id}_summary.md', 'goal: цель', 'acceptance: критерий']
    if opening:
        lines.append(f'opening: `{opening}`')
    if mode:
        lines.append(f'**rhetorical_mode**: {mode}')
    if budget:
        lines.append(f'word_budget: {budget} слов')
    if prerequisites:
        lines.append(f'prerequisite_ids: {prerequisites}')
    return '\n'.join(lines) + '\n'


class Project:
    def __init__(self, outline, cards, files=None):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        (self.root / 'plan' / 'sections').mkdir(parents=True)
        (self.root / 'chapters').mkdir()
        (self.root / 'plan' / 'outline.md').write_text(outline, encoding='utf-8')
        for section_id, text in cards.items():
            (self.root / 'plan' / 'sections' / f'{section_id}.md').write_text(text, encoding='utf-8')
        for path, text in (files or {}).items():
            (self.root / path).write_text(text, encoding='utf-8')

    def __enter__(self):
        return self.root

    def __exit__(self, *exc):
        self.directory.cleanup()


def codes(issues):
    return Counter(item['code'] for item in issues)


OUTLINE = '''# План
order:
- 01: Глава 1
  - 01_01
  - 01_02
  - 01_03
opening_summary: normative_fact 1, definition_or_quote 1, table_or_figure 1
'''


class ParseTests(unittest.TestCase):
    def test_field_forms(self):
        fields = parse_fields('---\nopening: scenario\n---\n| rhetorical_mode | contrast |\n'
                              '## already_said\n\n- 01_01: пример с банком\n- 01_02: антитеза\n\nТекст.\n')
        self.assertEqual(fields['opening']['value'], 'scenario')
        self.assertEqual(fields['rhetorical_mode']['value'], 'contrast')
        self.assertEqual(len(fields['already_said']['items']), 2)

    def test_list_status(self):
        status = lambda text: list_status(parse_fields(text), 'already_said')
        self.assertEqual(status('other: 1\n'), 'missing')
        self.assertEqual(status('already_said:\n'), 'empty_without_reason')
        self.assertEqual(status('already_said: []\n'), 'empty_without_reason')
        self.assertEqual(status('already_said: [] — первый раздел работы\n'), 'empty_with_reason')
        self.assertEqual(status('already_said: пусто (первый раздел работы)\n'), 'empty_with_reason')
        self.assertEqual(status('already_said:\n- Нет единого определения гарантии (01_02)\n'), 'filled')


class PlanTests(unittest.TestCase):
    def test_valid_plan_passes(self):
        cards = {'01': card('01', title='Глава 1'),
                 '01_01': card('01_01', 'normative_fact', 'review', '01', 900),
                 '01_02': card('01_02', 'definition_or_quote', 'contrast', '01', 1400, '01_01'),
                 '01_03': card('01_03', 'table_or_figure', 'review', '01', 700)}
        with Project(OUTLINE, cards) as root:
            plan = load_plan(root)
            self.assertEqual(plan['order'], ['01', '01_01', '01_02', '01_03'])
            issues, _, _ = check_plan(plan)
            self.assertEqual([i for i in issues if i['severity'] == 'error'], [])
            self.assertNotIn('EQUAL_BUDGETS', codes(issues))

    def test_rule_violations(self):
        outline = OUTLINE + '''anchor_scenarios:
- Банк отклоняет гарантию: 01_01, 01_02, 01_03
- Поставщик просрочил поставку: 01_02
'''
        cards = {'01': card('01', title='Глава 1'),
                 '01_01': card('01_01', 'scenario', 'review', '01', 1000, '01_02'),
                 '01_02': card('01_02', 'scenario', 'review', '01', 1000, '01_01'),
                 '01_03': card('01_03', 'scenario', 'other', '01', 1000)}
        with Project(outline, cards) as root:
            issues, anchors, _ = check_plan(load_plan(root))
        found = codes(issues)
        self.assertEqual(found['SCENARIO_BUDGET'], 1)
        self.assertEqual(found['NEIGHBOUR_OPENING'], 2)
        self.assertEqual(found['NEIGHBOUR_MODE'], 1)
        self.assertEqual(found['ANCHOR_OVERUSE'], 1)
        self.assertEqual(found['ANCHOR_PER_CHAPTER'], 1)
        self.assertEqual(found['EQUAL_BUDGETS'], 1)
        self.assertEqual(found['PREREQUISITE_CYCLE'], 1)
        self.assertEqual(anchors[0]['sections'], ['01_01', '01_02', '01_03'])

    def test_legacy_cards_and_inferred_order(self):
        outline = '# План\n\n1. 01_02 — второй\n2. 01_01 — первый\n'
        cards = {'01_01': card('01_01'), '01_02': card('01_02', 'magic')}
        with Project(outline, cards) as root:
            plan = load_plan(root)
            issues, _, _ = check_plan(plan)
        self.assertEqual(plan['order'], ['01_02', '01_01'])
        found = codes(issues)
        self.assertEqual(found['INVALID_OPENING'], 1)
        self.assertGreaterEqual(found['LEGACY_CARD'], 2)
        self.assertEqual(found['ORDER_INFERRED'], 1)

    def test_heading_mismatch_and_manifest(self):
        cards = {'01_01': card('01_01', 'normative_fact', 'review', title='Понятие гарантии'),
                 '01_02': card('01_02', 'definition_or_quote', 'contrast', title='Виды гарантий')}
        files = {'chapters/01_01.md': '## 1.1 Понятие гарантии\n\nТекст.\n',
                 'chapters/01_02.md': '## 1.2 Что-то другое\n\nТекст.\n'}
        with Project('order: 01_01, 01_02\n', cards, files) as root:
            plan = load_plan(root)
            issues, _, drafted = check_plan(plan)
            manifest = root / 'manifest.json'
            manifest.write_text(json.dumps(['chapters/01_02.md', 'chapters/01_01.md',
                                            {'path': 'literature/bibliography.md', 'body': False}]), encoding='utf-8')
            manifest_issues = check_manifest(plan, manifest)
        self.assertEqual(drafted, ['01_01', '01_02'])
        self.assertEqual(codes(issues)['HEADING_MISMATCH'], 1)
        self.assertEqual(codes(manifest_issues), Counter({'MANIFEST_ORDER': 1}))


class StructureTests(unittest.TestCase):
    def test_container_cards_are_not_section_texts(self):
        chapter = '# Глава 1\n\nid: 01\ntext_path: chapters/chapter.md\n'
        cards = {'01': chapter, '01_01': card('01_01', 'normative_fact', 'review', '01'),
                 '01_02': card('01_02', 'definition_or_quote', 'contrast', '01'),
                 '02': '# Глава 2\n\nid: 02\n'}
        files = {'chapters/chapter.md': '# Глава 1\n\nСобранный текст.\n',
                 'chapters/01_01.md': '# Раздел 01_01\n\nТекст.\n', 'chapters/01_02.md': '# Раздел 01_02\n\nТекст.\n'}
        cards['02_01'] = card('02_01', 'table_or_figure', 'review', '02')
        with Project('order: 01, 01_01, 01_02, 02, 02_01\n', cards, files) as root:
            plan = load_plan(root)
            issues, _, drafted = check_plan(plan)
            from tools.plan_check import ordered_texts
            texts = [section_id for section_id, _, _ in ordered_texts(plan)]
        self.assertEqual(texts, ['01_01', '01_02'])
        self.assertEqual(drafted, ['01_01', '01_02'])
        self.assertNotIn('02', [i['section_id'] for i in issues if i['code'] == 'MISSING_FIELD'
                                and i['severity'] == 'error'])

    def test_rhetorical_mode_compares_whole_value(self):
        cards = {'01_01': card('01_01', 'normative_fact', 'comparison of guarantees'),
                 '01_02': card('01_02', 'definition_or_quote', 'comparison with contracts')}
        with Project('order: 01_01, 01_02\n', cards) as root:
            issues, _, _ = check_plan(load_plan(root))
        self.assertNotIn('NEIGHBOUR_MODE', codes(issues))

    def test_manifest_accepts_derived_copies(self):
        cards = {'01_01': card('01_01', 'normative_fact', 'review'),
                 '01_02': card('01_02', 'definition_or_quote', 'contrast')}
        files = {'chapters/01_01.md': '# Раздел 01_01\n\nТекст.\n', 'chapters/01_02.md': '# Раздел 01_02\n\nТекст.\n'}
        with Project('order: 01_01, 01_02\n', cards, files) as root:
            plan = load_plan(root)
            manifest = root / 'manifest.json'
            manifest.write_text(json.dumps(['state/runs/run-1/derived/chapters/01_01.md',
                                            'state/runs/run-1/derived/chapters/01_02.md',
                                            {'path': 'literature/bibliography.md', 'body': False}]), encoding='utf-8')
            self.assertEqual(check_manifest(plan, manifest), [])
            manifest.write_text(json.dumps(['state/runs/run-1/derived/chapters/01_02.md']), encoding='utf-8')
            self.assertEqual(codes(check_manifest(plan, manifest)), Counter({'MANIFEST_MISSING': 1}))

    def test_context_only_ignores_plan_errors(self):
        from tools.plan_check import main
        cards = {'01_01': card('01_01', 'magic', 'review')}
        files = {'chapters/01_01_context.md': 'already_said: [] — первый раздел работы\n'
                                              'forbidden_restatements: [] — первый раздел работы\n'}
        with Project('order: 01_01\n', cards, files) as root:
            output = root / 'report.json'
            self.assertEqual(main([str(root), '--context', '01_01', '--output', str(output)]), 1)
            self.assertEqual(main([str(root), '--context', '01_01', '--context-only', '--output', str(output)]), 0)
            report = json.loads(output.read_text(encoding='utf-8'))
        self.assertEqual(report['contexts']['01_01']['status'], 'complete')


class ContextTests(unittest.TestCase):
    def test_context_completeness(self):
        cards = {'01_01': card('01_01', 'normative_fact', 'review'),
                 '01_02': card('01_02', 'definition_or_quote', 'contrast')}
        files = {'chapters/01_01_context.md': 'opening: normative_fact\nalready_said: [] — первый раздел работы\n'
                                              'forbidden_restatements: нет — первый раздел работы\nsource_quotes:\n- [S001, с. 5] «цитата»\n',
                 'chapters/01_02_context.md': 'opening: scenario\nalready_said:\n- 01_01: норма ст. 368\n'}
        with Project('order: 01_01, 01_02\n', cards, files) as root:
            plan = load_plan(root)
            first, second = check_context(plan, '01_01'), check_context(plan, '01_02')
        self.assertEqual(first['status'], 'complete')
        self.assertEqual(second['status'], 'incomplete')
        found = codes(second['issues'])
        self.assertEqual(found['CONTEXT_INCOMPLETE'], 1)
        self.assertEqual(found['CONTEXT_CARD_MISMATCH'], 1)
        self.assertEqual(found['NO_SOURCE_QUOTES'], 1)


if __name__ == '__main__':
    unittest.main()
