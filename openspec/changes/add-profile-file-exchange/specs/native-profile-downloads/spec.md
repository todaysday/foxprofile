# Native Profile Downloads

## Purpose

Направить обычные браузерные загрузки в ту же `Downloads` папку, которую показывает Files API, сохранив обычное browser download behavior вместо Playwright-managed temporary download artifacts.

## ADDED Requirements

### Requirement: NPD-001 — Профильный Downloads path и native Playwright default

Persistent Firefox/Chromium SHALL сохранять native downloads в `Downloads` текущего profile root. Использовать указанные в design browser preferences и один local helper для точного Playwright Python/driver `1.62.0`, меняющий только prepared internal `acceptDownloads`; сохранять существующие launch options и fail-closed при несовместимой версии.

#### Scenario: Firefox/Camoufox запускается с общим путём

- **WHEN** запускается persistent Camoufox profile на local Master или Worker
- **THEN** Firefox `browser.download.dir` указывает на browser-visible `/profile/<actual-mounted-profile-basename>/Downloads` с `browser.download.folderList=2` и `browser.download.useDownloadDir=true`
- **AND** Playwright получает internal `internal-browser-default`, а не managed accept/deny mode.
- **AND** helper не передаёт host path `data_dir/...` или `state_dir/...` в browser preference.

#### Scenario: Chromium запускается с общим путём

- **WHEN** запускается существующий persistent Chromium profile
- **THEN** `download.default_directory` указывает на browser-visible `/profile/<actual-mounted-profile-basename>/Downloads`
- **AND** merge сохраняет исходные Chromium Preferences и Playwright получает internal `internal-browser-default`.
- **AND** mount basename берётся из active local/Worker descriptor, никогда из `profile_id` или клиентского alias.

#### Scenario: Playwright version mismatch

- **WHEN** helper обнаруживает Playwright Python/driver не равный выбранному `1.62.0` или не может установить ожидаемую prepared protocol shape
- **THEN** запуск с Files native-download mode прекращается с безопасной диагностикой
- **AND** система не запускает обычный Playwright-managed path как незаметный fallback.

### Requirement: NPD-002 — Обычное browser download flow без перехвата

Browser downloads SHALL идти штатным native flow и появляться в Files только после ручного list/refresh. Не использовать listeners, `save_as`, auto-forward, watcher или polling. Проверить native UI/name и clean stop/reopen на реальном binary; native Save As в другую папку остаётся вне Files.

#### Scenario: Обычный сайтный download

- **WHEN** пользователь инициирует download с сайта обычным элементом браузера
- **THEN** браузер завершает его в общей profile `Downloads` обычным именем и показывает собственный normal download UI
- **AND** после ручного Refresh Files отображает тот же размер и содержимое
- **AND** Foxprofile не пересылает файл автоматически и не добавляет своё событие/notification.

#### Scenario: Files retrieves native download by ordinary attachment link

- **WHEN** user manually refreshes Files and activates a listed file link
- **THEN** the browser navigates to an authenticated attachment URL carrying `run_scope` and `entry_version` in query parameters
- **AND** the browser receives the file through its normal download flow; Files does not fetch it into a JavaScript Blob or expose a service token.

#### Scenario: Пользователь закрывает Files во время или после native download

- **WHEN** пользователь закрывает Files panel или пока браузер самостоятельно пишет native download
- **THEN** panel close не удаляет файл и не запускает обработчик browser download
- **AND** partial state не представляется как готовый файл до следующего ручного list после завершения.

#### Scenario: Native browser collision

- **WHEN** browser-native download использует basename, который уже существует
- **THEN** браузер остаётся владельцем своего обычного native collision behavior
- **AND** Live acceptance подтверждает, что дубликат получает отдельное имя и не перезаписывает предыдущий файл; Files API upload/delete collision policy не меняет browser behavior.

#### Scenario: Clean stop после завершённого native download

- **WHEN** native download полностью завершён и профиль успешно сохранён существующим clean-stop snapshot/return
- **THEN** последующее открытие профиля показывает этот же файл через Files
- **AND** тест подтверждает исходное имя, bytes/hash, native browser UI и поведение выбранного реального browser binary.
