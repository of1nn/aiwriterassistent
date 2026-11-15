# Технический каталог

Каждый связанный `SKILL.md` содержит `name`, Purpose, Input files, Output files, Allowed tools, Workflow, Validation и Failure cases. Инструменты описаны как возможности, а не как имена конкретного API. Все доменные пути — внутри `thesis_root`. Полномочия записи дополняются общим протоколом staging/публикации; запись вне allowlist не подразумевается.

| Skill / спецификация | Основные входы | Доменные выходы |
|---|---|---|
| [Bootstrap](../.skills/thesis-bootstrap/SKILL.md) | Исходное задание, методичка, план, материалы | `project.md`, решения |
| [Planner](../.skills/thesis-planner/SKILL.md) | Project, замечания, существующий план | `plan/outline.md`, `plan/sections/<id>.md` |
| [Literature Search](../.skills/thesis-literature-search/SKILL.md) | Вопрос раздела, требования, каталог, gaps | `literature/searches/<run>.md`, записи `sources.md` |
| [Source Reader](../.skills/thesis-source-reader/SKILL.md) | Запись источника и доступный оригинал | `source_notes/<S-ID>.md`, разрешённые originals |
| [Evidence Mapper](../.skills/thesis-evidence-mapper/SKILL.md) | Claims, notes, оригиналы, results | `research/evidence/<id>.md`, `research/claim_usage/<id>.md`, индекс evidence_map |
| [Terminology Manager](../.skills/thesis-terminology-manager/SKILL.md) | Определения, область, текущий реестр | `research/terminology.md` |
| [Context Builder](../.skills/thesis-context-builder/SKILL.md) | Карточка раздела, summaries, terms, evidence | `<id>_context.md` |
| [Academic Writer](../.skills/thesis-academic-writer/SKILL.md) | Текущий context, evidence, notes, findings | Один `<id>.md`, предложения anchors |
| [Описание практической части](../.skills/thesis-practical-writer/SKILL.md) | Задача ВКР, код, скриншоты, зафиксированные испытания | Markdown-подраздел, привязки утверждений к материалам, перечень пробелов |
| [Academic Style Reviewer](../.skills/academic-style-reviewer/SKILL.md) | Текст после Writer, карточка, контекст, профиль академического письма, требования вуза | `reviews/style_<id>.md` с кодами замечаний, `reviews/structural_<id>.json`, глобальный `reviews/style.md` |
| [Style Reviewer](../.skills/thesis-style-reviewer/SKILL.md) | — | Совместимое имя: выполняет Academic Style Reviewer |
| [Style Editor](../.skills/thesis-style-editor/SKILL.md) | Текст и текущие findings | Локальный diff в том же разделе |
| [Citation Reviewer](../.skills/thesis-citation-reviewer/SKILL.md) | Текст, каталог, originals, evidence, bibliography | Локальные и глобальный citation reports |
| [Factual Reviewer](../.skills/thesis-factual-reviewer/SKILL.md) | Текст, первоисточники, данные/результаты | Локальные и глобальный factuality reports |
| [Consistency Reviewer](../.skills/thesis-consistency-reviewer/SKILL.md) | Карта задач, terms, summaries, тексты пакетами | `reviews/consistency.md` |
| [Chapter Summarizer](../.skills/thesis-chapter-summarizer/SKILL.md) | Текст, проверки, evidence | `<id>_summary.md`, `context/thesis_summary.md` |
| [Feedback Processor](../.skills/thesis-feedback-processor/SKILL.md) | Точное замечание, текст, план, решения | FB-запись, решение, адресные patches |
| [Final Reviewer](../.skills/thesis-final-reviewer/SKILL.md) | Требования, результаты, актуальные reviews | `reviews/final.md` |
| [AI Style Research](../.skills/thesis-ai-style-research/SKILL.md) | Вопросы исследования, предыдущий обзор | `research/ai_style_research.md` |
| [Research Recorder](../.skills/thesis-research-recorder/SKILL.md) | Реальные данные, методы, журналы | Methods, `results/<R-ID>.md`, производные таблицы |
| [Рисунки и таблицы ВКР](../.skills/thesis-figures-and-tables/SKILL.md) | Markdown-раздел, готовые изображения, проверенные данные, порядок разделов и требования вуза | Рисунки и таблицы с подписями, обновлённые упоминания, копии изображений |
| [Bibliography Builder](../.skills/thesis-bibliography-builder/SKILL.md) | Использованные S-ID, каталог, стандарт | `bibliography.md`, `exports/citation_mapping.json` |
| [Orchestrator](../.skills/thesis-orchestrator/SKILL.md) | State, журнал, текущие задачи/результаты | State/events и публикация разрешённых изменений |

