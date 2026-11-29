# Контракт PinProfit ↔ Foxprofile, версия 1

Дата: 2026-11-30. Статус: проект для реализации, не действующий API. Этот файл одинаков в обоих архивах. При изменении контракта обновлять обе копии совместно.

## 1. Граница ответственности

PinProfit выбирает Pinterest-аккаунт, проверяет авторизованную Pinterest-личность, выполняет прогрев, публикацию и сбор статистики. Foxprofile хранит профиль, cookie, прокси, отпечаток и управляет единственным принадлежащим ему браузерным процессом, размещением на Worker и возвратом данных. Foxprofile не получает модель Pinterest-аккаунтов или доступ к Google Sheets.

Реализация добавляет небольшой общий модуль `integrations/foxprofile/` в PinProfit и изолированные расширения `foxprofile_ext` в Foxprofile. Точки подключения в существующем коде явные; глобальных monkeypatch, копий больших модулей, нового брокера, SDK или отдельного сервиса нет.

Новые runtime/Files гарантии относятся к действующему protected Linux runtime Master/Worker (x86-64 и ARM64). Значение `identity_os` описывает личность браузерного профиля, не поддержку новых host-платформ. Существующие общие проверки приложения на других платформах сохраняются, но не объявляются приёмкой этих Linux-функций.

## 2. Исходная база и выбранные зависимости

| Компонент | Выбранная исходная база / версия | Что установлено исследованием |
|---|---|---|
| PinProfit | пользовательский `PinProfit-automation-by-Dengov-main.zip`, комментарий ZIP `7104e2272b248e223c7575b70ccf1dc00dde4f85`; SHA-256 `3503871dff5ec3ef9685bfd8cde8bed4c67e4bc962a276bc6f28017437180fb4` | Исходники и тесты прочитаны; в архиве нет LICENSE. Репозиторий/лицензия не выдумываются. |
| Foxprofile | `todaysday/foxprofile`, `codex/openspec-multi-user-manual-browser-workflow`, `caccfb674760bc2de1169ca57751c5296f8e8bb8` | В этой базе уже реализованы protected runtime, размещение и VPS Workers. Их используют, а не создают повторно. |
| Python | ≥3.11 для выбранного набора зависимостей; первый общий runtime — Python 3.12 | Camoufox beta требует ≥3.11. Метаданные, CI и образы должны согласоваться; старый Python 3.10 не объявляется совместимым. |
| Playwright Python / driver | `1.62.0` / `1.62.0`; Python source `3b7c24c3e67dc84f7b0eddd0c5fd2ca685705021`, JS source `e3950d9c140d007bd52853b45813c6274b24e36f` | Одинаковая точная версия у владельца браузера и клиентов. Python 1.61.1 не используется. |
| Camoufox Python | `0.5.10b2`, source `f24d59ce091bb6a8abdb69a9a1943cba501020e9` | PyPI attestation связывает wheel/source с commit. Wheel SHA-256 `e387227d256d260f74b71d7c8c57eb1011be06983bfe5ca92d78b283122b3ff4`. |
| Camoufox browser | кандидат `v159.0-beta.43`, отдельный от Python-пакета артефакт | Версия установлена из release stamp. Бинарные SHA-256 для целевых архитектур и живая совместимость ещё подлежат проверке до включения backend. |
| Myuri | исходники `JWriter20/Myuri@43da392c62de81227647b545b9278da716f72cc4`, Python package 5.1.0 из этого commit | Использовать сборку из полного commit и записать её hash. Связь произвольного PyPI wheel 5.1.0 с этим commit не подтверждена. |
| Cursory | `2.1.0`, source `bfca838e0623ad4286818d837eb9f8cdc4bd0a16` | Используется через существующий адаптер Myuri; wheel SHA-256 `eee566900a6f0356c5fe0cb972fb3bf91bece6a118e7700e576ec50d974c811e`. |

Это выбранная матрица для реализации и приёмки, а не утверждение о проведённом запуске. Нельзя активировать несовместимую смесь owner/client версий. Python Camoufox — MIT, браузер Camoufox — MPL-2.0, Playwright — Apache-2.0, Myuri — LGPL-3.0-or-later, Cursory содержит LGPLv3+/GPLv3+ notices. Сохранить соответствующие LICENSE/NOTICE при сборке и распространении; весь стек не обозначать как MIT.

