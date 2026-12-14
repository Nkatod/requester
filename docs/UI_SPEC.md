# Спецификация интерфейса

> Эталон — актуальный Postman desktop (v11+) для Windows. Если что-то здесь не описано — делай как в Postman.
> Бренд Postman (логотип, название, их иконки и иллюстрации) не используем: своё имя **Requester**, своя иконка, открытые наборы иконок через qtawesome (ADR-009).
> Все строки интерфейса — на английском через `self.tr()` (ADR-007).

## 1. Принципы

1. **Плотная раскладка, как в Postman:** мелкий шрифт (13 px), строки таблиц 32 px, минимум рамок, разделение плоскостями разного тона.
2. **Ничего не блокирует UI:** любая операция дольше 50 мс — в фоне с индикатором (спиннер в кнопке, полоска прогресса, «Sending request…»).
3. **Всё доступно с клавиатуры** (§8), фокус виден.
4. **Состояния всегда оформлены:** пусто / загрузка / ошибка / слишком большой ответ.
5. **Ничего не теряется:** несохранённые правки помечены точкой и переживают перезапуск; удаление — с подтверждением (и корзиной, T-087).

## 2. Визуальные токены

Токены задаются в `ui/theme/tokens.py`, QSS генерируется из них. Значения ниже — стартовые, близкие к палитре Postman; меняются только в токенах.

### 2.1 Цвета

| Токен | Dark | Light | Где |
|---|---|---|---|
| `bg.base` | `#1C1C1C` | `#FFFFFF` | фон окна, рабочая область |
| `bg.surface` | `#212121` | `#F9F9F9` | сайдбар, header, status bar |
| `bg.elevated` | `#2B2B2B` | `#FFFFFF` | меню, поповеры, диалоги |
| `bg.input` | `#262626` | `#FFFFFF` | поля ввода, таблицы |
| `bg.hover` | `#2F2F2F` | `#EDEDED` | наведение |
| `bg.selected` | `#363636` | `#E6E6E6` | выбранная строка/вкладка |
| `border.default` | `#353535` | `#E0E0E0` | разделители, рамки полей |
| `border.strong` | `#474747` | `#CCCCCC` | рамка фокуса без акцента |
| `text.primary` | `#EDEDED` | `#212121` | основной текст |
| `text.secondary` | `#A6A6A6` | `#6B6B6B` | подписи, плейсхолдеры |
| `text.disabled` | `#6B6B6B` | `#A6A6A6` | выключенные строки |
| `accent.primary` | `#F26B3A` | `#E8590C` | кнопка Send, подчёркивание активной вкладки, фокус |
| `accent.primary.hover` | `#E05A2A` | `#CF4F0A` | |
| `info` | `#4A9EFF` | `#0B6BCB` | ссылки, 3xx |
| `success` | `#2FB36C` | `#0B8A43` | 2xx, PASS |
| `warning` | `#E8A33D` | `#B26B00` | предупреждения |
| `danger` | `#F05454` | `#C62828` | 4xx/5xx, FAIL, ошибки, неразрешённые переменные |
| `var.resolved` | `#F5A35C` | `#C2570C` | текст `{{var}}`, найденной в областях |
| `var.unresolved` | `#F05454` | `#C62828` | текст `{{var}}`, не найденной |
| `var.dynamic` | `#B79CF2` | `#6E40C9` | `{{$guid}}` и др. |
| `text.on.accent` | `#1C1C1C` | `#FFFFFF` | текст на `accent.primary` (кнопки primary) — добавлен в T-005 |
| `selection` | `#2F4B6E` | `#CCE0FF` | выделение текста в полях и редакторах — добавлен в T-005 |

### 2.2 Цвета HTTP-методов

| Метод | Dark | Light | Метка в дереве |
|---|---|---|---|
| GET | `#6BDD9A` | `#007F31` | `GET` |
| POST | `#FFE47E` | `#AD7A03` | `POST` |
| PUT | `#74AEF6` | `#0053B8` | `PUT` |
| PATCH | `#C0A8E1` | `#623497` | `PATCH` |
| DELETE | `#F79A8E` | `#8E1A10` | `DEL` |
| HEAD | `#6BDD9A` | `#007F31` | `HEAD` |
| OPTIONS | `#F15EB0` | `#A61468` | `OPT` |
| произвольный | `text.secondary` | `text.secondary` | первые 4 буквы |

