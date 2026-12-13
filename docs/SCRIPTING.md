# Скрипты и тесты (Python-аналог `pm.*`)

> Реализация: T-050 (движок), T-051 (API), T-052 (интеграция в пайплайн), T-053/T-054 (UI), T-092 (конвертер JS→Python).
> Решение «Python вместо JavaScript» — ADR-003.

## 1. Принципы

1. Скрипты пишутся на **Python 3.14**. Объект `pm` повторяет структуру Postman: `pm.environment`, `pm.request`, `pm.response`, `pm.test`, `pm.expect`, `pm.send_request`…
2. Основные имена — `snake_case`; для лёгкой миграции есть **camelCase-алиасы** самых частых членов (`pm.collectionVariables`, `pm.iterationData`, `pm.sendRequest`, `pm.response.responseTime`, `pm.execution.setNextRequest`, `pm.variables.replaceIn`).
3. Скрипты выполняются в **отдельном процессе** (ScriptHost) с таймаутом; зависший скрипт убивается, UI не страдает.
4. Это изоляция от зависаний, а не песочница безопасности: скрипт — код самого пользователя, ему доступна вся stdlib. Сторонние пакеты — только те, что поставляются с приложением.
5. Импортированные из Postman JS-скрипты хранятся как текст (`language="javascript"`, `enabled=False`) и не выполняются.

## 2. Порядок выполнения

Как в Postman:

```
Pre-request:   коллекция -> папка (внешняя) -> ... -> папка (внутренняя) -> запрос
               -> [отправка запроса]
Post-response: коллекция -> папка (внешняя) -> ... -> папка (внутренняя) -> запрос
```

- Все скрипты одного события выполняются в **одном** процессе последовательно и видят изменения друг друга (переменные, `pm.request`).
- Ошибка в pre-request скрипте останавливает цепочку; запрос **не отправляется**; ошибка — в Test Results и консоли.
- Ошибка в post-response скрипте останавливает оставшиеся post-скрипты этого запроса; ответ показывается.
- `pm.execution.skip_request()` в pre-request — запрос не отправляется, post-скрипты не выполняются (в раннере — переход к следующему).

## 3. Изоляция и лимиты

| Параметр | Значение |
|---|---|
| Процесс | ScriptHost: `python -I -m requester.core.scripting.host` (в собранном `.exe` — `multiprocessing` со `spawn` и `freeze_support`) |
| Протокол | JSON Lines по stdin/stdout (§10) |
| Таймаут | `general.script_timeout_ms` (по умолчанию 10 000 мс) на одно событие (вся цепочка pre или post) |
| При таймауте | процесс убивается, поднимается новый; ошибка `ScriptError("Script timed out after 10000 ms")` |
| Пул | 1 «тёплый» процесс; при параллельной отправке из нескольких вкладок — до 2 |
| Вывод | `print()` и `console.*` → консоль приложения (уровень `log` для `print`) |
| Предзагружено в глобальное пространство | `pm`, `console`, `json`, `re`, `time`, `datetime`, `uuid`, `base64`, `hashlib`, `hmac`, `random`, `math`, `urllib` (с уже импортированным `urllib.parse`) |
| Объём данных | тело ответа передаётся в процесс целиком до `max_display_size_mb`; больше — `pm.response.text()` возвращает усечённые данные + предупреждение |

## 4. Справочник API

### 4.1 Переменные

```python
pm.globals                  # VariableScope — Globals
pm.collection_variables     # VariableScope — переменные коллекции   (alias: pm.collectionVariables)
pm.environment              # VariableScope — активное окружение (если нет — запись даёт предупреждение)
pm.iteration_data           # ReadOnlyScope — данные итерации раннера (alias: pm.iterationData)
pm.variables                # LocalScope    — local + резолв по всем областям
```

