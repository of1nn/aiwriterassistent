---
name: thesis-context-builder
description: Use before drafting or revising one thesis section to assemble a small current context from plan, summaries, terminology, and evidence.
---

# Chapter Context Builder

## Purpose
Подготовить достаточный ограниченный контекст одного раздела без чтения всего диплома.

## Input files
Компактные требования `project.md`, карточка раздела, навигация плана, выбранные summaries и terms, evidence раздела, выбранные source_notes/результаты, метаданные состояния. [Контракт](../../docs/contracts.md): A, D–G.

## Output files
context_path из карточки раздела (обычно `chapters/<chapter>/<section_id>_context.md`) и метаданные зависимостей через издателя.

## Allowed tools
Поиск файлов и записей, чтение выбранных фрагментов, подсчёт/оценка токенов, хеширование, ограниченная запись, локальный запуск `tools/plan_check.py`. Без вызова других Skills.

## Workflow
1. Проверить freshness каждого входа. Для отсутствующей предпосылки не изобретать summary.
2. Выбрать зависимости по prerequisite_ids и evidence, а не загружать все предыдущие главы.
3. Записать место в плане, цель, `opening` и `rhetorical_mode` карточки, already_said, введённые понятия, источники, тезисы, допустимые факты, запреты на повтор и пробелы.
4. Заполнить `already_said` по summaries и текстам уже написанных разделов: тезисы, примеры, сценарии, антитезы и сравнения с указанием раздела. Заполнить `forbidden_restatements`: что из уже сказанного нельзя повторять в этом разделе (пример, антитеза, сценарий, определение) и что допустимо только ссылкой на раздел. Сценарий из `anchor_scenarios`, уже использованный в двух разделах, внести в запреты. Для первого раздела работы записать явно пустые списки с причиной.
5. Добавить `source_quotes`: точные цитаты из source_notes (фрагменты `N…` типа quote) с S-ID и локатором, пригодные для прямого цитирования в разделе. Не перефразировать их при переносе.
6. Для каждого факта сохранить provenance/локатор. Добавить input_hashes, manifest смысловых зависимостей (evidence, terms, summaries/claims других prerequisite-разделов), включённые/исключённые элементы, оценку токенов и её метод.
7. При превышении бюджета предложить меньший смысловой фрагмент; сохранить оговорки, обязательные доказательства, `already_said` и `forbidden_restatements`.

## Validation
Все необходимые предпосылки покрыты либо помечены missing; пакет укладывается в бюджет; summary не выдаётся за первоисточник; сведения актуальны. Поля `already_said` и `forbidden_restatements` заполнены или явно пусты с причиной в [синтаксисе контракта](../../docs/contracts.md#e-контекст-summary-и-термины). Без них контекст имеет статус `incomplete`, и Writer по нему не пишет. После записи выполнить из корня репозитория скиллов `python -X utf8 tools/plan_check.py <thesis_root> --context <id> --context-only`. Статус `fail` означает `incomplete`: исправить контекст до передачи Writer.

## Failure cases
Stale summary/evidence → blocked или partial с непригодностью к полноценному draft. Глобальный план слишком велик → читать карточку и навигацию. Нет evidence → вернуть конкретные claims, которые пока нельзя утверждать.
