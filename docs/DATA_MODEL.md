# Модель данных и форматы хранения

> Реализация моделей — T-004 (T-004a, T-004b), хранилище — T-017, импорт/экспорт Postman — T-021/T-060.
> Любое изменение формата файлов = новая версия схемы + миграция (§9) + обновление этого документа.

## 1. Общие соглашения

- Идентификаторы — UUID v4 строкой (`"3f2a9c1e-…"`).
- Время — ISO 8601 в UTC (`"2026-12-13T19:48:00Z"`).
- Ключи JSON — `snake_case`. Значения перечислений — строки в нижнем регистре.
- Порядок ключей в файлах стабильный (порядок полей модели), отступ 2 пробела, UTF-8 без BOM, `\n` в конце файла — чтобы диффы в git были чистыми.
- Поля со значением по умолчанию в файл не пишутся (`exclude_defaults`), кроме `schema`, `id`, `name`, `kind`.
- Неизвестные поля из импорта Postman сохраняются в `extras: dict` и возвращаются при экспорте (без потерь).
- Модели pydantic v2 изменяемые (UI редактирует копии `model_copy(deep=True)`), `extra="forbid"` для наших файлов.

## 2. Модели

### 2.1 Коллекция и элементы

```
Collection
  schema: "requester.collection/1"
  id: str
  name: str
  description: str = ""                 # Markdown
  auth: Auth = Auth(type="noauth")
  scripts: list[Script] = []
  variables: list[Variable] = []        # переменные коллекции (initial values)
  items: list[Folder | Request] = []    # дискриминатор: kind
  extras: dict = {}

Folder
  kind: "folder"
  id, name, description
  auth: Auth = Auth(type="inherit")
  scripts: list[Script] = []
  items: list[Folder | Request] = []
  extras: dict = {}

Request
  kind: "request"
  id, name, description
  method: str = "GET"                   # верхний регистр; допускается произвольный метод
  url: Url
  headers: list[Header] = []
  disabled_auto_headers: list[str] = [] # имена авто-заголовков, отключённых пользователем (в нижнем регистре)
  body: Body = Body()
  auth: Auth = Auth(type="inherit")
  scripts: list[Script] = []
  settings: RequestSettings = RequestSettings()
  examples: list[Example] = []
  extras: dict = {}
```

### 2.2 URL, параметры, заголовки

```
Url
  raw: str                              # как в строке URL, с {{vars}}; включает только enabled query-параметры
  query: list[QueryParam] = []          # источник истины для query, включая выключенные
  path_variables: list[PathVariable] = []

QueryParam:   key: str, value: str | None, description: str = "", enabled: bool = True
              # value=None означает "?flag" без "=" (Postman различает "?a" и "?a=")
PathVariable: key: str, value: str = "", description: str = ""
Header:       key: str, value: str, description: str = "", enabled: bool = True
```

Инварианты (обеспечивает `core.urlkit`):
- `raw` = база + `?` + enabled-параметры из `query` в их порядке (+ `#fragment`, если был).
- При ручном редактировании `raw` список `query` пересобирается: enabled-параметры — из `raw`, выключенные — сохраняются на прежних позициях.
- `path_variables` = все сегменты пути вида `:name` (в порядке появления); значения старых переменных с тем же именем сохраняются.

**Реализация urlkit (T-010).** `?` без параметров даёт одну пустую пару `("", None)`; URL без `?` — `query=None`; пустой набор включённых параметров убирает `?` при сборке. Имя path variable — весь сегмент после `:` (`:id.json` → `id.json`), `:` и `:{{var}}` переменными не считаются, дубликаты имён схлопываются. `fill_path_variables` вызывается после резолва переменных и до `encode`; `ensure_scheme` — на уже резолвленном URL. IDN — punycode по IDNA 2003 (stdlib-кодек `idna`; расхождение с браузерами только на `ß` и подобных). `{{...}}` — атомарные токены: `?`, `&`, `=`, `#`, `/`, `:` внутри них ничего не разделяют.
### 2.3 Тело

Как в Postman, данные всех режимов хранятся одновременно — переключение режима их не теряет.

```
Body
  mode: "none" | "raw" | "urlencoded" | "formdata" | "binary" = "none"
  raw: str = ""
  raw_language: "text" | "json" | "xml" | "html" | "javascript" = "json"
  urlencoded: list[KeyValue] = []
  formdata: list[FormField] = []
  binary_src: str | None = None         # путь к файлу (относительный — от рабочей папки, см. настройки)

KeyValue:  key, value, description = "", enabled = True
FormField: key, type: "text" | "file" = "text",
           value: str = "",             # для text
           src: list[str] = [],         # для file: один или несколько путей
           content_type: str | None = None,
           description = "", enabled = True
```

### 2.4 Авторизация

Конфигурации всех типов хранятся одновременно (переключение типа в UI не теряет значения).

```
Auth
  type: "noauth" | "inherit" | "basic" | "bearer" | "apikey" | "digest" | "oauth2"
        | "oauth1" | "awsv4" | "ntlm" | "jwt" | "unsupported"
  configs: dict[str, dict[str, str | bool | int]] = {}
  raw_postman: dict | None = None       # для type="unsupported": исходный объект auth из Postman
```

Поля конфигураций по типам (имена совпадают с ключами Postman там, где возможно):

| Тип | Поля |
|---|---|
| `basic` | `username`, `password` |
| `bearer` | `token` |
| `apikey` | `key`, `value`, `in`: `header` \| `query` |
| `digest` | `username`, `password`, `realm`, `nonce`, `algorithm`, `qop`, `nonce_count`, `client_nonce`, `opaque`, `disable_retry` |
| `oauth2` | `token_name`, `grant_type` (`authorization_code` \| `authorization_code_pkce` \| `implicit` \| `password` \| `client_credentials`), `auth_url`, `access_token_url`, `refresh_token_url`, `callback_url`, `use_browser`, `client_id`, `client_secret`, `scope`, `state`, `code_challenge_method`, `code_verifier`, `client_authentication` (`header` \| `body`), `username`, `password`, `header_prefix`, `add_token_to` (`header` \| `url`), `auto_refresh`, `extra_auth_params`, `extra_token_params` |
| `oauth1`, `awsv4`, `ntlm`, `jwt` | см. T-085 |

Секретные поля (`password`, `token`, `client_secret`, `value` у apikey и т. п.) при сохранении могут содержать `{{var}}`; литеральные секреты разрешены (как в Postman), но в UI предлагается вынести их в secret-переменную.

### 2.5 Скрипты

```
Script
  event: "prerequest" | "postresponse"
  language: "python" | "javascript"     # javascript — только импортированные из Postman, не выполняются
  code: str = ""
  enabled: bool = True                  # импортированные JS-скрипты — False
```