| Метод `VariableScope` | Описание |
|---|---|
| `get(name, default=None) -> str \| None` | Current value (если нет — initial) |
| `set(name, value)` | Установить current value (значение приводится к `str`; `dict`/`list` → JSON) |
| `unset(name)` | Удалить current value (и переменную, если её не было в файле) |
| `has(name) -> bool` | Есть ли включённая переменная |
| `clear()` | Удалить все current values области |
| `to_object() -> dict[str, str]` | Все переменные области (alias: `toObject`) |
| `replace_in(text) -> str` | Подставить переменные (по всем областям) (alias: `replaceIn`) |

`pm.variables.get(name)` ищет по всем областям с учётом приоритета (DATA_MODEL.md §4.1); `pm.variables.set(name, value)` пишет в **local**-область: живёт до конца выполнения запроса, а в раннере — до конца прогона, на диск не пишется.

### 4.2 Запрос — `pm.request`

Доступен в pre-request (изменяемый) и post-response (только чтение, то, что реально ушло).

| Член | Описание |
|---|---|
| `pm.request.method` | `str`, можно присвоить |
| `pm.request.url` | объект `Url`: `str(pm.request.url)`, `.host`, `.path`, `.query` (список `QueryParam` с `.add(key, value)`, `.upsert`, `.remove`, `.get`), можно присвоить строку |
| `pm.request.headers` | `HeaderList`: `.get(name)`, `.has(name)`, `.add(key, value)`, `.upsert(key, value)`, `.remove(name)`, `.to_object()` |
| `pm.request.body` | объект `Body`: `.mode`, `.raw` (строка), `.urlencoded`, `.formdata`; присвоение `pm.request.body.raw = json.dumps(...)` |
| `pm.request.auth` | текущий объект авторизации (чтение; `pm.request.auth.type`) |
| `pm.request.name`, `pm.request.id` | имя и id запроса |

### 4.3 Ответ — `pm.response` (только post-response)

| Член | Описание |
|---|---|
| `pm.response.code` | `int`, статус |
| `pm.response.status` | `str`, reason phrase (`"OK"`) |
| `pm.response.headers` | `HeaderList` (только чтение) |
| `pm.response.cookies` | `CookieList`: `.get(name)`, `.has(name)`, `.to_object()` |
| `pm.response.text()` | тело строкой |
| `pm.response.json()` | `json.loads` тела; ошибка разбора → `AssertionError` с понятным текстом при использовании в тесте |
| `pm.response.bytes()` | сырые байты |
| `pm.response.response_time` | мс (alias: `responseTime`) |
| `pm.response.response_size` | байт (alias: `responseSize`) |
| `pm.response.to` | цепочка проверок: `.to.have.status(200)`, `.to.have.header("Content-Type")`, `.to.have.header("Content-Type", "application/json")`, `.to.have.body("text")`, `.to.have.json_body("data.items")` (alias `jsonBody`), `.to.be.ok` (2xx), `.to.be.success`, `.to.be.client_error`, `.to.be.server_error`, `.to.be.json`, `.to.not_.have.status(500)` |

### 4.4 Тесты — `pm.test`

```python
# Форма-декоратор (рекомендуется): функция выполняется сразу
@pm.test("Status code is 200")
def _():
    pm.response.to.have.status(200)

# Форма с функцией/лямбдой (как в Postman)
pm.test("Has id", lambda: pm.expect(pm.response.json()).to.have.property("id"))

# Пропущенный тест
pm.test.skip("Not ready yet", lambda: None)
```

- Тест **прошёл**, если функция завершилась без исключения; **не прошёл** при любом исключении (`AssertionError` — сообщение как есть; иное — `TypeName: message`).
- Обычный `assert` внутри теста работает.
- Результаты: имя, статус (passed/failed/skipped), сообщение, источник (уровень + событие).

### 4.5 `pm.expect` — chai-подобный DSL

Слова-связки (ничего не делают, для читаемости): `to`, `be`, `been`, `is_`, `that`, `which`, `and_`, `has`, `have`, `with_`, `at`, `of`, `same`.
Отрицание: `.not_`. Глубокое сравнение: `.deep`.