Статусы: 1xx — `info`, 2xx — `success`, 3xx — `info`, 4xx и 5xx — `danger`.

### 2.3 Типографика и размеры

| Что | Значение |
|---|---|
| UI-шрифт | Segoe UI (Windows), иначе Inter / системный sans; 13 px; заголовки 14 px semibold; мелкий — 12 px |
| Моноширинный | Cascadia Mono → Consolas → системный mono; 12 px (настройка) |
| Отступы | 4 / 8 / 12 / 16 px |
| Скругления | 4 px (поля, кнопки), 6 px (поповеры, диалоги) |
| Высоты | header 44, строка вкладок 40, строка URL 40, строка таблицы 32, строка дерева 28, status bar 28 px |
| Ширины | icon rail 56 px; сайдбар по умолчанию 300 px (мин. 200); правая панель 360 px |
| Прочее | высота контролов (поля, кнопки, комбобоксы) 28 px; scrollbar 10 px — добавлено в T-005 |

## 3. Главное окно

```
+----------------------------------------------------------------------------------------------+
| [=] Requester  [ My Workspace v ]          [ Search Requester            Ctrl+K ]  [gear] [?] |  header 44px
+------+------------------------------+--------------------------------------------------------+
| [C]  | My Workspace   [New] [Import]| [GET Get pet *][POST Login  x][+][v]   [Dev        v][o] |  вкладки + окружение
| Coll.| [filter.............] [...]  | Petstore API / pets / Get pet                  [Save v] |  breadcrumb
|      | v Petstore API          [...]|--------------------------------------------------------|
| [E]  |   v pets                     | [GET  v][ {{baseUrl}}/pets/:id?limit=10           ][Send v]|  URL row
| Env. |      GET  Get pet            | Params  Authorization  Headers (8)  Body  Scripts  Settings   Cookies |
|      |      POST Create pet         | Query Params                                           |
| [H]  |      DEL  Delete pet         | +---+----------+------------+-------------+-----------+ |
| Hist.|   > auth                     | |[x]| Key      | Value      | Description | Bulk Edit | |
|      | > Billing API                | |[x]| limit    | 10         |             |           | |
|      |                              | +---+----------+------------+-------------+-----------+ |
|      |                              | Path Variables                                         |
|      |                              | | id       | 42         |             |               |
|      |                              |================= splitter ============================|
|      |                              | Body  Cookies (1)  Headers (12)  Test Results (3/3)    |
|      |                              |          (net) 200 OK  123 ms  1.24 KB  [Save Response v] [...] |
|      |                              | [Pretty][Raw][Preview] [JSON v] [wrap]        [find][copy] |
|      |                              |  1  {                                                   |
|      |                              |  2    "id": 42,                                         |
|      |                              |  3    "name": "Rex"                                     |
+------+------------------------------+--------------------------------------------------------+
| [sidebar] Console  Cookies  Runner  Trash                                 [two-pane] [?]      |  status bar 28px
+----------------------------------------------------------------------------------------------+
```

Справа у workbench — свёрнутая контекстная панель (вертикальные иконки: **Documentation**, **Code**, **Info**); клик открывает панель 360 px (T-063, T-081).

### 3.1 Header
- `[=]` — меню приложения: **File** (New…, New Tab, Import…, Export Data…, Open Workspace…, Recent Workspaces, Settings, Exit), **Edit** (Undo, Redo, Cut, Copy, Paste, Select All, Find), **View** (Toggle Sidebar, Two-pane View, Show Console, Zoom In/Out/Reset, Theme), **Help** (Keyboard Shortcuts, Open Logs Folder, About).
- Переключатель воркспейса: список недавних + «Open folder…» + «Create workspace…».
- Поле поиска (Ctrl+K) — открывает палитру быстрого поиска (T-082); до T-082 — неактивно.
- `[gear]` — Settings (Ctrl+,); `[?]` — горячие клавиши и About.