### 2.6 Переменные и окружения

```
Variable
  key: str
  value: str = ""                       # INITIAL value (хранится в файле, можно шарить)
  type: "default" | "secret" = "default"
  enabled: bool = True
  description: str = ""

Environment
  schema: "requester.environment/1"
  id, name
  variables: list[Variable] = []
  extras: dict = {}

Globals
  schema: "requester.globals/1"
  variables: list[Variable] = []
```

Current values хранятся отдельно — в `.local/state.json` (обычные) и в keyring (secret), см. §4.

### 2.7 Настройки запроса

```
RequestSettings                        # None = взять значение из настроек приложения
  http_version: "auto" | "http1" | "http2" = "auto"
  verify_ssl: bool | None = None
  follow_redirects: bool | None = None
  follow_original_method: bool = False
  follow_authorization_header: bool = False
  remove_referer_on_redirect: bool = False
  encode_url: bool = True
  disable_cookie_jar: bool = False
  max_redirects: int = 10
  timeout_ms: int | None = None        # 0 = без таймаута
```

### 2.8 Примеры (Examples)

```
Example
  id, name
  request: ExampleRequest               # method, url (Url), headers, body — снимок
  response: ExampleResponse             # status, reason, headers: list[Header], body: str, body_language

ExampleRequest:  method: str = "GET", url: Url, headers: list[Header] = [], body: Body = Body()
ExampleResponse: status: int, reason: str = "", headers: list[Header] = [], body: str = "",
                 body_language: "text" | "json" | "xml" | "html" | "javascript" = "text"
```

### 2.8.1 Реализация (`requester.core.models`, T-004a)

- Модели лежат в `src/requester/core/models/` (`collection`, `url`, `body`, `auth`, `scripts`, `variables`, `request_settings`, `example`), всё публичное реэкспортируется из `requester.core.models`.
- Поле JSON `schema` в Python называется `schema_` (иначе оно затеняет `BaseModel.schema`); `alias="schema"`, наружу всегда пишется `schema`. Конструировать можно и `Collection(schema=...)`, и `Collection(schema_=...)`.
- `to_json(model) -> str` и `from_json(text, model_type=None)`: без `model_type` тип определяется по ключу `schema` (`Collection`, `Environment`, `Globals`) или `kind` (`Folder`, `Request`); для остальных моделей тип указывается явно. Ошибки данных — `requester.core.errors.ValidationError` (в `details` — пути полей без значений, чтобы не светить секреты).
- Поля, которые пишутся всегда: `schema`, `id`, `name`, `kind` (набор `ALWAYS_DUMP` у модели); остальное — по правилу `exclude_defaults`. Поля без значения по умолчанию (`url`, `key`, `value` у `QueryParam`/`Header`/`KeyValue`, `type` у `Auth`, `event`/`language` у `Script`) пишутся всегда.
- Нормализация при присваивании и загрузке: `Request.method` (и `ExampleRequest.method`) приводится к верхнему регистру; `disabled_auto_headers` — к нижнему. `max_redirects >= 0`, `timeout_ms >= 0`.
- Значения по умолчанию `verify_ssl` и `follow_redirects` в `RequestSettings` — `None`; эффективные значения (SSL verify = `true`, follow redirects = `true`) задаёт `AppSettings` (§2.10).
- Обход дерева (`requester.core.models`): `iter_items(container)` — в глубину, родители перед детьми; `find_item(collection, id) -> (item, parent_chain) | None` (цепочка — папки от верхнего уровня до непосредственного родителя, без самой коллекции); `path_names(collection, item_or_id) -> list[str] | None` — имена от верхнего уровня до элемента, имя коллекции не включается.

### 2.9 Данные выполнения (не пишутся в воркспейс, кроме истории)

```
PreparedRequest
  method, url (финальная строка), headers: list[tuple[str, str]], body: BodyPayload,
  auto_headers: list[AutoHeader(name, value, enabled)], unresolved_variables: list[str],
  auth_source: str | None               # "Collection 'Petstore'" — для подсказки в UI

ResponseData
  status: int, reason: str, http_version: str
  headers: list[tuple[str, str]]        # порядок и дубликаты сохраняются
  body: bytes | None, body_file: str | None   # большой ответ/Send and Download — во временный файл
  body_size: int, body_size_compressed: int | None, headers_size: int
  content_type: str | None, charset: str | None
  timings: Timings
  network: NetworkInfo
  redirects: list[RedirectHop]          # url, status, headers каждого шага
  request_sent: SentRequest             # что реально ушло: метод, URL, все заголовки, превью тела
  cookies: list[CookieData]             # из Set-Cookie этого ответа

Timings (мс, None = неизвестно)
  prepare, dns, tcp, tls, request_sent, waiting (TTFB), download, process, total

NetworkInfo
  http_version, local_address, remote_address, tls_version, cipher,
  cert_subject_cn, cert_issuer_cn, cert_valid_from, cert_valid_to, cert_san: list[str]

TestResult:      name, status: "passed" | "failed" | "skipped", message: str | None, source: str
ScriptLog:       level: "log" | "info" | "warn" | "error", text: str, source: str, line: int | None
ExecutionResult: response: ResponseData | None, error: TransportError | None,
                 tests: list[TestResult], logs: list[ScriptLog], script_errors: list[ScriptErrorInfo],
                 variable_changes: VariableChanges, skipped: bool
```

### 2.9.1 Реализация (`requester.core.models.execution`, T-004b)

- Все модели §2.9 — pydantic v2 на базе `RequesterModel` (изменяемые, `extra="forbid"`); реэкспортируются из `requester.core.models`. В воркспейс не пишутся, но JSON-round-trip работает (`to_json` / `from_json(text, Model)`): `bytes` кодируются в base64, `headers` — списки пар `[имя, значение]` с сохранением порядка, регистра и дубликатов, время — `AwareDatetime` (ISO 8601 UTC).
- Типы, которые в схеме выше названы без полей:
  - `BodyPayload`: `kind: "none" | "bytes" | "file" | "multipart" = "none"`, `data: bytes`, `file_path: str | None` (бинарное тело потоком из файла), `boundary: str | None`, `parts: list[MultipartPart]`; `MultipartPart`: `name`, `filename`, `content_type`, `data: bytes`, `file_path` (часть из файла читается потоком).
  - `SentRequest`: `method`, `url`, `headers`, `body_preview: bytes` (начало тела), `body_size: int` (полный размер).
  - `RedirectHop`: `url`, `status`, `headers`.
  - `CookieData`: поля как в `.local/cookies.json` (§5): `name`, `value`, `domain = ""`, `host_only = True`, `path = "/"`, `expires`, `secure`, `http_only`, `same_site: "Lax" | "Strict" | "None" | None`, `created_at`.
  - `ScriptErrorInfo`: `source`, `type`, `message`, `line: int | None`, `traceback` (поле `errors` ответа ScriptHost, SCRIPTING.md §10).
  - `VariableChanges`: `globals`, `collection`, `environment`, `local`, каждое — `ScopeChanges(set: dict[str, str], unset: list[str])`. В Python поле `globals` называется `globals_` (alias `globals`, как `schema_`).
  - `Timings` и `NetworkInfo`: все поля необязательны (`None` = неизвестно); `NetworkInfo.cert_valid_from/to` — `AwareDatetime`.