## 3. Привязка аккаунта

В **той же Google Spreadsheet, где основной лист аккаунтов**, создаётся вкладка `Foxprofile Bindings`. Это не новая таблица-документ и не лист контента издателя. Два обязательных уникальных заголовка: `pinterest_account`, `foxprofile_id`. Порядок столбцов определяется по заголовкам; полностью пустые строки пропускаются. Значения читаются как текст.

`pinterest_account` — нормализованный username из URL профиля в B основного листа: пробелы по краям и завершающий `/` удаляются, query/fragment не участвуют, username сравнивается без учёта регистра. Из URL извлекается ровно один сегмент профиля на домене Pinterest; URL пина, поиска, пустой либо неоднозначный URL отклоняется. Никакой связи по номеру строки. `foxprofile_id` — точный непустой неизменяемый ID из каталога Foxprofile; он обычно UUID, но существующие legacy ID не отклоняются лишь из-за формата. Имя профиля только показывается в интерфейсе.

Один аккаунт связан с одним профилем, один профиль — с одним аккаунтом. Повтор ключа, повтор profile ID, неполная строка, неизвестный профиль или отсутствующая привязка останавливают запуск этого задания с понятной диагностикой. Переименование Pinterest username требует явного обновления; профиль не угадывается по имени.

Единственный программный writer — авторизованная функция control_bot, использующая выделенный Sheets writer client с областью `spreadsheets`; обычные read-only операции бота сохраняют свою область. Добавление/замена/удаление сериализуются, проверяют доступность старого и нового профиля, пишут оба поля одной операцией и читают результат заново. Google Sheets не предоставляет этому алгоритму compare-and-set: ручные одновременные правки занятой строки не входят в гарантию сериализации. Перед каждым заданием карта перечитывается и проверяется.

Основные B/H/I/J/L/M остаются на своих местах. В `foxprofile` backend пустые J/L не мешают допуску, cookie из Drive и proxy из L не загружаются. Состояния H, готовность I и домен M сохраняют свои текущие бизнес-правила. Вкладка привязок не содержит паролей, токенов, cookie или копий proxy/fingerprint.

## 4. Сериализация задания и сеанса

Поддерживаемая первая схема PinProfit — одна установка на Linux, общий локальный том для lock-файлов publisher/warmer/analytics/control_bot и один publisher daemon на таблицу контента. Существующая аналитика использует `fcntl.flock` для всей ночной коллекции (`analytics_collect.lock`). Из неё адаптируется только примитив и шаблон acquire/release. Новый общий lock по стабильному ключу аккаунта держится весь job; новый publisher lock по ID документа контентной Spreadsheet защищает единственного издателя и сохраняется при переключении её вкладок через `SHEET_MAP`. Это новые правила adapter, а не уже имеющаяся per-account блокировка аналитики. Не обещать межхостовую блокировку через Google Sheets или независимые тома.

Foxprofile отдельно держит эксклюзивное владение automation session в своей существующей SQLite/DAO границе. Нельзя заменить его process-local lock. Одна активная automation session на профиль; существующий ручной/обычный запуск, helper, `syncing`, `recovering` или неопределённая живость означают `PROFILE_BUSY`. Автоматизация запускает остановленный профиль; действующий ручной браузер не перехватывается.

Привязку нельзя изменить через бота, пока аккаунт занят либо старый/новый профиль активен или имеет неизвестное состояние. Прямые ручные правки таблицы не обходят проверку следующего задания; они не могут менять уже выданный session/profile/run.

## 5. Новый сервисный API Foxprofile

Все пути ниже — **новые**, под существующим Master ingress. Только действующая существующая service bearer identity, через `Authorization`, без личных cookie и без токенов в query. Публичный прямой Playwright даёт широкое управление браузером доверенному сервису; ограничения named PageController не выдаются за фильтр Playwright-протокола.