### 3.2 Левая панель
- **Icon rail** (56 px): Collections, Environments, History — иконка + подпись под ней. Клик по активному разделу сворачивает/разворачивает сайдбар.
- **Сайдбар**: заголовок с именем воркспейса, кнопки **New** (меню: Collection, Request, Environment) и **Import**; поле фильтра; содержимое раздела.

### 3.3 Status bar
Слева: переключатель сайдбара, **Console** (Ctrl+Alt+C), **Cookies**, **Runner**, **Trash**. Справа: переключатель **Two-pane** (ответ справа/снизу), **?**.

### 3.4 Сплиттеры
- Сайдбар | workbench; редактор запроса / ответ (вертикально или горизонтально в two-pane); консоль снизу.
- Положения сохраняются в `settings.json → ui.splitters`. Двойной клик по ручке — вернуть размер по умолчанию.

## 4. Сайдбар

### 4.1 Collections
- Дерево: коллекция (иконка папки-коллекции, имя), папка, запрос (цветная метка метода фиксированной ширины 40 px + имя), пример (иконка + имя; T-080).
- Наведение на строку показывает кнопку `...` (контекстное меню). Правый клик — то же меню.
- Одинарный клик по запросу — preview-вкладка (курсив), двойной — обычная вкладка.
- Фильтр: по имени и URL запросов, совпадения подсвечены, родители раскрыты.
- Drag&drop: перемещение запросов и папок внутри коллекции и между коллекциями, изменение порядка; индикатор вставки; запрет перетаскивания в собственного потомка.
- Пусто: «You don't have any collections» + кнопка **Create Collection** + ссылка **Import**.

Контекстные меню:

| Элемент | Пункты |
|---|---|
| Коллекция | Run collection · Add request · Add folder · Edit (вкладка настроек) · Rename (Ctrl+E) · Duplicate (Ctrl+D) · Export · Delete (Del) |
| Папка | Run folder · Add request · Add folder · Edit · Rename · Duplicate · Delete |
| Запрос | Open in Tab · Rename · Duplicate · Copy as cURL · Move… · Delete |
| Пример | Open · Rename · Duplicate · Delete |

### 4.2 Environments
- Сверху закреплён **Globals**, ниже окружения по алфавиту; активное отмечено галочкой.
- `...`: Set active · Rename · Duplicate · Export · Delete.
- Клик открывает вкладку редактора (§7.2).

### 4.3 History
- Группы по дням: **Today**, **Yesterday**, дальше даты («December 10»). Строка: метка метода + URL (обрезается посередине), подсказка — полный URL, статус и время.
- Наведение: кнопки **Save to collection** (+) и **Delete**. `...` у группы: Delete all from this day.
- Вверху: фильтр и меню `...`: Clear all, Save responses (вкл./выкл.).
- Клик — открыть в новой несохранённой вкладке; если ответ сохранён в истории — показать его.

## 5. Редактор запроса

### 5.1 Полоса вкладок
- Вкладка: метка метода (цветная) + имя (или URL для несохранённого, или «Untitled Request»); ширина 120–240 px.
- Preview-вкладка — курсивом; становится обычной при правке или двойном клике.
- Несохранённые изменения — точка вместо `x`; при наведении точка превращается в `x`.
- Средняя кнопка мыши закрывает. Перетаскивание меняет порядок.
- `+` — новая вкладка; `v` справа — список всех вкладок с поиском.
- Контекстное меню вкладки: Duplicate Tab · Close Tab · Force Close Tab · Close Other Tabs · Close All Tabs · Force Close All Tabs.
- Закрытие несохранённой вкладки — диалог «Do you want to save changes?»: **Don't save** / **Cancel** / **Save changes**.
- Одна сущность — одна вкладка: повторное открытие активирует существующую.
- Типы вкладок: Request, Collection settings, Folder settings, Environment, Globals, Runner, Example.
- Справа от вкладок: селектор окружения (`No environment` + список с поиском) и кнопка-глаз (Quick Look, §7.2).

