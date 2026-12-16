# Архитектура Requester

> Связанные документы: [`DATA_MODEL.md`](DATA_MODEL.md) (модели и файлы), [`UI_SPEC.md`](UI_SPEC.md) (интерфейс), [`SCRIPTING.md`](SCRIPTING.md) (скрипты), [`DECISIONS.md`](DECISIONS.md) (почему так).

## 1. Слои

```
+--------------------------------------------------------------------+
| ui  (PySide6 QtWidgets/QtGui)                                      |
|  MainWindow, Sidebar, Workbench(tabs), RequestEditor,               |
|  ResponseViewer, Console, Runner, Dialogs, widgets                  |
+----------------------------^-------------------------+-------------+
                             | Qt-сигналы (queued)     | вызовы сервисов
+----------------------------+-------------------------v-------------+
| app  (только PySide6.QtCore)                                       |
|  AppContext, сервисы (Workspace/Request/Environment/History/...),   |
|  AsyncLoopThread + ExecutorBridge + Job, TabState, SessionState     |
+----------------------------^-------------------------+-------------+
                             | события (callback)      | вызовы
+----------------------------+-------------------------v-------------+
| core  (чистый Python, без Qt)                                      |
|  models, urlkit, variables, auth, prepare, http, cookies,           |
|  execution, scripting, runner, storage, history, secrets, events,   |
|  importers, exporters, codegen, settings                            |
+--------------------------------------------------------------------+
        ^
        |  cli (без Qt): `requester run ...` использует только core
```

Правила зависимостей (проверяются тестом `tests/architecture/test_layers.py`):

| Пакет | Может импортировать | Запрещено |
|---|---|---|
| `requester.core` | stdlib, сторонние не-Qt библиотеки, другие модули `core` | `PySide6`, `shiboken6`, `requester.app`, `requester.ui`, `requester.cli` |
| `requester.cli` | `requester.core` | Qt, `requester.app`, `requester.ui` |
| `requester.app` | `requester.core`, `PySide6.QtCore` | `PySide6.QtWidgets`, `PySide6.QtGui`, `requester.ui` |
| `requester.ui` | всё выше + `PySide6.*` | прямой доступ к `core.storage`, `core.http`, `core.history` (только через сервисы `app`) |
| `requester.main` | всё; Qt импортируется лениво | — |

## 2. Дерево пакетов

```
src/requester/
  __init__.py              # __version__
  __main__.py              # python -m requester -> main.main()
  main.py                  # argparse; подкоманда `run` -> cli без Qt; иначе запуск GUI
  core/
    errors.py              # RequesterError и иерархия
    models/                # pydantic-модели (DATA_MODEL.md §2)
    urlkit/                # разбор/сборка URL, query/path vars, кодирование
    variables/             # области видимости, резолвер, динамические переменные
    auth/                  # AuthHandler-ы + реестр: noauth, basic, bearer, apikey, digest, oauth2/, ...
    prepare/               # Request + контекст -> PreparedRequest
    http/                  # HttpTransport (протокол), реализация, ошибки, тайминги, редиректы
    cookies/               # CookieJar (RFC 6265) + персистентность
    execution/             # ExecutionPipeline: скрипты -> prepare -> send -> скрипты
    scripting/             # ScriptEngine, host-процесс, API pm
    runner/                # движок Collection Runner
    storage/               # репозитории воркспейса, атомарная запись, миграции
    history/               # история в SQLite
    secrets/               # SecretStore (keyring + запасной вариант)
    events/                # шина событий, модель консоли
    importers/             # postman/, curl/, openapi/, har/
    exporters/             # postman/, backup/
    codegen/               # генераторы сниппетов
    settings/              # загрузка/сохранение AppSettings
  app/
    context.py             # AppContext: сборка и время жизни сервисов
    paths.py               # каталоги (platformdirs), портативный режим
    logging_setup.py       # логирование, redaction-фильтр
    errors.py              # глобальный обработчик исключений (без виджетов; UI подписывается)
    executor.py            # AsyncLoopThread, ExecutorBridge, Job
    services/              # WorkspaceService, RequestService, EnvironmentService, HistoryService,
                           # SettingsService, CookieService, ConsoleService, RunnerService, ImportService
    state/                 # TabState, SessionState (черновики, открытые вкладки)
  ui/
    main_window.py
    shell/                 # header bar, левый icon rail, правая панель, status bar
    theme/                 # токены, генерация QSS, ThemeManager, gallery
    widgets/               # kv_table/, code_editor/, variables/, method_combo, split_button,
                           # popover, toast, empty_state, spinner
    workbench/             # TabManager, TabBar
    sidebar/               # collections/, environments/, history/
    request/               # RequestEditor и вкладки: params/, auth/, headers/, body/, scripts/, settings/
    response/              # ResponseViewer, popover-ы, test results
    collection_settings/   # вкладка настроек коллекции/папки
    environment_editor/    # вкладка окружения и Globals
    runner/  console/  settings/  import_export/  cookies/  codegen/  search/
    shortcuts.py           # ShortcutRegistry
  cli/
    run.py                 # `requester run`
    reporters/             # cli, json, junit
  resources/               # иконка приложения, словари для динамических переменных
tests/
  unit/  integration/  ui/  e2e/  architecture/  support/  fixtures/
```

