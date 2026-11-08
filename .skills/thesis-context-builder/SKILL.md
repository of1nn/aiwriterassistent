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
Поиск файлов и записей, чтение выбранных фрагментов, подсчёт/оценка токенов, хеширование, ограниченная запись. Без вызова других Skills.

## Workflow
1. Проверить freshness каждого входа. Для отсутствующей предпосылки не изобретать summary.
2. Выбрать зависимости по prerequisite_ids и evidence, а не загружать все предыдущие главы.
3. Записать место в плане, цель, already_said, введённые понятия, источники, тезисы, допустимые факты, запреты на повтор и пробелы.
4. Для каждого факта сохранить provenance/локатор. Добавить input_hashes, manifest смысловых зависимостей (evidence, terms, summaries/claims других prerequisite-разделов), включённые/исключённые элементы, оценку токенов и её метод.
5. При превышении бюджета предложить меньший смысловой фрагмент; сохранить оговорки и обязательные доказательства.

## Validation
Все необходимые предпосылки покрыты либо помечены missing; пакет укладывается в бюджет; summary не выдаётся за первоисточник; сведения актуальны.

## Failure cases
Stale summary/evidence → blocked или partial с непригодностью к полноценному draft. Глобальный план слишком велик → читать карточку и навигацию. Нет evidence → вернуть конкретные claims, которые пока нельзя утверждать.
