# Arquitectura y guía técnica — CryptoBot v0.1

Este documento describe cómo está construido CryptoBot por dentro: capas,
flujo de datos, responsabilidad de cada carpeta y archivo, API interna del
panel, validaciones de seguridad, estrategia, riesgo y resultados completos.

Para aprender a instalar y usar el bot desde cero, ver el
[README](README.md).

---

## 1. Principios de diseño

1. **Freqtrade es el motor.** No se reimplementan órdenes, cartera, exchange,
   base de datos de trades ni el bucle de trading. CryptoBot aporta la
   estrategia, la capa de riesgo, la analítica, la auditoría y la interfaz.
2. **Sólo dry-run por diseño.** La configuración se valida en varios puntos y
   la propia estrategia aborta si detecta condiciones incompatibles con
   simulación spot sin claves.
3. **Sin dependencias de frontend.** El panel usa sólo la biblioteca estándar
   de Python (`http.server`, `sqlite3`, `json`, `threading`) y HTML/CSS/JS
   planos. No hay Node, bundler ni frameworks.
4. **Lógica determinista y testeable.** Los indicadores, condiciones de mercado
   y reglas de riesgo viven en módulos puros que también usa la estrategia.
5. **Sin lookahead.** Todas las señales se calculan con la vela actual y
   anteriores; no se usan `shift(-n)` ni índices futuros.
6. **Secretos fuera del repositorio y de `config.json`.** Los tokens opcionales
   se guardan en `user_data/secrets.env`, ignorado por git.
7. **Operación local y conservadora.** El panel escucha en loopback por
   defecto, las acciones de escritura exigen cabecera y origen válidos, y la
   configuración se escribe de forma atómica.

---

## 2. Vista general de la arquitectura

```text
                         ┌────────────────────────────────────────────┐
                         │          Navegador (127.0.0.1)             │
                         │  ui/static/index.html + app.js + styles.css │
                         └───────────────┬────────────────────────────┘
                                         │ HTTP + SSE
                                         ▼
┌──────────────────────────────────────────────────────────────────────────┐
│ ui/server.py  (ThreadingHTTPServer, CSP, CSRF/origen, rutas, streaming)  │
└───────────────────────────────┬──────────────────────────────────────────┘
                                │ llama a
                                ▼
┌──────────────────────────────────────────────────────────────────────────┐
│ ui/app.py — AppState (fachada de estado y acciones del panel)            │
│  ├─ ui/config_editor.py   edición validada y escritura atómica          │
│  ├─ ui/secrets.py         user_data/secrets.env                          │
│  ├─ ui/bot.py             proceso Freqtrade (lanzar/adoptar/detener)     │
│  ├─ ui/jobs.py            descarga / backtest / asesor / preflight       │
│  ├─ ui/analyzer.py        análisis periódico en segundo plano            │
│  ├─ ui/trades.py          lectura sólo lectura de trades SQLite           │
│  ├─ ui/activity.py        auditoría, notificaciones y acciones del panel  │
│  ├─ ui/logbuffer.py       búfer circular con secuencias para SSE         │
│  └─ ui/notify_test.py     prueba puntual de canales de notificación       │
└───────┬──────────────────┬───────────────────────┬───────────────────────┘
        │                  │                       │
        ▼                  ▼                       ▼
 config/settings.py   scripts/*.py           Freqtrade (proceso externo)
 (validación)         (subprocesos)           └─ TrendFollowingStrategy.py
        │                                          ├─ core/*
        │                                          ├─ risk/*
        │                                          ├─ analytics/*
        │                                          ├─ storage/*
        │                                          └─ notifications/*
        ▼
 config/config.json / config.example.json

Datos generados (no versionados) en user_data/:
 data/binance/*.feather · backtest_results/*.zip · tradesv3.dryrun.sqlite
 cryptobot_audit.sqlite · notifications.jsonl · secrets.env · logs/
```

Capas lógicas:

| Capa | Carpetas | Responsabilidad |
|---|---|---|
| Configuración y seguridad | `config/` | Parseo, validación tipada, límites duros y reporte de seguridad. |
| Núcleo de mercado | `core/` | Indicadores, condiciones vectorizadas, régimen y asesoría. |
| Riesgo | `risk/` | Tamaño de posición, límites diarios, rachas y cooldown. |
| Analítica | `analytics/` | Contexto de mercado compartido, métricas de performance y lectura de resultados. |
| Persistencia y avisos | `storage/`, `notifications/` | Auditoría SQLite y notificaciones consola/JSONL/Telegram/webhook. |
| Estrategia | `user_data/strategies/` | Punto de integración con Freqtrade. |
| Interfaz local | `ui/` | Servidor HTTP+SSE, estado, tareas, configuración, secretos y frontend. |
| Entrada y operación | `scripts/` | CLIs de descarga, backtest, panel, asesor, estado y watchdog. |
| Pruebas | `tests/` | Pruebas unitarias, de integración y estáticas. |

---

## 3. Flujos principales

### 3.1 Arranque de la estrategia en Freqtrade