## 3. Ответственность ключевых модулей

| Модуль | Ответственность | Публичный API (ориентир) |
|---|---|---|
| `core.models` | Все сериализуемые сущности | `Collection`, `Folder`, `Request`, `Environment`, `Variable`, `Auth`, `Body`, `RequestSettings`, `AppSettings`, `ResponseData`, `Timings`… |
| `core.urlkit` | Разбор URL с `{{vars}}`, синхронизация query, path vars, кодирование | `parse(raw) -> UrlParts`, `build(parts) -> str`, `sync_query(url) -> Url`, `encode(raw, mode)` (`mode`: `"auto"` \| `"none"`), `apply_raw_change(url, raw)`, `apply_query_change(url, query)`, `extract_path_variables(raw)`, `fill_path_variables(raw, values)`, `ensure_scheme(raw)`, `to_ascii_host(host)` |
| `core.variables` | Резолв `{{...}}` по областям, динамические переменные, список для автодополнения | `VariableContext`, `resolve(text, ctx) -> Resolved`, `list_variables(ctx)` |
| `core.auth` | Применение авторизации к подготовленному запросу; схема полей для UI | `AuthHandler` (протокол), `registry.get(type)` |
| `core.prepare` | Сборка финального запроса: наследование auth, резолв, авто-заголовки, тело | `prepare(request, chain, ctx, settings) -> PreparedRequest` |
| `core.http` | Отправка, редиректы, TLS, прокси, тайминги, нормализация ошибок | `HttpTransport.send(prepared, options=None, *, on_progress=None) -> ResponseData`, `close()`; `TransportOptions.from_settings(app, request_settings)` |
| `core.cookies` | Хранение и подстановка cookies | `CookieJar.cookie_header_for(url)`, `store_from_response(...)` |
| `core.execution` | Оркестрация одного выполнения запроса (с хуками для скриптов) | `ExecutionPipeline.execute(...) -> ExecutionResult` |
| `core.scripting` | Выполнение скриптов, API `pm` | `ScriptEngine.run(units, context, timeout) -> ScriptRunResult` |
| `core.runner` | Прогон коллекции | `CollectionRunner.run(config) -> AsyncIterator[RunnerEvent]` |
| `core.storage` | Чтение/запись воркспейса | `Workspace.open(path)`, `CollectionRepo`, `EnvironmentRepo`, `LocalStateRepo` |
| `core.events` | Потокобезопасная шина событий, кольцевой буфер консоли | `EventBus.publish(event)`, `subscribe(cb)` |
| `app.executor` | asyncio-цикл в отдельном потоке, доставка результатов в UI-поток | `ExecutorBridge.run(coro_factory) -> Job` |
| `app.services.*` | Команды над данными + Qt-сигналы об изменениях | `WorkspaceService.rename_item(...)`, сигнал `item_changed` |
**Реализация шины событий (T-019).** Типы событий — frozen-dataclass в `core/events/types.py`; чтобы не конфликтовать с `models.ScriptLog`, `errors.ScriptError` и builtin `Warning`, они названы `ScriptLogEvent`, `ScriptErrorEvent`, `WarningEvent`. События хранят реальные заголовки и URL (консоль показывает их), маскируются `__repr__` и всё, что уходит в logging (`core/events/redaction.py`; можно переиспользовать в `app/logging_setup.py`). `EventBus.publish` — из любого потока, колбэки в потоке публикации; мост в UI-поток и батчинг ~100 мс — в `ConsoleService` (T-023). `ConsoleBuffer` — потокобезопасное кольцо с монотонным `seq`; превью тела ответа в событии — 16 КБ.