| Утверждение | Пример |
|---|---|
| `equal(v)` / `eql(v)` (глубокое) | `pm.expect(code).to.equal(200)` |
| `above(n)` / `below(n)` / `least(n)` / `most(n)` / `within(a, b)` | `pm.expect(t).to.be.below(500)` |
| `a(type)` / `an(type)` — `"string"`, `"number"`, `"object"`, `"array"`, `"boolean"`, `"null"` или Python-тип | `pm.expect(v).to.be.a("string")` |
| `include(x)` / `contain(x)` | `pm.expect(items).to.include("a")` |
| `property(name[, value])` | `pm.expect(obj).to.have.property("id", 42)` |
| `keys(*names)` / `all.keys(...)` / `any.keys(...)` | `pm.expect(obj).to.have.all.keys("id", "name")` |
| `length(n)` / `lengthOf(n)` | `pm.expect(arr).to.have.length(3)` |
| `match(regex)` | `pm.expect(s).to.match(r"^\d+$")` |
| `one_of(list)` (alias `oneOf`) | `pm.expect(code).to.be.one_of([200, 201])` |
| `ok`, `true`, `false`, `null`, `empty`, `exist` (свойства) | `pm.expect(flag).to.be.true` |
| `json_schema(schema)` (alias `jsonSchema`) | проверка JSON Schema (минимальный валидатор без зависимостей: type, required, properties, items, enum, min/max) |

Ошибка утверждения — `AssertionError` с текстом в стиле chai: `expected 404 to equal 200`.

### 4.6 Отправка запросов — `pm.send_request` (alias `sendRequest`)

```python
res = pm.send_request("https://api.example.com/health")          # GET, синхронно, возвращает Response

res = pm.send_request({
    "url": pm.variables.replace_in("{{authUrl}}/token"),
    "method": "POST",
    "header": {"Content-Type": "application/x-www-form-urlencoded"},
    "body": {"mode": "urlencoded", "urlencoded": [
        {"key": "grant_type", "value": "client_credentials"},
    ]},
})
pm.environment.set("token", res.json()["access_token"])

# Postman-совместимый вызов с колбэком (err, res)
def on_done(err, res):
    if err:
        console.error(err)
    else:
        pm.environment.set("token", res.json()["access_token"])
pm.send_request(req, on_done)
```

- Используются настройки приложения (прокси, сертификаты, SSL, таймаут). Cookie jar — общий.
- Запрос выполняется в процессе ScriptHost и попадает в консоль как отдельная запись.
- Возвращаемый объект имеет тот же интерфейс, что `pm.response`.

### 4.7 Cookies — `pm.cookies`

| Член | Описание |
|---|---|
| `pm.cookies.get(name)`, `.has(name)`, `.to_object()` | cookies текущего ответа |
| `pm.cookies.jar()` | доступ к cookie jar для доменов из allowlist (менеджер cookies → Domains Allowlist) |
| `jar.get(url, name)`, `jar.get_all(url)`, `jar.set(url, name, value, **attrs)`, `jar.unset(url, name)`, `jar.clear(url)` | синхронные (в Postman — с колбэками; колбэк-форма тоже поддерживается последним аргументом) |

### 4.8 Информация и управление выполнением

| Член | Описание |
|---|---|
| `pm.info.event_name` | `"prerequest"` / `"postresponse"` (alias `eventName`; в Postman — `"test"`) |
| `pm.info.iteration`, `pm.info.iteration_count` | номер итерации раннера (с 0) и их число |
| `pm.info.request_name`, `pm.info.request_id` | имя и id запроса |
| `pm.execution.location` | список имён: коллекция, папки, запрос; `.current` — уровень текущего скрипта |
| `pm.execution.skip_request()` | только pre-request (alias `skipRequest`) |
| `pm.execution.set_next_request(name_or_id \| None)` | только в раннере; `None` — остановить прогон (alias `setNextRequest`) |

### 4.9 Консоль