| Метод / путь | Запрос / результат |
|---|---|
| POST `/api/v1/ext/automation-sessions` | `profile_id` (точный catalog ID), `request_id` (уникальный ID попытки допуска), `client_tag` (без секретов, например `pinprofit/publisher`). Возвращает 202 и descriptor. Только engine `camoufox`. |
| GET `/api/v1/ext/automation-sessions/{session_id}` | Текущее состояние, разрешённые публичные поля descriptor; owner credentials, worker host, private endpoint, argv/env и пути не возвращаются. |
| POST `/api/v1/ext/automation-sessions/{session_id}/renew` | Подтверждение действующего владельца после attach. Без изменения профиля/run. Возвращает состояние и `expires_at`. |
| DELETE `/api/v1/ext/automation-sessions/{session_id}` | Идемпотентное завершение точного session/run, 202 при cleanup/sync, 200 после подтверждённого закрытия. Повтор не останавливает новый запуск того же профиля. |
| WSS `/api/v1/ext/automation-sessions/{session_id}/ws` | Один service-authenticated Playwright client. Второе соединение отклоняется; отказ второму не закрывает первое. |

Descriptor: `contract_version=1`, `session_id`, `profile_id`, `run_id`, `state`, `engine=camoufox`, `identity_os` (`linux`, `windows`, `macos` из сохранённой личности профиля), `input_mode=client_myuri`, точные package/driver/browser version metadata; `ws_url` появляется только после готовности. `expires_at` — UTC ISO-8601 срок допуска, не доказательство остановки процесса. `identity_os` не подменяется ОС Worker.

Version metadata передаются в одном объекте `runtime` с точными ключами: `python_version`, `playwright_version`, `driver_version`, `camoufox_version`, `browser_version`, `browser_sha256`, `myuri_version`, `myuri_source_commit`, `cursory_version`. Все значения — строки; `browser_sha256` — 64 шестнадцатеричных символа, `myuri_source_commit` — полный 40-символьный commit. Это фактически загруженные/проверенные owner artifacts, не echo клиентских значений. Общие поля ID/state/contract/engine/input_mode обязательны во всех ответах; до подтверждённой готовности `runtime`, `identity_os` и `ws_url` могут отсутствовать. В `ready` и `attached` runtime/identity_os обязательны, `expires_at` обозначает соответствующий attach/renew deadline; после отзыва допуска `ws_url` больше не выдаётся. В terminal состоянии `expires_at` отсутствует. Клиент проверяет версии по выбранной матрице и hash браузера по принятому deployment manifest; значение Python проверяется против поддерживаемой общей среды, а не выдуманного одинакового patch-level для всех машин.

Состояния: `starting → ready → attached → stopping → closed`. Неопределённая живость, потерянное подтверждение и незавершённый возврат данных переводят в `recovering` либо сохраняют существующую занятую фазу. `failed` допускается только до возникновения живого процесса либо после подтверждённой очистки. Ни timeout, ни HTTP 500 сами по себе не освобождают профиль.

Повтор POST с тем же `(service identity, request_id)` и тем же profile ID возвращает тот же session, включая terminal результат; другой profile ID с этим request ID — 409. Идемпотентность хранится 24 часа после terminal состояния в существующей extension DB; активные/неопределённые записи не удаляются по возрасту. После `ready` клиенту даётся 60 секунд на первый attach. После attach клиент обновляет lease каждые 10 секунд, срок без успешного renew — 30 секунд. Проверки используют монотонное время в живом процессе; после рестарта применяется существующее восстановление точных run, а не доверие истёкшему timestamp как доказательству смерти.

Обрыв WebSocket, истечение lease, DELETE, действующий явный Stop или отзыв доступного runtime authority прекращают дальнейший ввод и запускают остановку точного принадлежащего session run. Обычная ротация service token действует в соответствии с существующим способом конфигурации/перезапуска, без обещания нового hot-reload. Очистка и сохранение используют действующие runtime/worker бюджеты; 30 секунд lease не означают 30 секунд на полный snapshot. Пока cleanup/save не подтверждены, capacity и profile ownership сохраняются.

## 6. Транспорт и persistent context

Владелец запускает Camoufox persistent context с существующими cookie/fingerprint/proxy и отключённой owner-side humanization для automation run. У его `context.browser` вызывается штатный Playwright `bind` **без host и port**: выбранный Playwright создаёт Unix pathname socket внутри собственного `/tmp` запуска. Существующий confinement уже сопоставляет этот `/tmp` с точным host `private_tmp_path` режима 0700. Raw TCP listener не создаётся; loopback сам по себе не является границей авторизации. Сохранить `HOME=/tmp`, `TMPDIR=/tmp` и действующее GeoIP mapping: его read-only mount занимает только `/tmp/.cache/camoufox/geoip`, а не всю `.cache`. Registry `/tmp/.cache/ms-playwright/b` содержит чувствительные launch options; проверить его доступность для записи, private permissions и umask 0077 до ready. Очищать только принадлежащие run descriptor/temporary tree после подтверждённого cleanup; Files к ним доступа не имеет.