**Реализация транспорта (T-013a, `requester.core.http`).** `HttpxTransport` (httpx2 + truststore, ADR-002) за протоколом `HttpTransport`; ядро: отправка, ответ, ошибки, отмена; редиректы, CA/mTLS, прокси, `download_to`, `NetworkInfo` и детальные тайминги — T-013b.
- Уходит ровно `PreparedRequest.headers` (порядок, регистр, дубликаты; метод как записан). Транспорт сам добавляет только отсутствующие `Host` и `Content-Length` (для POST/PUT/PATCH/QUERY без тела — `0`); `User-Agent`, `Accept`, `Accept-Encoding`, `Connection`, `Cookie` — дело `core.prepare`/`core.cookies`. Библиотека ничего не делает сама: нет cookie jar, нет Basic из userinfo URL и `.netrc`, нет env-прокси, нет редиректов (3xx возвращается как есть).
- `SentRequest` берётся из trace-событий httpcore2 (то, что передано сетевому слою); для HTTP/2 — имена в нижнем регистре, без `host`/`transfer-encoding`. `body_preview` — первые 16 КБ.
- `TransportOptions` (frozen dataclass): таймауты `timeout_ms` (общий, `asyncio.timeout`), `connect_timeout_ms`, `read_timeout_ms` (0 = нет), `verify_ssl`, `http_version`, `encode_url`, `max_response_size` (байты распакованного тела, 0 = нет; превышение — `TOO_LARGE`), а также поля T-013b (редиректы, CA, клиентские сертификаты, прокси, `download_to`). Секреты (passphrase, пароль прокси) — поля с `repr=False`. Пул клиентов — по `connection_key()` (таймауты и лимиты в ключ не входят).
- Отмена: `send` поднимает `RequestCancelled` — одновременно `TransportError(kind=CANCELLED)` и `asyncio.CancelledError`, поэтому задача остаётся отменённой (`Job.cancelled`), а код, различающий ошибки по `kind`, видит `CANCELLED`.
- Логи: логгеры `httpx2`/`httpcore2` зафиксированы на WARNING (на INFO/DEBUG они печатают URL и заголовки); сам транспорт логирует только метод и URL через `redact_url`.

## 4. Пайплайн отправки запроса

Поведение повторяет Postman. Шаги выполняются в `core.execution.ExecutionPipeline` в потоке `AsyncLoopThread`.

```
UI (главный поток)                app.RequestService            core.ExecutionPipeline (поток цикла)
------------------                ------------------            ------------------------------------
Ctrl+Enter
 -> TabState.draft (копия) ------> send(tab_state) -> Job -----> 1. Контекст: снимок областей переменных
                                                                    (globals, collection, environment,
                                                                    data, local), cookie jar, настройки
                                                                 2. Pre-request скрипты:
                                                                    коллекция -> папки (снаружи внутрь) -> запрос
                                                                    (могут менять переменные и запрос,
                                                                    вызвать skip_request)
                                                                 3. Наследование auth: запрос -> папки -> коллекция
                                                                 4. Резолв переменных: URL, query, path vars,
                                                                    заголовки, тело, поля auth
                                                                 5. Применение auth (OAuth2 может получить токен)
                                                                 6. Авто-заголовки (если не отключены) + Cookie из jar
                                                                 7. HttpTransport.send: таймауты, прокси, TLS,
                                                                    редиректы по настройкам запроса, тайминги
                                                                 8. Сохранение Set-Cookie в jar (если не отключено)
                                                                 9. Post-response скрипты:
                                                                    коллекция -> папки -> запрос; сбор тестов
                                                                10. Применение изменений переменных (current values),
                                                                    события в консоль
 <- сигнал Job.finished <-------- запись в историю <----------- ExecutionResult(response, tests, logs,
 ResponseViewer.show(result)       сохранение current values        script_errors, unresolved_vars, timings)
```