1. Freqtrade carga `config/config.json` y `TrendFollowingStrategy`.
2. La estrategia importa `config.settings.load_settings()` y valida la
   configuración.
3. `bot_start()` vuelve a comprobar las condiciones de seguridad y escribe un
   evento `bot_start` en la auditoría SQLite.
4. Por cada vela de 1h, Freqtrade ejecuta:
   - `populate_indicators()` (apoya en `populate_indicators_4h()` vía
     `@informative("4h")`);
   - `populate_entry_trend()` y `populate_exit_trend()`, que delegan en
     `core/signal_analysis.py`;
   - `bot_loop_start()`, que evalúa riesgo, régimen, guardas y auditoría;
   - ganchos de personalización (`custom_stake_amount`, `confirm_trade_entry`,
     `custom_stoploss`, `custom_exit`, `confirm_trade_exit`, `order_filled`).
5. Freqtrade persiste trades simulados en `user_data/tradesv3.dryrun.sqlite`.

### 3.2 Flujo del panel

1. `scripts/dashboard.py` construye `AppState` y arranca `MarketAnalyzer`.
2. `ui/server.py` sirve `ui/static/index.html` y expone `/api/*`.
3. El frontend carga el estado por `/api/status` y abre un `EventSource` a
   `/api/stream` (SSE).
4. Cada acción del operador es un `POST` con cabecera `X-CryptoBot-UI: 1`.
5. `AppState` delega en el componente correspondiente y devuelve JSON; los
   cambios se propagan a todos los navegadores conectados por SSE.
6. La UI no recarga la página: `app.js` mantiene estado local (`S`) y vuelve a
   dibujar la vista activa con renderizadores por pestaña.

### 3.3 Tareas auxiliares

`JobManager` lanza `scripts/download_data.py`, `scripts/backtest.py`,
`scripts/advisor.py` o `scripts/preflight.py` como **subprocesos separados** con
`sys.executable`. Así el servidor HTTP no se bloquea. Sólo puede haber una
tarea activa a la vez para no competir por los archivos de datos. La salida se
captura en un `LogBuffer` y se envía al frontend por SSE.

### 3.4 Ciclo de vida del bot

`BotProcess` lanza Freqtrade con `--dry-run` usando la configuración validada.
Guarda el PID y metadatos en `user_data/logs/dashboard_bot.json`. Si el panel
se cierra y se vuelve a abrir, adopta el proceso existente si el PID sigue vivo.
Al detener el bot se mata el árbol de procesos de forma controlada.

---

## 4. Estructura del repositorio

```text
cryptobot_queso/
├── README.md                     # guía para usuarios
├── ARQUITECTURA.md               # este documento
├── pyproject.toml                # configuración de pytest y ruff
├── requirements-dev.txt          # Freqtrade, TA-Lib, pytest, ruff, PyYAML
├── docker-compose.yml            # ejemplo validado como YAML, no ejecutado
├── .env.example                  # variables opcionales documentadas
├── .gitignore
├── config/
│   ├── config.example.json       # configuración segura versionada
│   ├── config.json               # copia local ignorada por git
│   └── settings.py               # validación + guardián de seguridad
├── core/
│   ├── indicators.py
│   ├── market_analysis.py
│   ├── market_regime.py
│   ├── timezones.py
│   ├── signal_analysis.py
│   └── advisor.py
├── risk/
│   ├── position_sizing.py
│   └── risk_manager.py
├── analytics/
│   ├── market_context.py
│   ├── performance.py
│   └── trade_statistics.py
├── storage/
│   └── database.py
├── notifications/
│   └── notifier.py
├── ui/
│   ├── app.py
│   ├── server.py
│   ├── bot.py
│   ├── analyzer.py
│   ├── config_editor.py
│   ├── secrets.py
│   ├── jobs.py
│   ├── trades.py
│   ├── activity.py
│   ├── logbuffer.py
│   ├── notify_test.py
│   └── static/
│       ├── index.html
│       ├── app.js
│       └── styles.css
├── scripts/
│   ├── dashboard.py
│   ├── download_data.py
│   ├── backtest.py
│   ├── advisor.py
│   ├── preflight.py
│   ├── status.py
│   ├── notify_test.py
│   ├── run_bot.ps1
│   ├── install_startup_task.ps1
│   └── uninstall_startup_task.ps1
├── user_data/
│   ├── strategies/TrendFollowingStrategy.py
│   ├── data/binance/             # velas feather (no versionado)
│   ├── backtest_results/         # ZIP de backtests (no versionado)
│   ├── logs/                     # logs y PID (no versionado)
│   ├── secrets.env               # secretos opcionales (ignorado)
│   ├── tradesv3.dryrun.sqlite    # trades simulados (ignorado)
│   ├── cryptobot_audit.sqlite    # auditoría (ignorada)
│   └── notifications.jsonl       # notificaciones (ignorado)
└── tests/
    ├── conftest.py
    ├── test_indicators.py
    ├── test_risk.py
    ├── test_settings.py
    ├── test_strategy.py
    ├── test_timezones.py
    ├── test_performance.py
    ├── test_storage.py
    ├── test_ui_activity.py
    ├── test_ui_analyzer.py
    ├── test_ui_app.py
    ├── test_ui_bot.py
    ├── test_ui_config_editor.py
    ├── test_ui_logbuffer.py
    ├── test_ui_secrets.py
    ├── test_ui_server.py
    ├── test_ui_static.py
    └── test_ui_trades.py
```