- `PreparedRequest.headers` — **полный** список для отправки: он уже содержит включённые автоматические заголовки, а `auto_headers` нужен только UI (транспорт читает один `headers`), поэтому пайплайн не должен добавлять их второй раз. `Host` и `Content-Length` транспорт добавляет сам, даже если пользователь отключил их в UI (они обязательны для HTTP). `auth_source` — только для унаследованного auth. Версия для консоли и истории — `core.prepare.PrepareResult.display` (секреты замаскированы), не `PreparedRequest`.
- Обязательные поля: `PreparedRequest.url`, `ResponseData.status` и `ResponseData.request_sent`, `SentRequest.method/url`, `TestResult.name/status`, `ScriptLog.text`; остальное имеет значения по умолчанию.
- `ExecutionResult.error` — живое исключение `TransportError`: исключено из сериализации и из JSON Schema (в историю идут `kind` и сообщение); `model_copy(deep=True)` его копирует. `TestResult.__test__ = False`, чтобы pytest не принимал класс за тест.
- Поля `unresolved_vars` и `timings`, упомянутые в диаграмме ARCHITECTURE.md §4 для `ExecutionResult`, отдельно не дублируются: неразрешённые переменные — `PreparedRequest.unresolved_variables`, тайминги — `ResponseData.timings`.

- Заполнение `ResponseData` транспортом (T-013a): `http_version` — `"HTTP/1.1"` или `"HTTP/2"`; `content_type` — только тип без параметров, в нижнем регистре (`"text/html"`), `charset` — значение параметра как в ответе; `body_size` — размер после распаковки, `body_size_compressed` — размер на проводе (без chunked-обрамления), заполняется только если применена распаковка (gzip/deflate/br/zstd), иначе `None`; `headers_size` — оценка по разобранным заголовкам (статусная строка + заголовки HTTP/1.1); `Timings`: `prepare`, `request_sent`, `waiting`, `download`, `process`, `total` (`dns`/`tcp`/`tls` и `NetworkInfo` — T-013b); `cookies` транспорт не заполняет (разбор `Set-Cookie` — `core.cookies`, T-016); `redirects` пуст до T-013b.

### 2.10 Настройки приложения (`settings.json`)

```
AppSettings
  schema: "requester.settings/1"
  general:
    request_timeout_ms: int = 0                 # 0 = без таймаута (как в Postman)
    max_response_size_mb: int = 50              # больше — не загружать (ошибка TOO_LARGE)
    max_display_size_mb: int = 10               # больше — не показывать в редакторе, предложить сохранить
    verify_ssl: bool = True
    follow_redirects: bool = True
    send_no_cache_header: bool = True
    trim_keys_values: bool = False
    working_directory: str | None = None        # для относительных путей файлов в form-data/binary
    allow_reading_outside_working_dir: bool = True
    preview_tabs: bool = True
    autosave_drafts: bool = True
    script_timeout_ms: int = 10000
  editor:
    font_family: str = "Cascadia Mono"          # запасные: Consolas, monospace
    font_size: int = 12
    indent_size: int = 2
    indent_with_tabs: bool = False
    auto_close_brackets: bool = True
    word_wrap_response: bool = False
  appearance:
    theme: "dark" | "light" | "system" = "dark"
    ui_font_size: int = 13
    two_pane: bool = False
    language: str = "en"
  proxy:
    use_system_proxy: bool = True
    respect_env_vars: bool = True               # HTTP_PROXY / HTTPS_PROXY / NO_PROXY
    custom_enabled: bool = False
    custom_types: list["http" | "https"] = ["http", "https"]
    custom_host: str = "", custom_port: int = 8080
    custom_auth_enabled: bool = False, custom_username: str = ""   # пароль — в keyring
    bypass: list[str] = []
    pac_url: str | None = None                  # T-086
  certificates:
    use_os_trust_store: bool = True
    extra_ca_files: list[str] = []
    client_certs: list[ClientCert]              # host, port | None, crt_path, key_path, pfx_path; пароль — в keyring
  history:
    enabled: bool = True
    max_entries: int = 5000
    max_age_days: int = 90
    save_response_body: bool = True
    max_body_kb: int = 256
  console:
    max_entries: int = 5000
  ui:                                           # состояние окна, пишет приложение
    geometry: str | None, splitters: dict[str, list[int]], sidebar_page: str, sidebar_collapsed: bool
  recent_workspaces: list[str] = []
  last_workspace: str | None = None
```

### 2.10.1 Реализация (`requester.core.models.app_settings`, T-004b)

- `AppSettings` состоит из секций-моделей: `GeneralSettings` (`general`), `EditorSettings`, `AppearanceSettings`, `ProxySettings`, `CertificateSettings` (+ `ClientCert`), `HistorySettings`, `ConsoleSettings`, `UiState` (`ui`); все реэкспортируются из `requester.core.models`. Поле JSON `schema` в Python — `schema_` (как у других корневых моделей), всегда пишется.
- Значения по умолчанию — ровно из схемы выше, в частности `general.verify_ssl = True` и `general.follow_redirects = True` (эффективные значения для `RequestSettings.verify_ssl/follow_redirects = None`, §2.7), `max_redirects = 10` — в `RequestSettings`. Файл с настройками по умолчанию — только `{"schema": "requester.settings/1"}` (правило `exclude_defaults`, §1).
- Ограничения: размеры/таймауты/счётчики `>= 0`, размеры шрифтов и `indent_size >= 1`, порты `0..65535`; `theme` — `dark | light | system`; `custom_types` — `http | https`. Неизвестные ключи запрещены.
- `ClientCert`: `host`, `port: int | None`, `crt_path`, `key_path`, `pfx_path` (все пути необязательны); пароль/passphrase в модели нет — только keyring (§7). То же для пароля прокси.
- `ui.sidebar_page` по умолчанию `"collections"` (в спецификации тип `str` без значения; допустимые страницы определит UI-задача).
- `from_json(text)` без `model_type` тип `AppSettings` пока не определяет — читать настройки нужно как `from_json(text, AppSettings)` (storage-задача T-017/T-018 решит, нужна ли регистрация в автоопределении).

