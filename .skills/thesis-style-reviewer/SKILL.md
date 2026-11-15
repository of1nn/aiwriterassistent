---
name: thesis-style-reviewer
description: Use when reviewing a thesis section for repetition, weak transitions, empty phrasing, clichés, and mechanical academic style; compatibility name that runs academic-style-reviewer.
---

# Style Reviewer

## Purpose
Совместимое имя Style Review. Проверку выполняет [`academic-style-reviewer`](../academic-style-reviewer/SKILL.md), который, по [общему контракту](../../docs/contracts.md) (раздел A), выполняет роль Style Review в workflow. Отдельной методики у этого Skill нет. Так два отчёта не пишутся в один `reviews/style_<id>.md`.

## Input files
Те же, что у `academic-style-reviewer`.

## Output files
Те же, что у `academic-style-reviewer`: `reviews/style_<id>.md`, `reviews/structural_<id>.json`, агрегат `reviews/style.md` при явном глобальном запуске. Главы не изменяет.

## Allowed tools
Те же, что у `academic-style-reviewer`.

## Workflow
1. Прочитать `.skills/academic-style-reviewer/SKILL.md` и выполнить его целиком для того же раздела или черновика.
2. В отчёте указать reviewer `academic-style-reviewer`.

## Validation
По правилам `academic-style-reviewer`.

## Failure cases
Нет доступа к `academic-style-reviewer` → вернуть `blocked`, не выполнять сокращённую проверку.