---

## 5. Descripción detallada por carpeta

### 5.1 `config/`

- **`config.example.json`**: configuración completa y segura de ejemplo. Se
  versiona y sirve de plantilla. Incluye claves de Freqtrade y la sección
  propia `cryptobot` (`strategy`, `risk`, `regime`, `notifications`, `pairs`,
  `audit_db_path`).
- **`config.json`**: copia local del operador, ignorada por git. El panel la
  crea automáticamente desde el ejemplo si no existe.
- **`settings.py`**: dataclasses tipadas (`StrategySettings`, `RiskSettings`,
  `RegimeSettings`, `NotificationSettings`, `BotSettings`), constantes de
  seguridad, `load_config_file`, `load_settings`, `assert_safe_to_run` y
  `safety_report`. Valida tanto la configuración de Freqtrade como la sección
  `cryptobot` y lanza `UnsafeConfigurationError` ante cualquier límite roto.
  También comprueba consistencia entre campos (por ejemplo `stoploss` frente a
  `risk.stop_loss_pct`, coherencia de `min_adx`/`max_adx` y whitelist de pares).

Constantes duras destacadas:

| Constante | Valor |
|---|---|
| `MIN_RISK_PER_TRADE` / `MAX_RISK_PER_TRADE` | `0.005` / `0.01` |
| `MAX_DAILY_LOSS_PCT` | `0.015` |
| `MAX_OPEN_TRADES` | `1` |
| `ALLOWED_TRADING_MODE` | `spot` |
| `ALLOWED_EXCHANGE` / `ALLOWED_STAKE_CURRENCY` | `binance` / `USDT` |
| `DEFAULT_PAIRS` | `BTC/USDT`, `ETH/USDT` |

### 5.2 `core/`

- **`indicators.py`**: indicadores técnicos con TA-Lib y validación de OHLCV.
  Añade EMA20/50/200, RSI14, ATR14, medias de volumen, ADX14 y utilidades de
  tendencia. `last_valid_row` obtiene la última fila válida.
- **`market_analysis.py`**: condiciones vectorizadas de mercado sin lookahead
  (`add_market_conditions`) y snapshot puntual (`market_snapshot`). Define
  `MarketConditionParams` y `params_from_settings`. Incluye la lógica de
  extensión, impulso, volumen y filtros de régimen, con `min_adx` y `max_adx`.
- **`market_regime.py`**: reloj de mercado: ventanas horarias en la zona
  configurada (`UTC`, `local` o IANA), exclusión de fines de semana, etiquetas
  de actividad y decisiones de sesión (`session_decision`,
  `next_session_start`). La actividad se siguen puntuando por hora UTC.
- **`timezones.py`**: validación y resolución de zonas horarias
  (`normalize_timezone_name`, `resolve_timezone`, `describe_timezone`) y
  formato de desfases. `local` consulta la zona del equipo; para backtests con
  horario de verano se recomienda un nombre IANA.
- **`signal_analysis.py`**: construye las series booleanas de entrada/salida y
  etiquetas (`build_entry_signal`, `build_exit_signal`, `build_entry_tags`,
  `build_exit_tags`) y expone `last_signal`.
- **`advisor.py`**: traduce el contexto de cada par en una recomendación
  (`Recommendation`, `recommend`, `recommendation_to_dict`): operar, esperar,
  bloqueos, próximo horario útil, etc. Lo consumen `scripts/advisor.py` y el
  panel.

### 5.3 `risk/`

- **`position_sizing.py`**: calcula el stake en función del riesgo por
  operación, stop-loss, capital y restricciones de mínimo; devuelve rechazos
  explicables si no se puede respetar el riesgo.
- **`risk_manager.py`**: estado de riesgo y reglas: límite de pérdida diaria,
  máximo de operaciones abiertas, pérdidas consecutivas, cooldown, bloqueos y
  evaluación de nuevas entradas. Se apoya en la auditoría SQLite y en los
  trades reales de Freqtrade.

### 5.4 `analytics/`

- **`market_context.py`**: contexto de mercado reutilizable por el panel y el
  asesor. Lee velas locales (feather) o datos en vivo, construye `PairView`,
  `RiskSnapshot`, `MarketAnalysis` y `SessionDecision`. `analyze()` es el punto
  de entrada principal.
- **`performance.py`**: métricas de performance sobre listas de trades:
  equity, PnL neto, comisiones, profit factor, drawdown, acierto, promedios,
  mejor/peor operación.
- **`trade_statistics.py`**: lee resultados de Freqtrade (JSON/ZIP de backtest
  y trades SQLite) y arma reportes por par y por período.

### 5.5 `storage/`

- **`database.py`**: `AuditLog`, capa sobre SQLite para registrar eventos
  (`record`), leer los más recientes (`recent`) y contar (`count`). La base por
  defecto es `user_data/cryptobot_audit.sqlite`. Usa modo WAL y escritura
  segura entre hilos.