`console.log(*args)`, `console.info`, `console.warn`, `console.error` (alias `console.warning`); `print(...)` = `console.log`. Аргументы-объекты выводятся как JSON (с отступами в раскрытом виде).

## 5. Примеры

### 5.1 Подпись запроса HMAC (pre-request, коллекция)

```python
ts = str(int(time.time()))
body = pm.request.body.raw or ""
secret = pm.environment.get("apiSecret")
sig = hmac.new(secret.encode(), (ts + body).encode(), hashlib.sha256).hexdigest()
pm.request.headers.upsert("X-Timestamp", ts)
pm.request.headers.upsert("X-Signature", sig)
```

### 5.2 Сохранение токена после логина (post-response)

```python
@pm.test("Login succeeded")
def _():
    pm.response.to.have.status(200)
    data = pm.response.json()
    pm.expect(data).to.have.property("token")
    pm.environment.set("token", data["token"])
```

### 5.3 Проверки ответа

```python
data = pm.response.json()

@pm.test("Response time is less than 500 ms")
def _():
    pm.expect(pm.response.response_time).to.be.below(500)

@pm.test("Items are not empty and have ids")
def _():
    pm.expect(data["items"]).to.not_.be.empty
    for item in data["items"]:
        pm.expect(item).to.have.property("id")
```

### 5.4 Управление раннером

```python
if pm.response.json().get("next_page") is None:
    pm.execution.set_next_request(None)      # закончить прогон
else:
    pm.execution.set_next_request("Get page")
```

## 6. Отличия от Postman

| Postman (JS) | Requester (Python) | Почему |
|---|---|---|
| `pm.expect(x).to.not.equal(y)` | `pm.expect(x).to.not_.equal(y)` | `not` — ключевое слово Python |
| `pm.test("n", function () {...})` | `@pm.test("n")` + `def _(): ...` | многострочные лямбды в Python невозможны |
| `pm.info.eventName == "test"` | `"postresponse"` | терминология Postman v11 (Post-response) |
| Колбэки в `pm.sendRequest` | синхронный возврат (колбэк тоже поддержан) | проще в Python |
| `require('lodash')`, `require('moment')`, `CryptoJS`, `atob/btoa`, `xml2Json`, `cheerio` | stdlib: `json`, `datetime`, `hashlib`/`hmac`, `base64`, `xml.etree.ElementTree` | без JS-рантайма |
| `pm.visualizer` | нет | вне scope |
| `pm.vault` | `pm.environment` с secret-переменными | секреты в keyring |

## 7. Шпаргалка миграции JS → Python

| Postman JS | Requester Python |
|---|---|
| `pm.environment.set("t", jsonData.token);` | `pm.environment.set("t", data["token"])` |
| `var jsonData = pm.response.json();` | `data = pm.response.json()` |
| `pm.test("200", function () { pm.response.to.have.status(200); });` | `@pm.test("200")`<br>`def _(): pm.response.to.have.status(200)` |
| `pm.expect(jsonData.value).to.eql(100);` | `pm.expect(data["value"]).to.eql(100)` |
| `pm.expect(pm.response.text()).to.include("ok");` | `pm.expect(pm.response.text()).to.include("ok")` |
| `pm.expect(pm.response.responseTime).to.be.below(200);` | `pm.expect(pm.response.response_time).to.be.below(200)` |
| `pm.response.to.have.header("Content-Type");` | `pm.response.to.have.header("Content-Type")` |
| `pm.collectionVariables.get("x")` | `pm.collection_variables.get("x")` (или `pm.collectionVariables.get`) |
| `postman.setNextRequest("Login");` | `pm.execution.set_next_request("Login")` |
| `pm.sendRequest(url, (err, res) => {...})` | `res = pm.send_request(url)` |
| `CryptoJS.HmacSHA256(msg, key).toString()` | `hmac.new(key.encode(), msg.encode(), hashlib.sha256).hexdigest()` |
| `btoa(s)` / `atob(s)` | `base64.b64encode(s.encode()).decode()` / `base64.b64decode(s).decode()` |
| `moment().toISOString()` | `datetime.datetime.now(datetime.UTC).isoformat()` |
| `_.random(1, 10)` | `random.randint(1, 10)` |
| `console.log(x)` | `console.log(x)` или `print(x)` |

