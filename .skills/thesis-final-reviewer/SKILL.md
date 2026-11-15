---
name: thesis-final-reviewer
description: Use before finalizing a thesis to assess full task coverage, current reviews, evidence quality, structure, and consistency of introduction and conclusions.
---

# Final Thesis Reviewer

## Purpose
Дать проверяемое заключение о готовности к авторской финализации и очередь исправлений.

## Input files
Project/requirements, план/задачи, state и coverage, актуальные локальные/глобальные отчёты, summaries, bibliography, введение/заключение и точные фрагменты глав по необходимости. [Контракт](../../docs/contracts.md): A–B, F–G.

## Output files
`reviews/final.md`. Не меняет главы и не ставит supervisor approval.

## Allowed tools
Чтение, поиск, сверка хешей и покрытия, локальный запуск `tools/plan_check.py`, запись отчёта. Предпочтителен отдельный Review Agent; не запускает исправления сам.

## Workflow
1. Проверить актуальность и полноту обязательных проверок, незавершённые транзакции, missing evidence и placeholders.
2. Сопоставить тему, цель, все T/RQ-ID и реальные результаты. Проверить структуру, переходы, аргументацию и выводы по главам. Структуру сверить по файлам: выполнить из корня репозитория скиллов `python -X utf8 tools/plan_check.py <thesis_root> --all-contexts` и проверить отсутствие ошибок плана, все ли разделы outline написаны (`drafted_sections`) и совпадают ли заголовки с карточками (`HEADING_MISMATCH`). По актуальному `reviews/structural_draft.json` проверить `opening_check`, бюджет сценариев на всю работу и подтверждённые Style и Consistency Review повторы между разделами. Отсутствующий раздел или ошибка плана — finding, а не примечание.
3. Проверить качество источников, цитирование, факты, термины и повторы по текущим отчётам; выборочно открыть первичные места, все спорные места проверить обязательно. Выборка не заменяет полного coverage предыдущих проверок.
4. Сопоставить введение с фактически выполненной работой, заключение — с доказанными результатами. Проверить требования вуза; неизвестную пагинацию отметить непроверенной.
   Сверить рисунки и таблицы с правилами [`thesis-figures-and-tables`](../thesis-figures-and-tables/SKILL.md): подпись, номер и отсылка в тексте. Проверить полужирное выделение по [профилю письма](../../docs/academic-style.md), включая подписи, таблицы и библиографию. Если применяются [правила ГОСТ](../../docs/gost-citations.md), проверить итоговый перечень (нумерация и порядок записей по первому упоминанию в тексте) и результат проверки числовых отсылок на производном тексте, когда он доступен.
5. Сформировать findings CRITICAL/MAJOR/MINOR/OPTIONAL и next_actions. Поле verdict: changes_required, incomplete либо ready_for_author_review; overall_status соответственно changes_required, incomplete либо pass по общему контракту.

## Validation
Нет pass по устаревшим отчётам; каждая задача имеет результат или явный провал; blockers видны; deferred серьёзная проблема не исчезла из решения.

## Failure cases
Неполное покрытие/недоступный существенный источник → incomplete. Новая правка после проверки → stale. Нет вёрстки для проверки страниц → не утверждать соответствие объёму в страницах.