### 5.6 `notifications/`

- **`notifier.py`**: `Notification` y `Notifier`. Enruta avisos a consola,
  archivo JSONL (`user_data/notifications.jsonl`), Telegram (si hay token y
  chat configurados) y webhook HTTP. Aplica severidad mínima, deduplicación por
  tiempo (`dedup_seconds`) y heartbeat. Los errores de envío se registran sin
  tumbar el bot. Las credenciales se leen de variables de entorno (o de
  `user_data/secrets.env`, que el panel inyecta al proceso).

### 5.7 `user_data/strategies/TrendFollowingStrategy.py`

Punto de integración con Freqtrade (subclase de `IStrategy`):

- `can_short = False`, `leverage()` devuelve `1.0`.
- `timeframe = "1h"`; tendencia estructural en 4h con `@informative("4h")`.
- `startup_candle_count` tomado de la configuración (`1000` por defecto).
- `populate_indicators*` delega en `core.indicators` y
  `core.market_analysis`.
- `populate_entry_trend` / `populate_exit_trend` delegan en
  `core.signal_analysis`.
- `bot_start()` ejecuta la comprobación de seguridad propia, inicializa
  auditoría/notificador y escribe `bot_start`.
- `bot_loop_start()` evalúa régimen, riesgo y guardas; registra decisiones y
  envía heartbeats.
- `custom_stake_amount()` usa el cálculo de riesgo; `confirm_trade_entry()`
  aplica guardas y límites; `custom_stoploss()` implementa trailing por ATR y
  activación por R; `custom_exit()` implementa take-profit y salida por
  deterioro de tendencia; `confirm_trade_exit()` y `order_filled()` auditan y
  notifican; `_hydrate_outcomes()` recupera resultados de trades previos.
- `protections`: `StoplossGuard` (3 stops en 1440 minutos, bloqueo 720) y
  `CooldownPeriod` (240 minutos).

### 5.8 `ui/` — backend del panel

| Archivo | Responsabilidad |
|---|---|
| `app.py` | `AppState`: fachada thread-safe que concentra configuración, bot, análisis, tareas, secretos, trades, logs y cachés con TTL. Expone métodos para cada acción y arma `status_payload`, `sse_payload`, `logs_payload`. |
| `server.py` | `CryptoBotHTTPServer` y `RequestHandler`: archivos estáticos, API JSON, SSE, descarga de logs, cabeceras de seguridad, validación de origen/CSRF, límite de cuerpo (1 MB) y protección contra path traversal. |
| `bot.py` | `BotProcess`: lanza Freqtrade con `--dry-run`, captura salida en búfer, guarda/adopta PID en `user_data/logs/dashboard_bot.json`, detiene el árbol de procesos y comprueba si un PID vive. |
| `analyzer.py` | `MarketAnalyzer` y `LiveMarketData`: análisis periódico en segundo plano (intervalo 15–3600 s), datos en vivo o sólo feather, manejo de errores sin tumbar el panel. |
| `config_editor.py` | `ConfigEditor`: lee la configuración, expone campos editables, aplica cambios, valida con `settings.py`, recalcula campos derivados y escribe JSON de forma atómica con `.bak`. |
| `secrets.py` | `SecretsStore`: lectura/escritura de `user_data/secrets.env`, validación de claves y valores, pistas enmascaradas y entorno para subprocesos. |
| `jobs.py` | `JobManager`: catálogo `JOB_KINDS` (`download`, `backtest`, `advisor`, `preflight`), ejecución secuencial en subprocesos, búfer de salida y cancelación. Valida el rango `AAAAMMDD-AAAAMMDD`. |
| `trades.py` | `read_trade_state`: lectura sólo lectura de `tradesv3.dryrun.sqlite`. Normaliza operaciones, arma resumen (`profit_factor`, `max_drawdown_pct`, promedios, mejor/peor), `equity_curve`, `by_pair`, posiciones abiertas y últimas 50 cerradas. |
| `activity.py` | Lee eventos de auditoría, notificaciones JSONL y acciones del panel; añade `append_ui_event` para registrar acciones de la interfaz. |
| `logbuffer.py` | `LogBuffer`: búfer circular con número de secuencia para enviar sólo líneas nuevas por SSE. |
| `notify_test.py` | Envía un mensaje de prueba a Telegram o webhook usando los secretos guardados, sin exponerlos en la respuesta. |

#### API HTTP del panel