### 2.10.2 Загрузка и сохранение (`requester.core.settings`, `SettingsService`, T-006)

- `SettingsStore(path).load()` не бросает исключений: нет файла → значения по умолчанию (`created=True`, без предупреждения); файл нечитаем из-за ошибки ввода-вывода → значения по умолчанию + предупреждение, файл не трогается; файл битый (не JSON, не объект, неизвестные ключи, неверные значения, `schema` новее поддерживаемой или неизвестного вида) → файл переименовывается в `settings.json.bak` (предыдущий `.bak` перезаписывается), используются значения по умолчанию, `warning` содержит понятный текст (значения из файла в него не попадают). Секции файла по отдельности не «спасаются».
- Файл без ключа `schema` читается как текущая версия (значения по умолчанию заполняют остальное). Миграции — `core.settings.migrations.MIGRATIONS` (`{версия: функция dict -> dict}` для шага `N → N+1`); пока версия одна (`requester.settings/1`), реестр пуст.
- `save` — атомарная запись: `settings.json.tmp` → `fsync` → `replace`; при ошибке старый файл цел, `StorageError`. Формат — канонический `to_json` (только значения, отличающиеся от умолчаний; файл по умолчанию — `{"schema": "requester.settings/1"}`).
- `SettingsService(QObject)` (`app/services/settings_service.py`): `get()` — глубокая копия; `update(patch)` — вложенный patch в форме JSON (`{"appearance": {"theme": "light"}}`): словари сливаются по ключам, прочие значения (списки, скаляры, `None`) заменяют; невалидный patch → `ValidationError`, состояние не меняется; сигнал `changed(section)` — по одному разу для каждой реально изменившейся секции верхнего уровня (`general`, `editor`, `appearance`, `proxy`, `certificates`, `history`, `console`, `ui`, `recent_workspaces`, `last_workspace`) уже после применения; запись на диск — с debounce 300 мс (`flush()` / `close()` пишут сразу, `AppContext.close()` вызывает `close()`); ошибка записи логируется и приходит сигналом `save_failed(str)`, повтор при следующем изменении или `flush()`. `reset_section(name)` / `reset_ui()`; `load_warning` — проблема при старте для показа UI: битый файл и/или неудачная первая запись `settings.json` (сигнал `save_failed` в этот момент ещё некому слушать). При первом запуске (и после битого файла) `settings.json` создаётся сразу.

### 2.11 JSON Schema моделей (T-004b)

`uv run python -m requester.core.models.schema [OUT_DIR]` пишет `docs/schema/<имя>.json` (по умолчанию) — справочные JSON Schema (режим validation, имена по alias: `schema`, `globals`) для `collection`, `folder`, `request`, `example`, `environment`, `globals`, `settings`, `prepared_request`, `response`, `execution_result`. Файлы коммитятся; тест `test_committed_schemas_are_up_to_date` падает, если модели изменились, а схемы не перегенерированы.

## 3. Воркспейс на диске

```
<workspace>/
  requester.workspace.json        {"schema": "requester.workspace/1", "id", "name", "created_at",
                                   "collections_order": [id, ...], "environments_order": [id, ...]}
  collections/
    petstore-api--3f2a9c1e.json   # <slug имени>--<первые 8 символов id>.json
  environments/
    dev--8b12aa03.json
    prod--1c4f00de.json
  globals.json
  .local/                         # не для git; внутри собственный .gitignore со строкой "*"
    state.json                    # активное окружение, current values, раскрытые узлы дерева
    session.json                  # открытые вкладки и черновики (T-046)
    cookies.json                  # cookie jar (T-016)
    history.sqlite                # история (T-018)
    oauth_tokens.json             # метаданные токенов; значения — в keyring (T-056/T-058)
    runs/<collection-id>/<timestamp>.json   # результаты прогонов (T-070)
    trash/                        # удалённые элементы (T-087)
```

- Переименование коллекции меняет имя файла (slug), id остаётся.
- Воркспейс можно положить в git целиком: `.local/` исключается автоматически, секретов в файлах нет.

Пример файла коллекции:

```json
{
  "schema": "requester.collection/1",
  "id": "3f2a9c1e-5b7d-4c1a-9a51-0d7f3e2b8c10",
  "name": "Petstore API",
  "description": "Demo API",
  "auth": {"type": "bearer", "configs": {"bearer": {"token": "{{token}}"}}},
  "variables": [
    {"key": "baseUrl", "value": "https://petstore.example.com/v1"}
  ],
  "items": [
    {
      "kind": "folder",
      "id": "b1c2d3e4-0000-4000-8000-000000000001",
      "name": "pets",
      "items": [
        {
          "kind": "request",
          "id": "b1c2d3e4-0000-4000-8000-000000000002",
          "name": "Get pet",
          "method": "GET",
          "url": {
            "raw": "{{baseUrl}}/pets/:id?limit=10",
            "query": [
              {"key": "limit", "value": "10"},
              {"key": "debug", "value": "true", "enabled": false}
            ],
            "path_variables": [{"key": "id", "value": "42"}]
          },
          "headers": [{"key": "Accept", "value": "application/json"}]
        }
      ]
    }
  ]
}
```

`.local/state.json`:

```json
{
  "schema": "requester.local-state/1",
  "active_environment_id": "8b12aa03-…",
  "current_values": {
    "globals": {"userId": "7"},
    "environment:8b12aa03-…": {"baseUrl": "http://localhost:8080"},
    "collection:3f2a9c1e-…": {"page": "2"}
  },
  "secret_current": {"collection:3f2a9c1e-…": ["token"]},
  "tree_expanded": ["3f2a9c1e-…", "b1c2d3e4-…"],
  "cookie_allowlist": ["example.com"]
}
```

### 3.1 Реализация (`requester.core.storage`, T-017a)