Relay принимает private endpoint только от доверенного runner точного run, проверяет `/tmp`-relative компоненты и открывает родительскую директорию socket через `dirfd`/`O_DIRECTORY`/`O_NOFOLLOW`, начиная с принадлежащего run `private_tmp_path`. Проверяются basename, тип socket и неизменность owner tuple. Для короткого Linux pathname используется `/proc/self/fd/<parent_fd>/<basename>` с удержанием descriptor до завершения connect и проверкой длины пути; глубина физического host пути не переносится в `sun_path`. Это новая локальная адаптация, требующая приёмки на целевом runtime. При недоступном procfs/неверном пути — отказ, без TCP fallback. Пути от API-клиента, process-wide `chdir` и abstract sockets не используются. Граница отделяет другие host UID и другие confined runs; процессы того же host service UID и root входят в доверенную сторону, изоляция от них не обещается.

Для локального запуска Master соединяется с этим private socket. Для Worker используется отдельный outbound WSS relay существующего Worker agent к Master, по образцу ownership/lifetime manual relay. На стороне owner одно WebSocket text message преобразуется в UTF-8 JSON record с завершающим NUL; обратный поток разбирается инкрементально на NUL-delimited records, независимо от дробления/объединения socket reads. Сохраняются порядок, границы сообщений, конечные лимиты буферов и backpressure. Это новая узкая трасса: ни RFB, ни основной text-JSON command channel не выдаются за готовый Playwright tunnel. Worker не открывает публичный listener, не получает второй manager/базу профилей. Внутренний one-use grant короткоживущий, хранится хешем и связан с `(profile_id, run_id, worker_id, worker_boot_id, connection_generation)`; смена владельца/поколения закрывает старую трассу. Живые сообщения не переносятся на новый Worker. Сам Playwright pipe допускает несколько клиентов; единственного клиента обеспечивает durable admission и gateway Foxprofile.

PinProfit подключается `firefox.connect` и использует **ровно один существующий persistent context** из `browser.contexts`. Ноль или несколько контекстов — отказ и cleanup. Новая рабочая page создаётся внутри него. `browser.new_context`, `browser.new_page` (создающий контекст), повторный импорт cookie, Stealth и переопределение fingerprint/proxy запрещены в этом backend.

PinProfit закрывает только созданные им страницы, отсоединяет remote Browser client и завершает session через API. Вызов `context.close()` для заимствованного persistent context запрещён. В выбранном Playwright 1.62.0 публичный `close()` именно подключённого remote Browser завершает клиентское соединение; его допустимо использовать для этого detach. Это отличается от `context.close()` и закрытия owner-side Browser. Приёмка отдельно проверяет native disconnect и реакцию gateway: сам remote close отсоединяет клиента; Foxprofile затем запускает свой точный cleanup по потере канала, поэтому он не обязан ждать следующего DELETE.

Во время automation lease единая проверка в protected application/runtime admission отклоняет конкурирующие start/control через API, MCP, direct service и UI; PageController; открытие manual/noVNC; cookie/fingerprint helpers для остановленного профиля; изменение config/data и внешние sync/recovery операции, способные нарушить владение. Одного UI-ограничения недостаточно. Список/статус остаются доступны. Существующий явный Stop доступен principal с действующим разрешением остановки этого профиля, действует на точный run и инвалидирует lease; правило не сужается до administrator-only. Собственные доверенные stop/cleanup/snapshot/recovery операции session по точному owner tuple проходят внутреннюю проверку владения, чтобы gate не блокировал их завершение. Личные Files list/download разрешены в пределах §8; upload/delete отклоняются. Возобновления после reconnect и автоматического ручного handoff нет.

Новые service/Worker/relay credentials не передаются через browser argv, URL query или журналы. Уже существующая отдельная проблема profile proxy credentials в argv остаётся в TODO; этот контракт не объявляет её исправленной.

## 7. Ввод и проверка личности