### 5.2 Breadcrumb
- `Коллекция / Папка / Имя запроса`; элементы пути кликабельны (открывают настройки коллекции/папки); имя редактируется по клику на месте.
- Справа: **Save** (Ctrl+S) с меню `v` → **Save As…** (Ctrl+Shift+S). Для новой вкладки Save открывает Save As.
- Диалог Save As: поле имени, дерево коллекций/папок для выбора места, кнопки **New Collection** / **New Folder**, **Save**.

### 5.3 Строка URL
- Выпадающий список метода (цвет метода; GET, POST, PUT, PATCH, DELETE, HEAD, OPTIONS; можно ввести свой — приводится к верхнему регистру).
- Поле URL — `VariableLineEdit`: подсветка `{{var}}`, автодополнение по `{{`, подсказка при наведении (§9.3). Вставка текста cURL заменяет запрос на импортированный (с всплывающим «Undo»).
- Кнопка **Send** (акцентная) с меню `v` → **Send and Download**. Во время выполнения — **Cancel**.
- Enter в поле URL = Send (как в Postman).

### 5.4 Вкладки запроса
Заголовки: **Params**, **Authorization**, **Headers (N)**, **Body**, **Scripts**, **Settings**; справа ссылка **Cookies** (открывает менеджер). Если в разделе есть данные — после названия точка `•` (зелёная) или счётчик.

#### Params
- **Query Params** — `KeyValueTable` (чекбокс, Key, Value, Description, `...` → Bulk Edit). Синхронизация с URL в обе стороны при каждом изменении.
- **Path Variables** — появляется, если в URL есть `:name`; ключи не редактируются (берутся из URL), значения и описания — да.

#### Authorization
- Слева: **Type** (выпадающий список) и пояснение («The authorization header will be automatically generated when you send the request.»).
- Справа: форма полей типа (строится по `ui_schema()` обработчика): `VariableLineEdit`, пароли со «show/hide».
- Для **Inherit auth from parent**: «This request is using Bearer Token from collection Petstore API» со ссылкой на родителя.
- Для запроса по умолчанию — Inherit; для коллекции — No Auth.

#### Headers
- Таблица пользовательских заголовков + строка-переключатель «N hidden» сверху: показывает авто-заголовки (read-only, у каждого чекбокс для отключения и подсказка «This header was automatically added»).
- Авто-заголовки (как в Postman): `Cache-Control: no-cache` (если включено в настройках), `User-Agent: Requester/<version>`, `Accept: */*`, `Accept-Encoding: gzip, deflate, br, zstd`, `Connection: keep-alive`, `Host` (вычисляется), `Content-Type` (из режима тела), `Content-Length` (вычисляется), `Cookie` (из jar).
- Пользовательский заголовок с тем же именем перекрывает авто-заголовок.
- Вставка многострочного текста `Key: Value` в ячейку Key — разбивается на строки.
- Bulk Edit: строки `Key: Value`, `//` в начале — выключенная строка.

#### Body
- Радиокнопки: **none**, **form-data**, **x-www-form-urlencoded**, **raw**, **binary**. Для raw — выпадающий список языка: **Text**, **JavaScript**, **JSON**, **HTML**, **XML** (меняет авто `Content-Type`), справа ссылка **Beautify** (Ctrl+B).
- form-data: таблица с колонками Key (с выбором типа Text/File в ячейке), Value (для File — кнопка «Select Files», список выбранных), Content-Type (скрываемая колонка), Description.
- raw: `CodeEditor` с подсветкой языка и переменных; для JSON — пометка ошибки синтаксиса (с учётом `{{var}}`).
- binary: кнопка «Select File», имя и размер, кнопка удаления.
- none: «This request does not have a body».

#### Scripts (T-053)
- Слева вертикально: **Pre-request** и **Post-response** (точка, если скрипт не пуст).
- Центр: `CodeEditor` (Python).
- Справа сворачиваемая панель **Snippets** (SCRIPTING.md §8).
- Импортированный JS-скрипт: жёлтый баннер «This script was imported from Postman (JavaScript) and is not executed.» и кнопки **Show converted draft** (T-092) / **Delete**.