- `Workspace.open(path)` / `Workspace.create(path, name)`; репозитории `ws.collections` (`CollectionRepo`), `ws.environments` (`EnvironmentRepo`), `ws.globals` (`GlobalsRepo`). `LocalStateRepo` и current values — T-017b (ниже, §4.1). `ws.ensure_local_dir()` создаёт `.local/` с `.gitignore` (`*`). Все методы синхронные, потокобезопасные (общий `RLock` воркспейса), без глобального состояния.
- Файл `requester.workspace.json` описан моделью `WorkspaceInfo` (`schema`, `id`, `name`, `created_at`, `collections_order`, `environments_order`; пустые списки порядка не пишутся, §1).
- Индекс репозитория — снимок `(id, name, файл, mtime_ns + size)` на момент `open`/`reload()`/собственной записи; сами модели читаются с диска при `get(id)` (каждый раз новый объект). `entries()` — порядок из `*_order`, не перечисленные в нём — в конце по имени.
- Запись: `<имя>.<pid>.tmp` → `fsync` → `os.replace`; перед заменой предыдущая версия копируется в `<файл>.bak` (сбой бэкапа запись не блокирует). Имя файла `<slug>--<8 символов id>.json`; при совпадении имени у другого id префикс id удлиняется (12, 16, … символов). Смена имени — запись в новый файл, старый становится `.bak` нового.
- Внешние изменения: если файл отличается от снимка (mtime или размер) или удалён, `get`/`save` бросают `ConflictError`; `reload()` пересканирует папку и возвращает `ExternalChanges(added, changed, removed)`; `save(..., overwrite=True)` перезаписывает чужую версию (она остаётся в `.bak`). Метаданные воркспейса (имя, порядок) при внешней правке подхватываются молча.
- Нечитаемые/невалидные файлы не мешают открыть воркспейс: попадают в `problems` (`LoadProblem`: `invalid`, `newer_version`, `duplicate`); текст ошибок не содержит значений из файла. Два файла с одним `id` — побеждает более новый по mtime, второй — `duplicate`.
- `Workspace.create` в существующей папке ничего не перезаписывает: `globals.json` пишется только если его нет, содержимое `collections/` и `environments/` не трогается (создание воркспейса поверх папки с потерянным `requester.workspace.json` сохраняет данные).
- `.bak` и целостность: предыдущая версия `.json`-файла становится `.bak` только если она парсится как JSON; повреждённая копия сохраняется как `<файл>.corrupt`, последний хороший `.bak` остаётся (в том числе при `overwrite=True` и при переименовании). `GlobalsRepo.save` отказывается перезаписывать повреждённый `globals.json` без `overwrite=True`.
- Первая запись файла, мигрированного из старого формата, дополнительно сохраняет оригинал как `<файл>.v<N>.bak` (N — старая версия); он не перезаписывается следующими сохранениями.
- `delete(id)` переносит все файлы с этим id (в том числе дубликаты) в `<файл>.deleted.bak` (последнее содержимое), скользящий `.bak` остаётся; до корзины (T-087) это единственный способ восстановления. Файлы `*.bak`, `*.corrupt`, `*.deleted.bak` сканированием не читаются.
- Переименование: если после записи нового файла не удалось убрать старый (например, он открыт другой программой на Windows), до следующего `reload()` на диске остаются два файла с одним id; при загрузке побеждает более новый, второй попадает в `problems` как `duplicate`.
- Слишком глубоко вложенный или огромный файл (`RecursionError`/`MemoryError` при разборе) — обычный `LoadProblem(invalid)`, воркспейс открывается.
- Файлы в `collections/` и `environments/` без расширения `.json` (`.bak`, `.tmp`) и скрытые (`.name.json`) игнорируются.

## 4. Переменные

### 4.1 Области видимости (узкая побеждает)

```
Global  <  Collection  <  Environment  <  Data (итерация раннера)  <  Local (только на время выполнения)
```

- Выключенная переменная (`enabled=false`) считается отсутствующей.
- Значение переменной = **current value**, если оно задано, иначе **initial value**.
- Скрипты читают и пишут current values. Initial value меняется только явно: в редакторе или кнопкой **Persist** («current → initial»). **Reset** — «initial → current».
- Current values обычных переменных — в `.local/state.json`; secret-переменных — в `SecretStore` (keyring, T-058).
- **Реализация (T-017b, `core.storage.LocalStateRepo`).** `LocalStateRepo(ws, secret_store=None, autosave=True)` — по одному на открытый `Workspace` (в `Workspace` не встроен). Файл `.local/state.json` (`requester.local-state/1`, версия объявляется через `ws.migrations.declare("local-state", 1)`): `active_environment_id`, `current_values` (`globals` / `environment:<id>` / `collection:<id>` → `{имя: значение}`), `secret_current` (только **имена** секретных current values по тем же ключам), `tree_expanded`, `cookie_allowlist` (список строк; нормализует `CookieAllowlist`).
  - API по областям (`VarScope.GLOBAL` — `owner_id=None`; `ENVIRONMENT`/`COLLECTION` — id владельца; `DATA`/`LOCAL`/`DYNAMIC` не хранятся → `ValidationError`): `get_current`, `set_current(..., secret=False)`, `unset_current`, `current_values`, `is_secret`, `reset(scope, owner, names=None)` (удаляет current values — снова действует initial; секреты удаляются и из `SecretStore`), `persist(scope, owner, names=None)` (current → initial в `Globals`/`Environment`/`Collection` через их репозитории; отсутствующие переменные создаются; возвращает `PersistResult(updated, skipped_secrets)`). **`persist` не переносит секреты в файлы воркспейса**: переменные с `type="secret"` и значения, записанные с `secret=True`, пропускаются.
  - Запись: каждое изменение сразу пишется атомарно (`.bak`, как в §3.1); `with repo.batch():` — одна запись на выходе; `autosave=False` — только по `flush()`. Если запись не удалась, `StorageError`, но изменение остаётся в памяти и уйдёт со следующим `flush()`. Внешние правки `state.json` не отслеживаются (файл принадлежит одному экземпляру приложения, побеждает последняя запись).
  - **Секреты.** `SecretStore` — протокол `get/set/delete(key)` (`key` = `requester/<workspace id>/<scope key>/<имя>`, значения в ключе нет). `set_current(secret=True)` кладёт значение в хранилище, в файл попадает только имя в `secret_current`; читается из хранилища лениво и кэшируется в памяти. **Без `SecretStore` (до T-058) секретные current values живут только в памяти сессии и на диск не пишутся** (после перезапуска они пусты; поздний `attach_secret_store` переносит их в хранилище). Сбой хранилища не роняет приложение: значение остаётся в памяти, в лог — только тип исключения. Значения секретов не попадают в `repr`, логи и тексты ошибок.
  - **Повреждённый файл**: приложение открывается, `repo.problem` = `LoadProblem(invalid)`; берётся `state.json.bak`, если он годен, иначе пустое состояние; при первой записи повреждённый файл сохраняется как `state.json.corrupt` (он не заменяет хороший `.bak`). **Файл новее известной версии** — читается, если укладывается в модель (`read_only=True`, `LoadProblem(newer_version)`, изменения живут только в памяти и не пишутся), иначе — игнорируется (`LoadProblem(newer_version)`, пустое состояние в памяти), файл не перезаписывается. Мигрированный файл при первой записи сохраняет оригинал как `state.json.v<N>.bak`.
