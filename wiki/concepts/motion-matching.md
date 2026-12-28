---
type: concept
title: Motion matching в IkigaiEngine
summary: Поиск точки входа в клип по позе, контактам и прогнозу движения мотора
tags: [simulation]
created: 2026-12-26
updated: 2026-12-26
sources: []
verified_at: ebeca4c9
---

# Motion matching

Урок с расчётом стоимости и упражнением находится в `handbook/course/c6-simulation/motion-matching.md`.
Факты ниже получены из исходников и примера манекена.

## Факты (код)

- Компонент графа при `USE_PHYSICS_3D` открывает JSON-профиль либо бинарный IKMM v1.
  Требуется ссылка на мотор. `ApplyRootMotion` блокирует загрузку поиска.
  `src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L21-L50`,
  `src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L110-L124`.
- Для профиля корень `Node` с `MotionMatching` разрешается в индекс фильтра, а `Fallback`
  компилируется как обычное дерево узлов. `Clock` остаётся часами состояния.
  `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L379-L410`.
- `--motion-samples` декодирует IKAN, берёт позиции в модели и локальные повороты на сетке 30 Гц.
  Python-сборщик добавляет контакты и траекторию, пишет `IKM2`, схему каналов и блоки клипов.
  `utils/tools/animationCooker.cpp:L576-L610`,
  `utils/tools/build_motion_profile.py:L21-L83`.
- При загрузке проверяются схема `Kind/Bone/Frame`, отпечатки клипов, режимы цикла и длины.
  Фильтр требует все свои теги. Вес канала делится на сумму дисперсий его компонент
  с нижней границей 0,0001. `src/engine/skeletalModule/motionProfile.cpp:L268-L311`,
  `src/engine/skeletalModule/motionProfile.cpp:L321-L361`,
  `src/engine/skeletalModule/motionProfile.cpp:L363-L410`.
- Запрос использует продолжение клипа или резервную позу. Прогноз движения учитывает гравитацию
  фильтра, поворот и проверку капсулы на препятствия. `src/engine/skeletalModule/motionProfile.cpp:L472-L511`,
  `src/engine/skeletalModule/motionProfile.cpp:L617-L647`.
- `First`, `Last` и `Stride` задают точки входа. Для каждого клипа последняя траектория даёт
  нижнюю границу стоимости. В рейтинг попадают три лучших кандидата.
  `src/engine/skeletalModule/motionProfile.cpp:L411-L429`,
  `src/engine/skeletalModule/motionProfile.cpp:L655-L724`.
- При обычном переходе действуют `MinAge` и `Improvement`. Принудительный переход выбирает
  лучший доступный кадр. При пустой выборке происходит возврат к `Fallback`.
  `src/engine/skeletalModule/motionProfile.cpp:L605-L614`,
  `src/engine/skeletalModule/motionProfile.cpp:L725-L740`.
- После выборки проигрыватель гасит разность поз и скоростей, затем при `Warp` корректирует
  шаг, курс и положение стоп. Биты контакта передаются в `SkeletalDynamicsComponent`.
  `src/engine/skeletalModule/motionProfile.cpp:L742-L779`,
  `src/engine/skeletalModule/motionProfile.cpp:L514-L581`,
  `src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L295-L302`.
- IKMM v1 хранит 27 стандартизованных признаков и использует роли клипов, походку и фиксированные
  горизонты. Для него предусмотрена отдельная команда `--motion-index`.
  `src/engine/skeletalModule/motionMatching.h:L10-L17`,
  `src/engine/skeletalModule/motionMatching.cpp:L56-L78`,
  `src/engine/skeletalModule/motionMatching.cpp:L112-L122`,
  `src/engine/skeletalModule/motionMatchingPlayer.cpp:L266-L319`,
  `utils/tools/animationCooker.cpp:L617-L664`.

## Вывод

У обоих индексов расширение `.ikmm`. Для диагностики сначала выясните, какой файл указан в
`Database`. Если это профиль, сравните порядок `Channels` с сохранённой схемой и состав
`Filters` с тегами. При `Continuing` проверьте порог улучшения и возраст текущего клипа.

## Пример

В `active-ragdoll.json` профиль `motion.json` связан с мотором объекта 3. В `locomotion.stategraph`
состояние `Idle` использует `Ground`. В профиле `Ground` требует тег `ground` и включает `Warp`.
`assets_packs/demo_third_person/third-person/game-animation-sample/mannequin/active-ragdoll.json:L391-L397`,
`assets_packs/demo_third_person/third-person/game-animation-sample/mannequin/locomotion.stategraph:L371-L376`,
`assets_packs/demo_third_person/third-person/game-animation-sample/mannequin/motion.json:L153-L161`.

Связанные страницы — [[animation-state-graph]], [[linear-blend-skinning]], [[ragdoll]].