#### Settings
Список переключателей с описаниями, значения по умолчанию отмечены, у изменённых — ссылка «Restore default»:
- HTTP version: Auto / HTTP/1.x / HTTP/2
- Enable SSL certificate verification
- Automatically follow redirects
- Follow original HTTP Method
- Follow Authorization header
- Remove referer header on redirect
- Encode URL automatically
- Disable cookie jar
- Maximum number of redirects
- Request timeout (ms; пусто — из настроек приложения)

## 6. Просмотр ответа

### 6.1 Строка заголовка ответа
Слева вкладки: **Body**, **Cookies (N)**, **Headers (N)**, **Test Results (passed/total)**.
Справа:
- Иконка сети (глобус) → поповер **Network**: HTTP Version, Local Address, Remote Address, TLS Protocol, Cipher Name, Certificate CN, Issuer CN, Valid Until.
- **Статус** `200 OK` цветом класса; подсказка — стандартное описание кода («Standard response for successful HTTP requests.»).
- **Время** `123 ms` → поповер-водопад: Prepare, DNS Lookup, TCP Handshake, SSL Handshake, Waiting (TTFB), Download, Process, итого; полоски пропорциональны; недоступные фазы — «—».
- **Размер** `1.24 KB` → поповер: Response Size (Headers, Body, Uncompressed), Request Size (Headers, Body).
- **Save Response** `v`: Save to a file…, Save as example (T-080).
- `...`: Clear response.

### 6.2 Body
- Режимы: **Pretty** / **Raw** / **Preview**; формат: Auto, JSON, XML, HTML, JavaScript, Text (Auto — по `Content-Type` и сигнатуре содержимого).
- Pretty: форматирование + подсветка; JSON переформатируется на уровне токенов — без потери точности чисел, с сохранением порядка и дубликатов ключей.
- Raw: как пришло (декодировано по charset).
- Preview: HTML через `QTextBrowser` (упрощённый рендер, без скриптов и сетевых загрузок); изображения (`image/*`) — картинкой с масштабом; PDF и прочие бинарные — «Preview is not available».
- Бинарный ответ: «This response is binary» + **Save to file** + hex-превью первых 4 КБ.
- Панель инструментов: перенос строк, поиск (Ctrl+F; Enter/Shift+Enter — следующее/предыдущее, счётчик), копирование (всплывающее «Copied to clipboard»), фильтр JSONPath (T-084).
- Слишком большой ответ (> `max_display_size_mb`): «Response is too large to display» + **Save to file** + **Show first 1 MB**.

### 6.3 Headers, Cookies, Test Results
- Headers: таблица Key / Value (дубликаты сохраняются, порядок как в ответе), копирование строки/значения.
- Cookies: Name, Value, Domain, Path, Expires, HttpOnly, Secure.
- Test Results: фильтр All / Passed / Skipped / Failed; строка — бейдж PASS/FAIL/SKIP, имя теста, сообщение ошибки; ошибки скриптов — красным блоком сверху.

### 6.4 Состояния
| Состояние | Вид |
|---|---|
| Пусто | Иллюстрация (своя, простая) + «Enter the URL and click Send to get a response» |
| Загрузка | Спиннер + «Sending request…» + кнопка **Cancel**; через 1 с — счётчик времени |
| Ошибка | «Could not send request» + человеческое описание (`TransportError.user_message`) + подсказки (проверить прокси / SSL; для TLS-ошибки — ссылка «Disable SSL Verification» как в Postman) + **View in Console** |
| Отменено | «Request cancelled» |
| Скачано | «Response saved to <путь>» + **Open folder** |

## 7. Другие экраны

### 7.1 Настройки коллекции/папки (вкладка)
Под-вкладки: **Overview** (имя, описание Markdown: редактирование/просмотр), **Authorization** (тот же виджет, что в запросе), **Scripts**, **Variables** (только коллекция: колонки ✓, Variable, Initial value, Current value, `...`; кнопки Persist All / Reset All; фильтр), **Runs** (история прогонов, T-071). Save — Ctrl+S.