| Método | Ruta | Uso |
|---|---|---|
| GET | `/` | Página del panel (`ui/static/index.html`). |
| GET | `/static/*` | Recursos estáticos con resolución segura dentro de `ui/static`. |
| GET | `/api/health` | Estado básico y versión. |
| GET | `/api/status` | Estado completo: entorno, configuración, bot, análisis, trades, datos, backtests, avisos, tareas e logs. |
| GET | `/api/config` | Configuración actual y metadatos de campos. |
| GET | `/api/logs` | Contenido de los búferes de logs y actividad. |
| GET | `/api/logs/download?target=...` | Descarga de logs (`bot`, `freqtrade`, `notifications`, `panel`). |
| GET | `/api/stream` | Stream SSE con estado, logs nuevos y cursores. |
| POST | `/api/bot/start` | Inicia Freqtrade en dry-run. |
| POST | `/api/bot/stop` | Detiene el bot lanzado o adoptado. |
| POST | `/api/config` | Valida y guarda la configuración editada. |
| POST | `/api/secrets` | Guarda secretos opcionales en `secrets.env`. |
| POST | `/api/secrets/clear` | Borra un secreto. |
| POST | `/api/secrets/test` | Envía un mensaje de prueba por un canal. |
| POST | `/api/analysis/refresh` | Fuerza un análisis de mercado. |
| POST | `/api/analysis/interval` | Cambia el intervalo de análisis. |
| POST | `/api/jobs/start` | Lanza una tarea auxiliar (`kind`, `timerange`). |
| POST | `/api/jobs/stop` | Detiene la tarea activa. |

Seguridad del servidor:

- Todos los `POST` exigen `X-CryptoBot-UI: 1` y verificación de `Origin`/`Host`
  contra la dirección local del servidor.