Правила:
- Ошибка в pre-request скрипте → запрос **не отправляется**, пользователь видит ошибку (как в Postman).
- Ошибка в post-response скрипте → ответ показывается, ошибка — в Test Results и консоли.
- Неразрешённые переменные остаются в тексте как `{{name}}`, запрос отправляется; предупреждение — в консоли, подсветка — красным в редакторе.
- Отмена (`Job.cancel()`) прерывает текущий шаг; если ответ уже получен — post-скрипты не выполняются.
- `ExecutionPipeline` не знает о Qt; хуки скриптов до T-052 — пустые.

## 5. Потоки и асинхронность

| Поток / процесс | Что делает | Что запрещено |
|---|---|---|
| Главный (Qt) | Виджеты, обработка ввода, лёгкие операции < 50 мс | Сеть, скрипты, SQLite-запросы истории, большие файлы, `time.sleep` |
| `AsyncLoopThread` (один на приложение) | asyncio-цикл: HTTP, пайплайн, раннер, OAuth-колбэки, блокирующий I/O через `loop.run_in_executor` | Любые обращения к QWidget |
| ScriptHost (отдельный процесс, пул 1–2) | Выполнение пользовательских скриптов; убивается по таймауту | — |
| Пул потоков executor-а | Блокирующий I/O: SQLite, запись файлов, парсинг больших ответов | Обращения к QWidget |

Мост:
- `ExecutorBridge.run(coro_factory) -> Job`; `Job(QObject)` с сигналами `started`, `progress(object)`, `finished(object)`, `failed(object)`, `cancelled()` и методом `cancel()`.
- Корутина передаётся в цикл через `asyncio.run_coroutine_threadsafe`; результат возвращается сигналом, который Qt доставляет в главный поток (queued connection, т. к. `Job` живёт в главном потоке).
- Результаты, уходящие в UI, — неизменяемые или скопированные объекты.
- Завершение приложения: отменить все `Job`, закрыть HTTP-сессии, остановить ScriptHost, дождаться потока цикла (таймаут 3 с).

## 6. Состояние UI

- **Источник истины для сохранённых данных** — сервисы `app.services` поверх `core.storage`. UI вызывает команды (`create_request`, `rename_item`, `move_item`, `delete_item`, `save_request`), сервис сохраняет на диск и испускает сигнал (`item_added`, `item_changed`, `item_removed`, `collection_reloaded`). Модели дерева и вкладки обновляются по сигналам.
- **TabState** (по одному на вкладку): `kind` (request / collection / folder / environment / globals / runner / example), `origin_ref` (id сохранённой сущности или `None` для нового), `draft` (глубокая копия модели), `is_dirty` (сравнение `draft` с сохранённой версией), `last_result`, `is_preview`, `ui_state` (выбранная под-вкладка, позиции скролла).
- **SessionState** — список открытых вкладок, активная вкладка, черновики; сохраняется в `.local/session.json` с debounce 1 с и при выходе (T-046).
- Undo/redo — только внутри текстовых полей (штатный Qt). Глобального undo нет (как в Postman); удаление защищено подтверждением и корзиной (T-087).

## 7. Хранилище