### 7.2 Окружение / Globals (вкладка) и Quick Look
- Имя (редактируется на месте), меню `...` (Duplicate, Export, Delete), кнопки **Save**, **Persist All**, **Reset All**, фильтр.
- Таблица: ✓, Variable, Type (default/secret), Initial value, Current value, `...`. Секретные значения скрыты точками, глаз — показать.
- Quick Look (кнопка-глаз у селектора окружения): поповер с двумя секциями — активное окружение и Globals; переменная / current value; ссылки **Edit**; если окружение не выбрано — «No active environment» + **Add**.

### 7.3 Консоль (нижняя панель)
- Строка инструментов: фильтр уровней (All logs, Log, Info, Warning, Error, Network), поиск, **Clear**, переключатели **Show timestamps**, **Show raw log**, **Hide network**.
- Записи запросов: метод, URL, статус (цвет), время; раскрываются в дерево: Network, Request Headers, Request Body, Response Headers, Response Body (усечено + «Show more»).
- Записи логов скриптов: иконка уровня, текст, источник («Get pet / Post-response:12»).
- Автопрокрутка вниз; пауза, если пользователь прокрутил вверх.

### 7.4 Runner (вкладка, T-071)
- Слева **Run order**: чекбокс + метод + имя, Select all / Deselect all / Reset, drag&drop порядка.
- Справа конфигурация: Iterations, Delay (ms), Data (Select file + Preview), Environment, Advanced: Persist responses for a session, Turn off logs during run, Stop run if an error occurs, Keep variable values, Run collection without using stored cookies, Save cookies after collection run. Кнопка **Run <имя>**.
- Результаты: сводка (Source, Environment, Iterations, Duration, All tests, Avg. Resp. Time), вкладки All Tests / Passed / Failed / Skipped, выбор итерации, строки запросов (метод, имя, URL, статус, время, размер) с раскрывающимися тестами; клик — панель с запросом и ответом; кнопки **Run Again**, **New Run**, **Export Results**; во время прогона — прогресс, **Pause**, **Stop**.

### 7.5 Settings (модальное окно, T-043)
Навигация слева: **General**, **Themes**, **Shortcuts**, **Data**, **Certificates**, **Proxy**, **About**. Поля — по `AppSettings` (DATA_MODEL.md §2.10). Изменения применяются сразу (без кнопки Save, как в Postman), пароли — в keyring.

### 7.6 Import (модальное окно, T-044)
- Большая зона «Drop anywhere to import» + поле «Paste cURL, Raw text or URL…» + кнопки **files** / **folders**.
- После распознавания — список найденного (тип, имя, число запросов, предупреждения импорта) с чекбоксами, конфликты (Replace / Import as copy), кнопка **Import**.
- Перетаскивание файлов на главное окно открывает этот диалог.

### 7.7 Cookies (модальное окно, T-045)
Поле «Type a domain name» + **Add domain**; список доменов (раскрываются в «чипы» cookies); клик по cookie — редактор строки `name=value; Path=/; Expires=…; Secure; HttpOnly` + **Save** / **Delete**; **Clear all** для домена; вкладка **Domains Allowlist** (доступ из скриптов).

### 7.8 Code snippet (правая панель, T-063)
Выпадающий список языка, шестерёнка (настройки генератора), read-only `CodeEditor`, **Copy**. Обновляется при изменении запроса (debounce 300 мс).

### 7.9 Быстрый поиск (Ctrl+K, T-082)
Модальная палитра: поле ввода, результаты по группам (Requests, Collections, Folders, Environments), стрелки + Enter — открыть, Esc — закрыть.

## 8. Горячие клавиши (Windows; на macOS Ctrl → Cmd)