После connect PinProfit синхронно вызывает `camoufox.humanize.attach` один раз на полученном async Browser/Context с `identity_os`; затем ожидает async действия как обычно. `typing.mistake_multiplier=0`: посимвольный ритм сохраняется, искусственные опечатки отключены. Ошибка attach, включая частично установленный marker, завершает session; продолжения с частично обёрнутым вводом нет.

Используются покрытые адаптером Locator click/fill/press и Keyboard.type/press, Mouse.move/wheel. Действия через ElementHandle, `keyboard.insert_text` и `dispatch_event` не считаются humanized и заменяются точечно в действующих сценариях. Чтение DOM не переписывается ради адаптера. Для contenteditable обеспечить отдельный последовательный ввод и чтение результата; не возвращаться незаметно к мгновенной вставке при ошибке. Unicode может доставляться адаптером по одному code point через insert_text — это не гарантия физических keydown для кириллицы/emoji. Удалённая задержка измеряется, совпадение моторики с видео и обнаруживаемость не обещаются.

До бизнес-действия PinProfit проверяет **текущий вошедший Pinterest-аккаунт** по authenticated account UI. Открытый публичный URL чужого профиля не доказывает вход. Отсутствие входа, несовпадение или неоднозначная проверка — остановка до побочного действия; ручной вход выполняется существующим личным интерфейсом Foxprofile после завершения automation session. Пароли и обход CAPTCHA в scope не входят.

## 8. Два разных файловых сценария

Автоматическая загрузка картинки PinProfit на Pinterest остаётся штатным `set_input_files` с локальным путём PinProfit. Playwright remote file-stream переносит байты на owner; общий host filesystem и ручная панель Files не нужны. Приёмка сравнивает фактические байты/хеш на целевой стороне.

Manual Files — отдельный change Foxprofile: личный пользователь, единая папка `<активный profile root>/Downloads`, HTTP(S), общий компонент Browser UI/noVNC wrapper, ручные list/upload/download/delete. Файлы активного Worker передаются через Master существующей outbound HTTPS топологией с новым точным file capability, не через Playwright/RFB или JSON с base64. В ходе automation lease личные list/download допустимы, upload/delete возвращают busy. После stop папка возвращается существующим profile snapshot; авария Worker не гарантирует возврат незакоммиченных файлов. Native picker доступен через уже существующий Camoufox noVNC; Chrome noVNC этим пакетом не добавляется.

## 9. Ошибки и повтор

HTTP 400 — некорректный запрос; 401/403 — нет текущей service authority; 404 — неизвестный/недоступный ID; 409 — занятость, конфликт request ID либо stale run; 422 — неподдержанный engine/version/identity; 503 — недоступный Worker/неготовый runtime. Машинный `code`, безопасное краткое сообщение и opaque request/session ID достаточны; endpoint tokens, cookie, proxy/password и argv/env в диагностике не печатаются. Клиент сохраняет различие setup/auth/busy/transport ошибок; ошибки Foxprofile никогда не включают legacy backend автоматически.

Действие «Опубликовать» имеет отдельную границу неопределённости. После возможной отправки на Pinterest отсутствие подтверждения сохраняет существующий Q=`in_progress` и требует ручной сверки; job не выполняет второй publish. Неопределённый Sheets write также не разрешает очищать Q без повторной проверки. Это защита конкретной строки контента, не обещание exactly-once Pinterest/Sheets и не новый журнал/очередь.

## 10. Порядок и проверка

1. Foxprofile: общий pinned runtime и automation API/relay, затем offline и отдельная live приёмка.
2. PinProfit: единый adapter, вкладка bindings, hooks всех трёх consumers, ввод и безопасная публикация; включение только после проверки owner/client матрицы.
3. Files: применяет тот же runtime pin и добавляет узкий native-download launch helper; отдельная приёмка UI/файлов на local и Worker. Логика Pinterest от Files не зависит.

Контрактные проверки: existing context/cookie/localStorage continuity; ожидаемый authenticated Pinterest username; один владелец при конкуренции; deadline/revocation/stale-generation; remote image bytes; один посимвольный ввод без двойного attach; неизвестный publish без повтора; обычная native загрузка с именем и сохранением после штатного stop/restart. На этапе подготовки ZIP выполнена только проверка спецификаций. Все перечисленные implementation/native/live проверки остаются `NOT RUN` до отдельного исполнения.