- Cabeceras: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: no-referrer` y CSP restrictiva
  (`default-src 'self'`, `connect-src 'self'`, `frame-ancestors 'none'`,
  `base-uri 'none'`). Las fuentes externas no están permitidas.
- Límite de cuerpo de 1 MB, `Cache-Control: no-store` en respuestas dinámicas,
  rutas estáticas confinadas a `ui/static` y descarga de logs restringida a
  archivos conocidos.
- El panel escucha en `127.0.0.1` por defecto; `--host` fuera de loopback exige
  `--allow-remote` de forma explícita.

### 5.9 `ui/static/` — frontend

- **`index.html`**: estructura semántica, barra lateral con las siete
  secciones, topbar con estado del bot y del stream, skip-link, contenedores de
  vistas, avisos y toasts, modal de confirmación y `<noscript>`.
- **`app.js`**: sin módulos ni dependencias externas. Contiene:
  - cliente `api()` con cabecera `X-CryptoBot-UI: 1`;
  - estado local `S` (status, config, logs, filtros, conexión SSE, dirty flag);
  - renderizadores `renderPanel`, `renderMarket`, `renderTrades`,
    `renderConfig`, `renderConnections`, `renderData`, `renderLogs`;
  - componentes SVG propios (`spark`, `equityChart`) para precios y curva de
    equity;
  - actualización por SSE con reconexión cada 3 s e indicador
    `Conectando… / En vivo / Reconectando…`;
  - gestión de edición de configuración sin guardar, confirmación al salir y
    aviso `beforeunload`;
  - filtros del historial y del registro, copia de comandos al portapapeles;
  - atajos `Alt+1..7`, enlaces por hash, modal con trampa de foco, toasts
    accesibles y restauración del foco;
  - escape sistemático de datos dinámicos con `escapeHtml`.
- **`styles.css`**: tema oscuro con variables CSS, grillas fluidas, tarjetas,
  tablas desplazables, estados de foco visible, estilos de impresión/scroll,
  responsive para escritorio, tablet y móvil (incluye etiquetas de navegación
  en móvil) y regla `prefers-reduced-motion`.

### 5.10 `scripts/`

| Script | Función |
|---|---|
| `dashboard.py` | Entrada del panel. Opciones: `--host`, `--port` (8787), `--interval` (60 s), `--no-live`, `--no-open`, `--check`, `--allow-remote`. |
| `download_data.py` | Descarga OHLCV de 1h y 4h con Freqtrade para los pares configurados dentro de un `--timerange`. |
| `backtest.py` | Ejecuta `freqtrade backtesting` con comisiones (`--fee 0.001`), protecciones y exportación de trades; luego genera el reporte propio. `--report-only` regenera el reporte desde un ZIP existente. |
| `advisor.py` | Imprime una recomendación puntual de mercado con los datos locales; admite fecha/hora simulada. |
| `preflight.py` | Comprueba Python, Freqtrade, TA-Lib, pandas, numpy, configuración, seguridad, datos y YAML de Docker. |
| `status.py` | Muestra estado resumido: configuración, datos, últimos backtests, auditoría y eventos recientes. |
| `notify_test.py` | Prueba local de canales de notificación desde línea de comandos. |
| `run_bot.ps1` | Watchdog para Windows que reinicia Freqtrade en dry-run con backoff exponencial acotado. No se ejecuta solo y no debe convivir con el panel. |
| `install_startup_task.ps1` / `uninstall_startup_task.ps1` | Instalan o quitan una tarea programada de inicio de sesión para el watchdog. |

### 5.11 `tests/`

Configuradas en `pyproject.toml` (`testpaths = ["tests"]`, `pythonpath = ["."]`).
`conftest.py` apunta `CRYPTOBOT_CONFIG` a `config/config.example.json` para que
las pruebas nunca dependan de la configuración local.

| Archivo | Cobertura |
|---|---|
| `test_indicators.py` | Indicadores, validación de columnas y ausencia de lookahead. |
| `test_strategy.py` | Contrato de la estrategia, señales, etiquetas, banda ADX y protecciones. |
| `test_risk.py` | Position sizing, rechazos, pérdida diaria, rachas, cooldown y límites. |
| `test_settings.py` | Validación de configuración, límites de seguridad, consistencia y `max_adx`. |
| `test_performance.py` | Métricas, drawdown, comisiones, equity y lectura de resultados. |
| `test_storage.py` | Auditoría SQLite: registro, lectura, conteo y concurrencia básica. |
| `test_ui_activity.py` | Lectura de auditoría/notificaciones y eventos del panel. |
| `test_ui_analyzer.py` | Análisis en vivo/local, intervalo y tolerancia a errores. |
| `test_ui_app.py` | `AppState`: configuración, trades, logs, advertencias y acciones. |
| `test_ui_bot.py` | Ciclo de vida/adopción de PID y armado del comando dry-run. |
| `test_ui_config_editor.py` | Edición validada, recálculo de derivados, escritura atómica y `.bak`. |
| `test_ui_logbuffer.py` | Búfer circular y cursores de secuencia. |
| `test_ui_secrets.py` | `SecretsStore`: validación, enmascarado, persistencia y entorno. |
| `test_ui_server.py` | Rutas HTTP, cabeceras de seguridad, CSRF/origen, SSE, estáticos y descargas. |
| `test_ui_trades.py` | Resumen de trades, profit factor, drawdown, equity curve y base inválida. |
| `test_ui_static.py` | Activos estáticos: campos de configuración expuestos, hooks de accesibilidad, stream, filtros y responsive. |

### 5.12 Archivos raíz

- **`requirements-dev.txt`**: fija `freqtrade==2026.10`, `TA-Lib==0.8.3.post1`,
  `pytest`, `pytest-cov`, `ruff` y `pyyaml`.
- **`pyproject.toml`**: configuración de pytest y ruff (Python 3.12, reglas
  `E,F,I,UP,B,SIM`, excepción `E402` para la estrategia).
- **`docker-compose.yml`**: ejemplo con `freqtradeorg/freqtrade:2026.10`,
  volúmenes y comando `trade --dry-run`. Validado como YAML; no ejecutado en el
  entorno de desarrollo por no haber Docker/WSL2.
- **`.env.example`**: documenta `CRYPTOBOT_CONFIG`, `TZ` y nombres de
  variables de notificaciones. No carga secretos automáticamente.
- **`.gitignore`**: excluye `.venv`, `config/config.json`, secretos, datos,
  backtests, bases SQLite y logs.

---

## 6. Configuración y guardián de seguridad

### 6.1 Estructura de `config.json`

Además de las claves estándar de Freqtrade (`max_open_trades`, `stake_currency`,
`timeframe`, `dry_run`, `dry_run_wallet`, `stoploss`, `minimal_roi`,
`exchange`, `pairlists`, `db_url`, `strategy`, `protections`, etc.), existe la
sección `cryptobot`:

```jsonc
{
  "pairs": ["BTC/USDT", "ETH/USDT"],
  "audit_db_path": "user_data/cryptobot_audit.sqlite",
  "strategy": { /* EMA, RSI, ATR, volumen, extensión, trailing, etc. */ },
  "risk": { /* capital, riesgo, stop, pérdida diaria, cooldown, mínimo */ },
  "regime": { /* sesión, liquidez, volatilidad, ADX min/max */ },
  "notifications": { /* consola, JSONL, Telegram, webhook, severidad */ }
}
```

Valores por defecto relevantes: `initial_capital=100`, `risk_per_trade=0.0075`,
`max_open_trades=1`, `max_daily_loss_pct=0.015`, `stop_loss_pct=0.025`,
`fee_rate=0.001`, `min_stake_quote=5`, `timezone="UTC"` y sesión
`12–20` de lunes a viernes en esa zona, `min_adx=10`, `max_adx=25`,
`trailing_atr_mult=0.75`, `trailing_activation_r=1.5`, `take_profit_r=2.0`.
`timezone` admite `UTC`, `local` (zona del equipo) o un nombre IANA, y los
horarios `session_start_hour_utc`/`session_end_hour_utc` se interpretan en esa
zona. La configuración local de este equipo usa `local` con `09–17`, equivalente
a `12–20 UTC` en Argentina.

### 6.2 Campos derivados al guardar desde el panel

`ConfigEditor` valida con las mismas reglas que `settings.py` y recalcula:

- `stoploss` a partir de `risk.stop_loss_pct`;
- `dry_run_wallet` a partir de `risk.initial_capital`;
- `max_open_trades` desde `risk.max_open_trades`;
- `timeframe` desde `strategy.timeframe`;
- `minimal_roi` vacío;
- `exchange.pair_whitelist` desde `cryptobot.pairs`.

La escritura usa archivo temporal + reemplazo atómico y conserva
`config.json.bak`. Si el bot está activo, los cambios requieren reiniciarlo.

### 6.3 Defensa en profundidad

1. `settings.py` valida al cargar y al guardar.
2. `scripts/preflight.py` y `dashboard.py --check` reportan el estado.
3. `TrendFollowingStrategy.bot_start()` vuelve a comprobar `dry_run`, modo
   spot, claves y `max_open_trades`.
4. Freqtrade se lanza siempre con `--dry-run`.
5. `leverage()` devuelve `1.0` y `can_short = False`.
6. El servidor del panel aplica CSRF/origen/CSP y escucha en loopback.

---

## 7. Estrategia y gestión de riesgo

### 7.1 Indicadores y temporalidades

- 1h: EMA20, EMA50, EMA200, RSI14, ATR14, ADX14, media de volumen 20,
  liquidez/volatilidad con ventanas de 168 velas.
- 4h (informativa): EMA50 y EMA200 para tendencia estructural.
- La extensión se mide en ATR: `close <= EMA20 + 2 * ATR14`.

### 7.2 Entrada (`trend_pullback`)

Se cumplen simultáneamente:

- `EMA50(4h) > EMA200(4h)` y `close(4h) > EMA50(4h)`;
- `close(1h) > EMA50(1h)` y `EMA20(1h) > EMA50(1h)`;
- el cierre cruza de abajo hacia arriba `EMA20(1h)`;
- `RSI14` entre `50` y `68`;
- volumen de la vela por encima de su media de 20 y distinto de cero;
- `close <= EMA20 + 2 * ATR14`;
- régimen activo: sesión configurada en la zona horaria elegida (por defecto
  `12–20 UTC`), sin fin de semana, liquidez `>= 0.6` veces su media,
  volatilidad `<= 2.0` veces su media y `10 <= ADX14 <= 25`.

### 7.3 Salida

- Stop-loss duro: `2.5%` (`stoploss` coherente con `risk.stop_loss_pct`).
- Take-profit: `2R` (`5%` con el stop actual).
- Trailing: se activa a `1.5R` de beneficio y sigue a `0.75 * ATR14`.
- Deterioro de tendencia: `EMA50(4h) < EMA200(4h)` o `20` cierres
  consecutivos de 1h por debajo de `EMA50(1h)`.
- Protecciones de Freqtrade: `StoplossGuard` (3 stops en 1440 minutos, bloqueo
  720) y `CooldownPeriod` (240 minutos).

### 7.4 Riesgo

- Stake calculado para arriesgar `0.75%` del capital con el stop configurado
  (aproximadamente `30%` del capital con stop `2.5%`).
- Máximo una posición abierta; BTC y ETH compiten por el mismo cupo.
- Límite de pérdida diaria `1.5%`: al alcanzarlo se rechazan entradas nuevas.
- `3` pérdidas consecutivas ⇒ cooldown de `12` horas.
- Stake mínimo `5 USDT`; si no se puede respetar el riesgo, se rechaza.
- Sin promediar a la baja, sin apalancamiento y sin cortos.

Implementación: `risk/position_sizing.py`, `risk/risk_manager.py` y los ganchos
de la estrategia (`custom_stake_amount`, `confirm_trade_entry`,
`custom_stoploss`, `custom_exit`).

---

## 8. Datos y persistencia

- **Velas históricas:** descargadas por Freqtrade en formato feather dentro de
  `user_data/data/binance/`. Los backtests usan `--timerange`; Freqtrade
  descarta las primeras 1000 velas de 1h para calentamiento de indicadores.
- **Trades simulados:** `user_data/tradesv3.dryrun.sqlite`, gestionada por
  Freqtrade. El panel la abre en modo sólo lectura (`mode=ro`).
- **Auditoría:** `user_data/cryptobot_audit.sqlite`, tabla de eventos con
  timestamp, tipo, par y detalles JSON. La escribe la estrategia, el riesgo y
  las acciones del panel.
- **Notificaciones:** `user_data/notifications.jsonl`, una línea JSON por aviso.
- **Backtests:** ZIP en `user_data/backtest_results/` con trades, configuración
  y copia de la estrategia.
- **Secretos:** `user_data/secrets.env`, con claves
  `CRYPTOBOT_TELEGRAM_TOKEN`, `CRYPTOBOT_TELEGRAM_CHAT_ID` y
  `CRYPTOBOT_WEBHOOK_URL`. Tienen prioridad sobre las variables del sistema.
- **PID del bot:** `user_data/logs/dashboard_bot.json`, para adoptar el proceso
  al reabrir el panel.

---

## 9. Observabilidad y diagnóstico

- **Logs de Freqtrade:** capturados por `BotProcess` en un `LogBuffer` con
  secuencia y visibles en *Registro*.
- **Logs de tareas:** `JobManager` captura stdout/stderr de cada subproceso.
- **Auditoría:** eventos como `bot_start`, decisiones de entrada/salida,
  bloqueos de riesgo, rechazos y acciones del panel.
- **Notificaciones:** historial JSONL y prueba de canales desde *Conexiones*.
- **Estado resumido:** `scripts/status.py --events N`.
- **Preflight:** `scripts/preflight.py` o `dashboard.py --check --no-live`
  (imprime JSON con versión, configuración, entorno, avisos y análisis).

---

## 10. Pruebas y calidad

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check . --exclude .venv
```