## Автоматические проверки

Скрипты запускаются из корня репозитория скиллов командой `python -X utf8 tools/<скрипт>`. Их результат — кандидаты и нарушения правил, а не решение о готовности: findings в отчёте выставляет владелец проверки.

| Скрипт | Что проверяет | Кто запускает и когда |
|---|---|---|
| `plan_check.py <thesis_root>` | Карточки и outline: закрытый список `opening`, не более двух `scenario`, разные режимы и начала соседних разделов, лимиты `anchor_scenarios`, неравные объёмы, циклы предпосылок, заголовки написанных разделов | Planner после правки плана; Final Reviewer |
| `plan_check.py <thesis_root> --context <id> --context-only` | Заполненность `already_said` и `forbidden_restatements` (или явная пустота с причиной), совпадение `opening` и `rhetorical_mode` с карточкой, наличие `source_quotes` | Context Builder после сборки; Orchestrator перед вызовом Writer |
| `plan_check.py <thesis_root> --manifest <список>` | Порядок файлов сборки совпадает с outline, все написанные разделы входят в сборку; производные копии сопоставляются по исходному `text_path` в конце пути | Orchestrator перед `build_final.py` |
| `structural_style.py <thesis_root>/<text_path> --thesis-root <thesis_root>` | Бюджеты конструкций, ритм, зачины, концовки, повторы оборотов одного раздела, сверка начала с карточкой. В оригиналах утечкой считаются только `T…`/`RQ…` | Writer — самопроверка в stdout; Academic Style Reviewer — `reviews/structural_<id>.json` |
| `structural_style.py --thesis-root <thesis_root>` | Те же метрики по всем написанным разделам в порядке outline, повторы между разделами, сценарии на всю работу, сверка фактического начала с `opening` карточки | Orchestrator перед глобальными Consistency и Final → `reviews/structural_draft.json` |
| `build_final.py`, `check_ai_detector.py` | Служебные ID в итоговом тексте; детекторы и структурные метрики экспорта | Orchestrator при сборке |

## Независимый запуск

Например: «Выполни `thesis-citation-reviewer` для раздела `02_01` в указанном thesis_root; входы — текущий текст, evidence этого раздела и связанные записи источников; разрешённый доменный выход — его локальный citation report». Результат должен содержать read_set с хешами и findings. Не нужно предварительно запускать Writer или читать все навыки. Если необходимого входа нет, Skill возвращает partial/blocked и конкретный пробел.

## Соответствие исходному запросу

| Пункт запроса | Где раскрыт |
|---|---|
| 1. Общая архитектура | architecture.md; contracts.md; agents.md |
| 2. Bootstrap | thesis-bootstrap |
| 3. Planner | thesis-planner |
| 4. Chapter Context Builder | thesis-context-builder |
| 5. Literature Search | thesis-literature-search |
| 6. Source Reader | thesis-source-reader |
| 7. Evidence Mapper | thesis-evidence-mapper |
| 8. Writer | thesis-academic-writer |
| 9. Natural Style Editor | thesis-style-editor |
| 10. Research Agent / AI-стиль | thesis-ai-style-research; agents/ai-style-research.md; готовый обзор |
| 11. Style Reviewer | academic-style-reviewer (совместимое имя thesis-style-reviewer) |
| 12. Citation Reviewer | thesis-citation-reviewer |
| 13. Factual Reviewer | thesis-factual-reviewer |
| 14. Cross-Chapter Reviewer | thesis-consistency-reviewer |
| 15. Terminology Manager | thesis-terminology-manager |
| 16. Chapter Summarizer | thesis-chapter-summarizer |
| 17. Supervisor Feedback | thesis-feedback-processor |
| 18. Final Reviewer | thesis-final-reviewer |
| 19. Workflow | architecture.md, раздел 5 |
| 20. Техническая реализация и MVP | Все SKILL.md; contracts.md; architecture.md, разделы 3 и 8 |

Три дополнительных навыка закрывают технические пробелы исходной цепочки: Research Recorder — собственные практические доказательства, Bibliography Builder — отображение стабильных IDs в стандарт оформления, Orchestrator — маршрутизация и публикация. Они не смешивают эти обязанности с Writer.