Подробно — [`DATA_MODEL.md`](DATA_MODEL.md) §3. Кратко:
- Воркспейс = папка: `collections/*.json`, `environments/*.json`, `globals.json`, `requester.workspace.json`.
- Локальное (не для git): `.local/` — current values, сессия, cookies, история (SQLite), токены, прогоны раннера.
- Секреты: keyring.
- Запись атомарная: `*.tmp` → `fsync` → `os.replace`; предыдущая версия → `*.bak`.
- Перед записью проверяется `mtime`: если файл изменён извне — конфликт, пользователю предлагается перезагрузить или перезаписать.

## 8. Ошибки

```
RequesterError
 +-- ValidationError          (некорректные данные модели/ввода)
 +-- StorageError             (чтение/запись воркспейса)
 |    +-- ConflictError       (файл изменён извне)
 |    +-- MigrationError
 +-- ImportError_             (импорт: формат не распознан, битый файл) — имя без конфликта со встроенным
 +-- TransportError(kind)     kind: DNS | CONNECT | TIMEOUT | TLS | PROXY | PROTOCOL | CANCELLED | TOO_LARGE | OTHER
 +-- AuthError                (не удалось применить auth, OAuth-ошибка)
 +-- ScriptError              (ошибка/таймаут скрипта; содержит строку и traceback)
 +-- RunnerError
```

- Каждая ошибка, видимая пользователю, имеет `user_message` (коротко, по-человечески) и `details` (технические подробности для консоли/кнопки «Details»).
- Необработанные исключения ловит глобальный обработчик (`sys.excepthook`, `threading.excepthook`, обработчик asyncio-цикла): лог + неблокирующий диалог «Something went wrong» с кнопкой «Copy details». Приложение не падает.

## 9. Логи и приватность

- `logging` stdlib; файл `<logs>/requester.log`, ротация 5 × 5 МБ; в dev-режиме — ещё и консоль.
- Redaction-фильтр маскирует значения `Authorization`, `Proxy-Authorization`, `Cookie`, `Set-Cookie`, параметров `token`, `access_token`, `client_secret`, `password`, а также значения секретных переменных (их список передаётся фильтру).
- В логах приложения нет тел запросов/ответов. Тела видны только в консоли приложения (в памяти) и в истории (с маскированием секретов).

## 10. Расширяемость (реестры)

| Реестр | Где | Как добавить элемент |
|---|---|---|
| Типы авторизации | `core.auth.registry` | Класс `AuthHandler` + `ui_schema()`; UI-форма строится автоматически |
| Генераторы кода | `core.codegen.registry` | Класс `CodeGenerator` с `id`, `label`, `language`, `options_schema`, `generate()` |
| Импортёры | `core.importers.registry` | `Importer.detect(data) -> confidence`, `import_(data) -> ImportResult` |
| Динамические переменные | `core.variables.dynamic` | Функция + описание + пример |
| Форматтеры ответа | `ui.response.formatters` | Форматтер по MIME-типу (JSON, XML, HTML, text, image, binary) |
| Сниппеты скриптов | `core.scripting.snippets` | Название + код |

## 11. Конфигурация и пути

| Что | Где (Windows, по умолчанию) |
|---|---|
| Настройки приложения `settings.json` | `%APPDATA%\Requester\settings.json` (`platformdirs.user_config_dir`) |
| Воркспейс по умолчанию | `%LOCALAPPDATA%\Requester\workspaces\default` (`user_data_dir`) |
| Логи | `%LOCALAPPDATA%\Requester\Logs` (`user_log_dir`) |
| Состояние окна | `settings.json` → `ui` (геометрия, сплиттеры) |
| Портативный режим | Если рядом с исполняемым файлом есть `portable.flag` или передан `--portable` — всё в `./data` |

Аргументы командной строки GUI: `--workspace PATH`, `--portable`, `--log-level LEVEL`, `--reset-ui`, `--version`.

## 12. CLI

`requester run ...` (T-072) использует `core.storage`/`core.importers`/`core.runner`/`core.execution` напрямую, без Qt и без `app`. `main.py` разбирает аргументы до импорта PySide6, поэтому CLI работает на машине без дисплея.