- **160 pruebas** en `tests/`, ejecutadas con `pytest`.
- Lint con `ruff` (reglas `E,F,I,UP,B,SIM`, longitud de línea 100, Python 3.12).
- Las pruebas de UI usan `config/config.example.json` vía `conftest.py` y no
  necesitan navegador ni conexión a Binance.
- La UI se validó además con Chrome headless (escritorio y móvil) sin errores de
  consola.

---

## 11. Decisiones y compromisos

- **Sin autenticación en el panel:** pensado para una persona en la misma
  máquina. Exponerlo en red requiere `--allow-remote` y un proxy con
  autenticación por delante.
- **Sin API server de Freqtrade:** el panel lee la base de trades y lanza
  procesos; no depende de `freqtrade` como servicio.
- **Una tarea a la vez:** evita conflictos sobre `user_data/data` y resultados.
- **Una posición a la vez:** simplifica el riesgo y cumple el límite duro.
- **Secretos sólo locales:** nunca se escriben en `config.json` ni en el
  frontend; la UI muestra pistas enmascaradas.
- **Docker sólo documentado:** el `docker-compose.yml` se validó como YAML pero
  no se ejecutó por falta de Docker/WSL2 en el entorno de desarrollo.

---

## 12. Resultados de referencia

Todos los resultados son de backtest con 100 USDT iniciales, spot, sin
apalancamiento, máximo 1 operación abierta y comisión de `0.1%` por lado. No se
inventaron ni extrapolaron métricas.

