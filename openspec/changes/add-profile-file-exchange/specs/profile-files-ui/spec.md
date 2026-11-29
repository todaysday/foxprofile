# Profile Files UI

## Purpose

Предоставить один понятный Files panel в двух текущих пользовательских entry point, не меняя browser page input, noVNC/RFB и правила владения profile/session.

## ADDED Requirements

### Requirement: PFUI-001 — Один Files panel и одинаковый API

Browser UI и поддерживаемая noVNC оболочка SHALL использовать одну Files component и один API. Панель показывает имя/размер/дату и даёт manual refresh, upload/drop-to-panel, download и confirmed delete; raw bytes идут через existing personal CSRF closure. Download использует обычный attachment link.

#### Scenario: Доступ через Browser UI

- **WHEN** пользователь открывает Files из Browser UI для текущего профиля
- **THEN** он видит метаданные ровно этого профиля и может выполнить upload/download/delete через общий API
- **AND** HTTP body upload передаётся как raw binary через существующий персональный cookie/CSRF request closure, не сериализуется как JSON
- **AND** list `run_scope` сохраняется для этого view; upload/delete передают его headers, а download anchor содержит scope и entry version в query
- **AND** показаны серверные размеры upload/download/folder и transfer limits; ответ файла загружается browser attachment-ом, не JS Blob.

#### Scenario: Доступ через оболочку noVNC

- **WHEN** пользователь открывает Files из текущей Foxprofile noVNC оболочки
- **THEN** та же panel component использует тот же API, профиль и права
- **AND** ни noVNC upstream code, ни RFB operation/file channel не меняются.

#### Scenario: Upload через drop target

- **WHEN** пользователь перетаскивает локальный файл в Files panel
- **THEN** панель загружает его в текущую profile `Downloads`
- **AND** drop event за пределы panel не меняет поведения сайта и не вызывает website drag-and-drop.

### Requirement: PFUI-002 — Обычный file picker и текущая noVNC граница


После успешного upload UI SHALL оставить пользователю обычный выбор файла в текущем браузере. Files panel SHALL не вызывать Playwright `set_input_files`, автоматически открывать dialog, выбирать файл, менять native picker или перетаскивать файл на сайт. Browser UI остаётся доступен для текущих engine; Files поверх noVNC работает только в существующем Camoufox manual desktop path. Chrome noVNC не добавляется.

#### Scenario: Использование загруженного файла на сайте

- **WHEN** пользователь загружает файл и открывает штатный file chooser в поддерживаемой Camoufox noVNC сессии
- **THEN** обычный chooser показывает файл из mounted `Downloads`, пользователь выбирает его сам
- **AND** Files panel не меняет DOM сайта и не выполняет файл-выбор автоматически.

#### Scenario: Chrome не имеет текущего noVNC path

- **WHEN** пользователь смотрит Chrome profile в Browser UI
- **THEN** Files panel остаётся доступной через Browser UI к общей папке
- **AND** UI не заявляет и не добавляет Chrome noVNC/manual picker support.

### Requirement: PFUI-003 — Локали и без скрытых cleanup/обновлений


Все новые Files labels, action names, confirmations и error strings SHALL быть добавлены в существующие English/Vietnamese locale, а user-visible change SHALL быть отражён в обеих языковых версиях документации/changelog. UI SHALL обновлять список только по ручному действию. При закрытии panel или смене/закрытии profile он SHALL отменить in-flight requests и очистить старый view/selection; он не удаляет или не очищает Files entries.

#### Scenario: Смена профиля при открытой панели

- **WHEN** пользователь закрывает или переключает текущий профиль во время Files request
- **THEN** UI отменяет старый request и очищает старые имена/selection/metadata из view
- **AND** operation не перенаправляется к новому профилю, а ранее загруженные файлы остаются в старом профиле.

#### Scenario: Пользователь закрывает панель

- **WHEN** Files panel закрывается
- **THEN** UI освобождает только свой временный request/view state
- **AND** файлы не удаляются и не синхронизируются в другую папку.

#### Scenario: Старый run scope

- **WHEN** любой Files request возвращает `409 stale_run` после остановки/перезапуска того же профиля или смены Worker generation
- **THEN** UI очищает items, scope и selection и сообщает, что профильный run изменился
- **AND** не повторяет действие, не обновляет scope молча и продолжает только после явного закрытия и нового открытия Files.

#### Scenario: Имя файла содержит HTML

- **WHEN** допустимый basename содержит markup-похожие символы
- **THEN** UI отображает имя как escaped text через `textContent`, а href строит percent-encoding одного path segment и query values
- **AND** имя не создаёт HTML element, event handler или произвольную URL-схему.

#### Scenario: Открыта локаль EN или VI

- **WHEN** пользователь меняет UI язык на английский или вьетнамский
- **THEN** все Files controls, confirmation dialogs и возвращаемые server error codes имеют существующие переводы
- **AND** fallback locale не создаёт неподписанный или пустой action.