- Local-переменные (`pm.variables.set`) временные: живут одно выполнение запроса при одиночной отправке или весь прогон раннера (как в Postman), на диск не пишутся.

### 4.2 Правила резолва

- Синтаксис `{{name}}`. Имя — любые символы, кроме `{` и `}`; пробелы не обрезаются (как в Postman).
- Значения могут содержать другие переменные — резолв рекурсивный, глубина ≤ 10; цикл → оставить как есть + предупреждение.
- Неразрешённая переменная остаётся в тексте буквально и попадает в `unresolved_variables`.
- Динамические переменные `{{$name}}` генерируют новое значение при каждом вхождении.
- Реализация — `core.variables` (T-011). Решения, которых нет в спецификации Postman (наши, с Postman не сверялись, кроме отмеченного):
  - **Дубликаты ключа в одной области:** побеждает первая *включённая* запись; выключенный дубликат никогда не скрывает включённый.
  - **`{{$name}}` и пользовательская переменная с тем же именем:** побеждает встроенная динамическая переменная. Неизвестное `$foo` ищется как обычная переменная, иначе попадает в `unresolved`.
  - **Вложенные ссылки** резолвятся по полному контексту (все области), а не только по области, где лежит значение.
  - **Глубина:** ссылка в исходном тексте — глубина 1; значение переменной, найденной на глубине *k*, раскрывается на глубине *k+1*. Цепочка ровно из 10 переменных резолвится; 11-я ссылка остаётся буквально + предупреждение `depth`.
  - **Предупреждения** (`Resolved.warnings`, без значений переменных — только имена): `cycle` (ссылка ведёт к переменной, которая уже раскрывается), `depth`, `limit` (исчерпан бюджет раскрытий: ≤ 20 000 раскрытий и ≤ 32 Mi символов подставленного текста на один вызов; защита от экспоненциального роста взаимных ссылок). Во всех случаях ссылка остаётся в тексте буквально и в `unresolved` не попадает. В `used` не попадают переменные, которые не были подставлены.
  - Раскрытие одной и той же нединамической переменной внутри одного вызова `resolve` переиспользуется; значения с `{{$...}}` не кэшируются (новое значение на каждое вхождение).
  - Значения секретных переменных подставляются в текст, но не попадают в `repr`, логи и тексты предупреждений/ошибок.
- Где применяется резолв: URL, ключи и значения query, значения path-переменных, ключи и значения заголовков, raw-тело, ключи и значения urlencoded/form-data, пути файлов в form-data и binary, все поля auth. В настройках запроса резолва нет.

### 4.3 Динамические переменные

Реализуются средствами stdlib (без Faker); словари — в `resources/`.

Обязательные (T-011): `$guid`, `$randomUUID`, `$timestamp` (Unix, сек), `$isoTimestamp`, `$randomInt` (0–1000), `$randomBoolean`, `$randomAlphaNumeric`, `$randomHexadecimal`, `$randomIP`, `$randomIPV6`, `$randomEmail`, `$randomFirstName`, `$randomLastName`, `$randomFullName`, `$randomUserName`, `$randomPhoneNumber`, `$randomUrl`, `$randomWord`, `$randomLoremSentence`, `$randomColor`.

Желательные: `$randomMACAddress`, `$randomPassword`, `$randomLocale`, `$randomUserAgent`, `$randomSemver`, `$randomNamePrefix`, `$randomNameSuffix`, `$randomExampleEmail`, `$randomCity`, `$randomStreetName`, `$randomStreetAddress`, `$randomCountry`, `$randomCountryCode`, `$randomLatitude`, `$randomLongitude`, `$randomHexColor`, `$randomDomainName`, `$randomDomainWord`, `$randomWords`, `$randomLoremWord`, `$randomLoremParagraph`, `$randomDateFuture`, `$randomDatePast`, `$randomDateRecent`, `$randomPrice`, `$randomCurrencyCode`, `$randomJobTitle`, `$randomCompanyName`, `$randomFileName`, `$randomFileExt`, `$randomMimeType`, `$randomProtocol`, `$randomAbbreviation`.

Форматы (наши решения; сверено с Postman только там, где указано «как в Postman»):

- `$randomAlphaNumeric`, `$randomHexadecimal` — **один** символ (как в Postman); hex в нижнем регистре.
- `$randomInt` — целое от 0 до 1000 включительно.
- `$timestamp` — Unix-время в секундах, `$isoTimestamp` и `$randomDate{Future,Past,Recent}` — ISO 8601 в UTC с миллисекундами и `Z` (`2026-12-14T10:30:45.123Z`), **не** JS-формат даты Postman. Future/Past — в пределах года, Recent — в пределах суток назад.
- `$guid` = `$randomUUID` — UUID v4. `$randomPhoneNumber` — `###-###-####`. `$randomIPV6` — 8 групп по 4 hex-символа.
- Генераторы не криптостойкие (в том числе `$randomPassword`): случайность и время внедряются (`DynamicSource`), что делает тесты детерминированными.

Каждая переменная имеет описание и пример — для автодополнения.

## 5. Cookies (`.local/cookies.json`)

```json
{"schema": "requester.cookies/1",
 "cookies": [{"name": "sid", "value": "abc", "domain": "example.com", "host_only": true,
              "path": "/", "expires": "2027-01-01T00:00:00Z", "secure": true,
              "http_only": true, "same_site": "Lax", "created_at": "…"}]}
```

- Реализация — `requester.core.cookies.CookieJar` (T-016). Для `host_only = true` `domain` — хост ответа; иначе значение атрибута `Domain` без ведущей точки, в нижнем регистре, IDN — punycode.
- Идентичность cookie — `(name, domain, path)`; при замене `created_at` сохраняется. Порядок в файле — порядок создания.
- Сессионные cookies (`expires = null`) тоже сохраняются; истёкшие в файл не пишутся и при загрузке отбрасываются.
- Запись атомарная (tmp в той же папке → fsync → replace). Файл более новой схемы → `MigrationError`; отдельные невалидные записи пропускаются с предупреждением в логе (без значений).
- Список доменов для скриптов (`cookie_allowlist`) лежит в `state.json` (§3), не в этом файле.
- При загрузке `domain` и `path` нормализуются так же, как при `upsert` (регистр, ведущая/хвостовая точка, `path` без `/` → `/`); записи с пустым именем или доменом отбрасываются.
- Лимиты против враждебных серверов: не более 180 cookies на домен и 3000 всего; при превышении сначала удаляются истёкшие, затем самые старые по `created_at`.
- Битый `cookies.json` (не JSON, неизвестная схема) → `StorageError`, схема новее → `MigrationError`: вызывающий код обязан обработать ошибку (работать с пустым jar и показать предупреждение) и не блокировать запуск приложения.
- Известное ограничение: списка публичных суффиксов (PSL) в зависимостях нет, поэтому атрибут `Domain` отклоняется эвристикой — одна метка (`com`) или короткий список типовых двухуровневых реестров (`co.uk`, `com.au`, …). Редкий суффикс вне списка (например, `pvt.k12.ma.us`) может быть принят как обычный домен.