### 12.1 Período completo y comparación por par

| Ejecución | Período efectivo | Trades | Ganadoras | Acierto | Rentabilidad | Profit factor | Drawdown máx. | Comisiones |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| BTC + ETH | 2023-10-12 → 2026-11-01 | 53 | 25 | 47.17% | **+10.68%** | 1.572 | 3.44% | 3.30 USDT |
| BTC solo | 2023-10-12 → 2026-11-01 | 32 | 12 | 37.50% | **+0.65%** | 1.055 | 3.60% | 1.92 USDT |
| ETH solo | 2023-10-12 → 2026-11-01 | 31 | 17 | 54.84% | **+10.53%** | 2.039 | 3.19% | 1.93 USDT |

Desglose por par en la ejecución conjunta:

| Par | Trades | Neto | Acierto | Drawdown |
|---|---:|---:|---:|---:|
| BTC/USDT | 30 | -0.40 USDT | 36.7% | 4.1% |
| ETH/USDT | 23 | +11.08 USDT | 60.9% | 0.8% |

### 12.2 Subperíodos

| Período | Trades | Acierto | Rentabilidad | Profit factor | Drawdown máx. | Comisiones |
|---|---:|---:|---:|---:|---:|---:|
| 2024 | 18 | 50.00% | **+3.23%** | 1.494 | 3.42% | 1.07 USDT |
| 2025 | 18 | 44.44% | **+1.75%** | 1.282 | 1.80% | 1.07 USDT |
| 2026 (ene–oct) | 12 | 41.67% | **+3.65%** | 2.004 | 1.59% | 0.73 USDT |

### 12.3 Lectura honesta

La muestra es corta (53 trades), la ganancia depende casi por completo de
ETH/USDT y BTC/USDT queda ligeramente negativo. Los umbrales se eligieron tras
analizar estos mismos datos, por lo que existe riesgo de overfitting. La
configuración se comparó en dos semestres (`2023-09 → 2025-05` y
`2025-05 → 2026-11`), pero antes de considerar la estrategia madura hace falta
walk-forward/out-of-sample y validación con costes reales de ejecución.

### 12.4 Comandos de backtest

```powershell
# Período completo
.\.venv\Scripts\python.exe scripts\backtest.py --timerange 20230901-20261101

# Subperíodos
.\.venv\Scripts\python.exe scripts\backtest.py --timerange 20240101-20250101
.\.venv\Scripts\python.exe scripts\backtest.py --timerange 20250101-20260101
.\.venv\Scripts\python.exe scripts\backtest.py --timerange 20260101-20261101

# Regenerar reporte de un ZIP existente
.\.venv\Scripts\python.exe scripts\backtest.py --report-only user_data\backtest_results\backtest-full-20230901-20261101.zip
```

---

## 13. Limitaciones conocidas y próximos pasos

- Resultados de backtest, no de operación real; no garantizan rentabilidad.
- Muestra corta y dependencia de ETH/USDT; posible overfitting.
- No se modelan slippage ni profundidad de mercado más allá de lo que hace
  Freqtrade.
- Binance puede estar restringido geográficamente o sufrir cortes; `--no-live`
  permite trabajar con datos locales.
- Docker queda documentado pero no probado en ejecución.
- `config/config.json` es local y debe copiarse del ejemplo en cada instalación.

Mejoras recomendadas:

1. Walk-forward con ventanas móviles y un período fuera de muestra.
2. Slippage y comisiones variables por exchange.
3. Evaluar más pares con filtros de liquidez.
4. Medir degradación entre backtest y dry-run prolongado.
5. Antes de considerar dinero real: meses de dry-run estable, revisión de
   riesgo y una decisión explícita fuera del código.