| Действие | Клавиши | Контекст |
|---|---|---|
| New Tab | Ctrl+T | глобально |
| Close Tab | Ctrl+W | глобально |
| Force Close Tab | Ctrl+Alt+W | глобально |
| Reopen Last Closed Tab | Ctrl+Shift+T | глобально |
| Next / Previous Tab | Ctrl+Tab / Ctrl+Shift+Tab | глобально |
| Switch to Tab 1…8 / Last Tab | Ctrl+1…8 / Ctrl+9 | глобально |
| New… (создать) | Ctrl+N | глобально |
| Import | Ctrl+O | глобально |
| Settings | Ctrl+, | глобально |
| Save / Save As | Ctrl+S / Ctrl+Shift+S | вкладка |
| Send | Ctrl+Enter | вкладка запроса |
| Send and Download | Ctrl+Alt+Enter | вкладка запроса |
| Focus URL | Ctrl+L | вкладка запроса |
| Search (быстрый поиск) | Ctrl+K | глобально |
| Find and Replace (по воркспейсу) | Ctrl+Shift+F | глобально |
| Toggle Sidebar | Ctrl+\ | глобально |
| Toggle Two-pane View | Ctrl+Alt+V | глобально |
| Show Console | Ctrl+Alt+C | глобально |
| Zoom In / Out / Reset | Ctrl+= / Ctrl+- / Ctrl+0 | глобально |
| Keyboard Shortcuts | Ctrl+/ | глобально (вне редактора кода) |
| Rename | Ctrl+E, F2 | сайдбар |
| Duplicate | Ctrl+D | сайдбар |
| Delete | Del | сайдбар |
| Copy / Paste item | Ctrl+C / Ctrl+V | сайдбар |
| Find / Replace | Ctrl+F / Ctrl+H | редактор, ответ |
| Next / Previous match | Enter, F3 / Shift+Enter, Shift+F3 | поиск |
| Go to line | Ctrl+G | редактор |
| Beautify | Ctrl+B | редактор тела |
| Toggle comment | Ctrl+/ | редактор скрипта |

Все сочетания регистрируются в `ShortcutRegistry` (T-048) с контекстом; тест проверяет отсутствие конфликтов в одном контексте.

## 9. Общие виджеты и поведение

### 9.1 KeyValueTable (T-031)
Колонки: чекбокс | Key | Value | Description (скрываемая) | действия (`x` при наведении, ручка перетаскивания). Пустая строка внизу всегда есть: ввод в неё создаёт новую. Выключенные строки — `text.disabled`. Tab переходит к следующей ячейке. Режим Bulk Edit. Read-only режим (для авто-заголовков). Ячейки Key/Value — `VariableLineEdit`.

### 9.2 CodeEditor (T-032)
Номера строк, подсветка текущей строки, подсветка синтаксиса (Pygments) и переменных, парные скобки, автоотступ, поиск/замена, переход к строке, перенос строк, масштаб Ctrl+колесо, read-only режим, «большой режим» без подсветки для текста > 2 МБ или > 50 000 строк (с баннером). Сворачивание блоков JSON/XML — T-084.

### 9.3 VariableLineEdit (T-033)
- Подсветка `{{var}}` цветом `var.resolved` / `var.unresolved` / `var.dynamic`.
- Ввод `{{` открывает список переменных (имя, значение-превью, бейдж области: G/C/E/D/L; секреты замаскированы), затем динамические переменные с описаниями. Enter/Tab — вставить и закрыть скобки.
- Наведение на переменную — карточка: имя, значение (current; секрет скрыт, глаз — показать), область, поле редактирования current value (сохраняется в ту же область); для неразрешённой — «Unresolved Variable» и кнопки добавления в Environment / Collection / Globals.

### 9.4 Уведомления и подтверждения
- Toast внизу справа на 3 с: «Copied to clipboard», «Saved», «Request cancelled», «Imported 3 collections». С кнопкой действия при необходимости (Undo, Open folder).
- Подтверждения удаления: «Delete "<имя>"? This cannot be undone.» (после T-087 — «Moved to Trash»).
- Ошибки сохранения/импорта — диалог с кратким текстом и **Show details**.

### 9.5 HiDPI и доступность
- `Qt.HighDpiScaleFactorRoundingPolicy.PassThrough`; иконки — векторные (qtawesome), иллюстрации — SVG.
- Все интерактивные элементы достижимы Tab-ом; у иконок-кнопок — tooltip и accessibleName.
- Контраст текста ≥ 4.5:1 в обеих темах (проверить в gallery, T-005).