## 6. История (`.local/history.sqlite`)

```sql
PRAGMA journal_mode = WAL;
CREATE TABLE history (
  id                     TEXT PRIMARY KEY,
  created_at             TEXT NOT NULL,       -- ISO UTC
  method                 TEXT NOT NULL,
  url                    TEXT NOT NULL,       -- резолвленный URL (секреты замаскированы)
  url_template           TEXT NOT NULL,       -- с {{vars}}
  status                 INTEGER,             -- NULL при ошибке
  error_kind             TEXT,
  error_message          TEXT,
  duration_ms            REAL,
  response_size          INTEGER,
  collection_id          TEXT,
  request_id             TEXT,
  environment_id         TEXT,
  request_json           TEXT NOT NULL,       -- снимок Request (секреты замаскированы)
  response_headers_json  TEXT,
  response_body          BLOB,                -- усечено до history.max_body_kb
  response_body_truncated INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX ix_history_created ON history(created_at DESC);
CREATE INDEX ix_history_url ON history(url);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);   -- версия схемы
```

### 6.1 Реализация (`requester.core.history`, T-018)

- Версия схемы — `meta.schema_version` (сейчас `1`); миграции — `core/history/schema.py`, каждый шаг в своей транзакции; база новее кода → `MigrationError`.
- `HistoryStore(path, settings, *, tz, clock)`: `add(entry, secrets=()) -> HistoryEntry` (сохранённая, замаскированная и усечённая копия), `get(id)`, `list_grouped_by_day(limit, offset, search) -> list[HistoryDayGroup]`, `count(search)`, `delete(id)`, `delete_day(date)`, `clear()`, `apply_retention()`, `update_settings()`, `close()`. `entry_from_result(...)` собирает `HistoryEntry` из `Request` и `ExecutionResult`.
- Потоки: методы синхронные и блокирующие; соединение открыто с `check_same_thread=False`, все операции под одним `RLock` — хранилище можно использовать из любых потоков (воркеры `run_blocking`), но не из UI-потока.
- `limit`/`offset` считаются в записях, а не в группах (день может продолжиться на следующей странице). «День» — календарный день в часовом поясе `tz` (по умолчанию системный). `search` — подстрока без учёта регистра (ASCII) по методу, URL, шаблону URL и статусу; несколько слов — через И.
- Политика хранения: при открытии, при смене настроек и каждые 100 вставок; `max_entries = 0` и `max_age_days = 0` — без ограничения; `max_body_kb = 0` — тело не хранится (пустое, `response_body_truncated = 1`); `save_response_body = false` — `response_body` равен `NULL`. Флаг `enabled` проверяет вызывающий сервис, хранилище пишет всё, что ему дали.
- Маскирование (`core/history/masking.py`): значения `Authorization`/`Proxy-Authorization`/`Cookie`/`Set-Cookie`, параметры `token`/`access_token`/`client_secret`/`password` (URL, query, urlencoded- и form-data-тело), секретные поля `auth.configs` (кроме чистых ссылок `{{var}}`), `auth.raw_postman` не сохраняется; плюс каждое вхождение переданных значений `secrets` (в обычном, JSON-экранированном и percent-encoded виде) в URL, снимке запроса, сообщении об ошибке, заголовках и теле ответа. Маскирование выполняется до усечения тела.

## 7. Секреты (keyring)

- Сервис: `Requester/<workspace-id>` (для настроек приложения — `Requester/app`).
- Ключ: `<scope>:<owner-id>:<name>`, например `env:8b12aa03-…:token`, `oauth2:<auth-config-id>:access_token`, `proxy:password`, `clientcert:<id>:passphrase`.
- Если keyring недоступен — запасное файловое хранилище `.local/secrets.json` с предупреждением в UI (T-058).

## 8. Маппинг Postman v2.1 → Requester

| Postman v2.1 | Requester | Примечание |
|---|---|---|
| `info._postman_id` | `Collection.id` | невалидный UUID → новый id, исходный — в `extras` |
| `info.name`, `info.description` | `name`, `description` | description бывает строкой или `{content, type}` |
| `info.schema` | — | определяет версию импортёра (v2.0 / v2.1) |
| `item[]` с вложенным `item[]` | `Folder` | |
| `item[]` с `request` | `Request` | `request` может быть строкой (URL) — тогда GET |
| `request.method` | `method` | |
| `request.url` (строка или `{raw, protocol, host[], port, path[], query[], variable[], hash}`) | `url.raw`, `url.query`, `url.path_variables` | `raw` пересобирается urlkit-ом при расхождении |
| `url.query[].disabled` | `QueryParam.enabled = not disabled` | |
| `url.variable[]` | `path_variables` | |
| `request.header[]` `{key, value, disabled, description}` | `headers` | header может быть строкой `"Key: Value"` (v2.0) |
| `body.mode = raw`, `body.options.raw.language` | `mode="raw"`, `raw_language` | |
| `body.urlencoded[]` | `urlencoded` | |
| `body.formdata[]` `{key, value, type, src, contentType, disabled}` | `formdata` | `src` бывает строкой или массивом |
| `body.file.src` | `binary_src` | |
| `body.graphql` `{query, variables}` | `mode="raw"`, `raw_language="json"`, тело `{"query": …, "variables": …}` | + предупреждение в отчёте импорта |
| `body.disabled` | `mode="none"` | |
| `auth` `{type, <type>: [{key, value, type}]}` | `Auth(type, configs[type] = {key: value})` | неизвестный тип → `unsupported` + `raw_postman` |
| `auth.type = "noauth"` | `noauth` | отсутствие `auth` у запроса/папки → `inherit`; у коллекции → `noauth` |
| `event[]` `{listen: prerequest \| test, script: {exec[], type}}` | `Script(event = prerequest \| postresponse, language="javascript", code="\n".join(exec), enabled=False)` | маркер `// [requester-python]` → восстановить Python (см. T-060) |
| `variable[]` (коллекции) | `Collection.variables` | `value` → initial value; `disabled` → `enabled=False` |
| `item.response[]` | `examples` | `originalRequest` → `request` |
| `protocolProfileBehavior` | `RequestSettings` | `followRedirects`, `followOriginalHttpMethod`, `followAuthorizationHeader`, `strictSSL` → `verify_ssl`, `maxRedirects`, `disableUrlEncoding` → `encode_url = not …`, `disableCookies`, `removeRefererHeaderOnRedirect`; прочее — в `extras` |
| Environment `{id, name, values[{key, value, type, enabled}], _postman_variable_scope: "environment"}` | `Environment` | `type: secret` → `secret`; `any`/`default` → `default` |
| Globals `{values[], _postman_variable_scope: "globals"}` | `Globals` | |