## 8. Сниппеты (панель Snippets)

1. Get an environment variable
2. Get a global variable
3. Get a variable
4. Get a collection variable
5. Set an environment variable
6. Set a global variable
7. Set a collection variable
8. Clear an environment variable
9. Clear a global variable
10. Send a request
11. Status code: Code is 200
12. Response body: Contains string
13. Response body: JSON value check
14. Response body: Is equal to a string
15. Response headers: Content-Type header check
16. Response time is less than 200ms
17. Status code: Successful POST request
18. Status code: Code name has string
19. Response body: Convert XML body to a Python dict
20. Use JSON Schema validation
21. Save value from response to environment

Каждый сниппет вставляется в позицию курсора с корректным отступом.

## 9. Ошибки

| Ситуация | Что видит пользователь |
|---|---|
| `SyntaxError` | Test Results: «There was an error in evaluating the Pre-request Script: SyntaxError: invalid syntax (Get pet / Pre-request, line 3)»; консоль — то же + traceback |
| Исключение во время выполнения | то же с типом и сообщением; номер строки — строка пользовательского кода (кадры движка из traceback убраны) |
| Таймаут | «Script timed out after 10000 ms» |
| `pm.environment.set` без активного окружения | предупреждение в консоли, значение не сохраняется (как в Postman) |
| Неподдерживаемый член (например `pm.visualizer`) | `AttributeError` с подсказкой «pm.visualizer is not supported in Requester» |

## 10. Протокол ScriptHost (для T-050)

JSON Lines (одна JSON-строка — одно сообщение), UTF-8.

Запрос от приложения:
```json
{"id": "run-17", "type": "run",
 "event": "prerequest",
 "units": [{"source": "Petstore API / Pre-request", "code": "..."},
           {"source": "Get pet / Pre-request", "code": "..."}],
 "context": {
   "variables": {"globals": {...}, "collection": {...}, "environment": {...} | null,
                 "data": {...}, "local": {...}},
   "secret_names": ["token"],
   "request": {"id": "...", "name": "Get pet", "method": "GET", "url": "...", "headers": [[k, v]], "body": {...}, "auth": {...}},
   "response": null | {"code": 200, "status": "OK", "headers": [[k, v]], "body_b64": "...", "response_time": 123, "response_size": 456},
   "cookies": [...], "cookie_allowlist": ["example.com"],
   "info": {"iteration": 0, "iteration_count": 1, "request_name": "Get pet", "request_id": "...", "location": ["Petstore API", "pets", "Get pet"]},
   "transport_options": {...}
 },
 "timeout_ms": 10000}
```

Ответ ScriptHost:
```json
{"id": "run-17", "type": "result",
 "variable_changes": {"globals": {"set": {...}, "unset": [...]}, "collection": {...}, "environment": {...}, "local": {...}},
 "request": {...},
 "tests": [{"name": "...", "status": "passed", "message": null, "source": "..."}],
 "logs": [{"level": "log", "text": "...", "source": "...", "line": 3}],
 "errors": [{"source": "...", "type": "KeyError", "message": "...", "line": 5, "traceback": "..."}],
 "skip_request": false,
 "next_request": {"set": false, "value": null},
 "cookie_changes": [...],
 "sent_requests": [{"request": {...}, "response": {...} | null, "error": null | "..."}]}
```

Промежуточные сообщения: `{"id": "run-17", "type": "log", ...}` (для живого вывода в консоль), `{"type": "send_request", ...}` не нужен — `send_request` выполняется внутри ScriptHost. Служебные: `{"type": "ping"}` / `{"type": "pong"}`, `{"type": "shutdown"}`.
