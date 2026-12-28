---
type: concept
title: Резолвер контактов Миллингтона (worst-first)
tags: [simulation]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/08-physics-destruction-animation-particles.md]
verified_at: c5ac025c
---

# Резолвер контактов Миллингтона

Алгоритм из Ian Millington, *Game Physics Engine Development* (2nd ed., 2010). Применяется в [[physics-world-3d]]. Контраст: 2D использует sequential impulses ([[physics-world-2d]]).

## Идея

На каждой итерации выбирается **самый тяжёлый** контакт (максимальный `desiredDeltaVelocity` или проникновение), он решается, и затем локально пересчитываются контакты, делящие с ним тела. Фазы: `prepareContacts`, `adjustPositions`, `adjustVelocities` (позиции первыми).

## Реализация в движке

- Порядок фаз: `src/engine/physicsModule/contacts.cpp:462-479`.
- `calculateInternals`: базис контакта, относительные позиции, скорость, желаемое изменение скорости: `:143-167`, `:118-141`.
- Отскок гасится при закрытии < 0.25 м/с: `:119`, `:134-136`.
- Скорости: выбор максимума `desiredDeltaVelocity > 0.01` линейным поиском, импульс (без трения - скаляр, с трением - матрица 3x3 и конус), обновление соседей: `:490-540`, `:220-322`.
- Позиции: максимум проникновения `> 0.01`, раздвижка по обратным инерциям, ограничение угла 0.2: `:542-593`, `:324-434`.
- Мир задаёт итерации перед каждым вызовом (`1/1` внутри joint-итераций): `src/engine/physicsModule/physicWorld.cpp:555-556`.
- Нормаль контакта инвертирована под соглашение «B to A»: `physicWorld.cpp:546`.
- `normalImpulse` накапливается в `applyVelocityChange` (`contacts.cpp:195`) и идёт в `ImpactEvent` (`physicWorld.cpp:557-576`).

## Свойства и стоимость

- Каждая итерация сканирует все контакты дважды (выбор + обновление): `O(iterations x contacts)` (`contacts.cpp:498-505`, `:519-537`).
- Нет warm starting и персистентности: контакты пересобираются каждый подшаг и каждую joint-итерацию.
- Нет накопленного зажима по контакту: порядок «worst-first» заменяет его эвристикой.

## История изменений

- Перепроверено на 3d53a5a6: `physicsModule/contacts.cpp` и `physicWorld.cpp` с черновика не менялись, все строки подтверждены (`resolveContacts 462-479`, `setIterations` `physicWorld.cpp:555`, инверсия нормали `:546`, конструктор `contacts.cpp:443-446` по-прежнему теряет `positionIterations`: подозрение остаётся).

### Поправки к исходному отчёту (остаются верными)

- «Linear/angular projection with angular limit 0.2 at `contacts.cpp:325`» - подтверждено.
- Конструктор `ContactResolver(v, p, ...)` вызывает `setIterations(v)` и теряет `p` (`contacts.cpp:443-446`) - наблюдение, мир им не пользуется (`setIterations(v, p)` вызывается явно: `src/engine/physicsModule/physicWorld.cpp:L554`).
- «Итерация» в `adjustVelocities` - один импульс на худший контакт (`src/engine/physicsModule/contacts.cpp:L490-L540`): 12 итераций дают не более 12 импульсов за подшаг независимо от числа контактов (чтение кода, не измерение). Допуск проникновения 3D `positionEpsilon = 0.01` против `contactSlop = 0.003` в 2D (`src/engine/physicsModule/contacts.h:L84-L87`, `src/engine/physics2dModule/physics2d.h:L116`).

## Открытые вопросы

- Сравнение устойчивости стопок с SI на тестовых сценах не проводилось.
- Теория: Millington, гл. 14-16; Erin Catto, «Iterative Dynamics With Temporal Coherence» (GDC 2005) - для контраста. Урок: `handbook/course/c6-simulation/contact-resolution.md`.