Типы auth Postman → наши: `apikey`, `basic`, `bearer`, `digest`, `oauth1`, `oauth2`, `awsv4`, `ntlm`, `jwt` — поддерживаются (последние четыре — после T-085, до этого импортируются как `unsupported` без потерь); `hawk`, `edgegrid`, `akamai`, `asap` — `unsupported`.

### 8.1 Реализация импорта (`requester.core.importers.postman`, T-021a/T-021b)

- Импортёры: `PostmanCollectionImporter` (`postman.collection`), `PostmanEnvironmentImporter`, `PostmanGlobalsImporter`; `default_registry()` собирается из `postman.IMPORTERS`. Версии v2.0 и v2.1 читаются одним кодом (строковые `url`/`header`/`request`, `variable[].id` вместо `key` принимаются в обеих). Collection v1 → `ImportError_` с советом экспортировать v2.1; `item` не список → `ImportError_`.
- **Куда уходит то, что не помещается в модель.** `extras` коллекции/папки/запроса зеркалит раскладку Postman: неизвестные ключи объекта лежат под своими именами, а остатки вложенных объектов — по тому же пути: `extras["request"]` (неизвестные ключи `request`, например `certificate`), `extras["request"]["url"|"body"|"auth"]`, `extras["info"]` (всё из `info`, кроме id/name/description: `schema`, `version`, `_exporter_id`, а также исходный невалидный `_postman_id`), `extras["protocolProfileBehavior"]` (ключи, которых нет в `RequestSettings`, и значения неверного типа), `extras["event"]` (события, у которых есть что-то кроме `listen` + `script.exec`: `disabled`, `script.src`…; `exec` вырезан — код в `scripts`), `extras["response"]` (список, параллельный `response[]`: cookies, `responseTime`…), `extras["id"]` (исходный невалидный или повторный id). Поля `variable` папки (в модели `Folder` переменных нет) — `extras["variable"]` + предупреждение. Строчные поля таблиц (`type`, `uuid`, `equals`) не сохраняются, `url.protocol/host/port/path/hash` при наличии `raw` тоже (они выводятся из `raw`); `description.type` отбрасывается.
- **Тело.** `graphql` → raw JSON `{"query", "variables"}` (`variables`-строка разбирается как JSON, иначе остаётся строкой), оригинал — в `extras["request"]["body"]["graphql"]` вместе с `mode: "graphql"`; `disabled: true` → `mode="none"`, данные остаются, `disabled`/исходный `mode` — в тех же extras; raw без `options.raw.language` — `text`; неизвестный язык/режим → `text`/`none` + исходное значение в extras.
- **URL.** Если есть `query[]`, он — источник истины (включая disabled), `raw` пересобирается `urlkit`; без `raw` он собирается из `protocol/host/port/path/hash`. `value: null` без `equals` → `?flag` (`value=None`), с `equals: true` → пустая строка.
- **Auth.** `basic`, `bearer`, `apikey`, `digest`, `oauth2` переносятся; ключи digest/oauth2 переводятся из camelCase в snake_case по таблице §2.4 (`accessTokenUrl` → `access_token_url`, `redirect_uri` → `callback_url`, `challengeAlgorithm` → `code_challenge_method`, `addTokenTo: queryParams` → `url`, `grant_type`: `authorization_code_with_pkce` → `authorization_code_pkce`, `password_credentials` → `password`); неизвестные ключи остаются под исходным именем, нескалярные значения — JSON-строкой. `oauth1`, `awsv4`, `ntlm`, `jwt`, `hawk`, `edgegrid`, `akamai`, `asap` и любые неизвестные типы → `unsupported` + `raw_postman` + предупреждение `UNSUPPORTED_AUTH` (четыре первых перейдут в поддерживаемые в T-085).
- **Скрипты.** JS всегда `enabled=False` + `SCRIPT_DISABLED` на каждое событие. Скрипт с первой строкой `// [requester-python]` восстанавливается как Python (префикс `// ` снимается), но **тоже `enabled=False`** и с предупреждением: файл из внешнего источника не должен сам начать исполнять код; пользователь включает скрипт вручную.
- **Файлы.** Поле form-data типа `file` без `src` (и `body.file` без `src`) → `MISSING_FILE`; существование путей на диске импорт не проверяет.
- **Идентификаторы.** Валидный и ещё не занятый UUID сохраняется; отсутствующий — новый без предупреждения; невалидный/повторный — новый + `INVALID_ID` + оригинал в `extras["id"]`.
- **Пределы.** Обход дерева итеративный; вложенность папок > `MAX_FOLDER_DEPTH` (32) → `ImportError_` (рекурсивные модели pydantic сериализуются лишь до ~45 уровней). Одиночные суррогаты (`"\ud800"`) в строках и ключах заменяются на U+FFFD с предупреждением `VALUE_CONVERTED`. Отчёт хранит не более 500 предупреждений и 500 ошибок на список; значения (заголовки, токены, тела, значения переменных) в отчёт, ошибки и логи не попадают.

## 9. Версионирование и миграции

- Каждый файл содержит `schema: "requester.<kind>/<N>"`.
- Реестр миграций `core.storage.migrations`: функции `migrate_<kind>_<N>_to_<N+1>(data: dict) -> dict`.
- При открытии воркспейса файлы старых версий мигрируются в памяти; при первой записи сохраняются в новой версии, старый файл — в `*.bak`.
- Файл более новой версии, чем знает приложение, открывается только на чтение с предупреждением (если он всё ещё укладывается в текущую модель; иначе — `LoadProblem(invalid)`). Для `requester.workspace.json` новее известной версии — весь воркспейс только для чтения.
- Реализация: `MigrationRegistry` (`register(kind, from_version)`, `migrate`), общий экземпляр `MIGRATIONS`; шаги не должны вставлять в ошибки значения из файла. Версии «kind» — `workspace`, `collection`, `environment`, `globals` (`local-state` объявляет `LocalStateRepo` через `declare`, T-017b).
- Изменение формата без миграции и теста на неё не принимается (DoD).
