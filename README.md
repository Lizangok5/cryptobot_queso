# CryptoBot v0.1

Bot de trading algorítmico **sólo para dry-run** sobre Freqtrade, con estrategia
de seguimiento de tendencia para `BTC/USDT` y `ETH/USDT`, gestión de riesgo
propia, backtesting con comisiones, auditoría en SQLite y pruebas automatizadas.

> **Aviso:** este proyecto es educativo. Los resultados de backtest no son una
> promesa de rentabilidad. La versión 0.1 no puede operar con dinero real:
> `dry_run` es obligatorio, no se usan claves privadas y no existe código de
> retiros ni de apalancamiento.

---

## 1. Qué incluye

- Estrategia Trend Following en `user_data/strategies/TrendFollowingStrategy.py`.
- Tendencia estructural en 4h y entradas en 1h.
- Indicadores con TA-Lib: EMA20/50/200, RSI14, ATR14 y media de volumen 20.
- Gestión de riesgo independiente y testeable: tamaño por riesgo, límite de
  pérdida diaria, máximo de operaciones, rachas y bloqueo por pérdidas.
- Stop-loss duro, take-profit por múltiplo de riesgo, trailing por ATR y salida
  por deterioro de tendencia.
- Backtesting con comisiones, resultados persistidos y reporte propio.
- Auditoría de decisiones y eventos en SQLite.
- Scripts de descarga, backtest, preflight y estado.
- Panel web local (sólo biblioteca estándar) para controlar el bot, ver el
  análisis de mercado, editar la configuración, probar notificaciones y lanzar
  tareas.
- Docker Compose de ejemplo (validado como YAML; no ejecutado en este entorno).
- 160 pruebas con `pytest` y lint con `ruff`.

---

## 2. Arquitectura

```text
cryptobot_v0.1/
├── config/
│   ├── config.example.json     # configuración segura de ejemplo
│   ├── config.json             # copia local, ignorada por git
│   └── settings.py             # validación tipada + guardián de seguridad
├── core/
│   ├── indicators.py           # EMA, RSI, ATR, volumen con TA-Lib
│   ├── market_analysis.py      # condiciones vectorizadas, sin lookahead
│   └── signal_analysis.py      # señales y etiquetas para Freqtrade
├── risk/
│   ├── position_sizing.py      # stake por riesgo y rechazos por mínimos
│   └── risk_manager.py         # límites, pérdida diaria, rachas, cooldown
├── analytics/
│   ├── market_context.py       # análisis de mercado compartido (panel/asesor)
│   ├── performance.py          # métricas, equity, drawdown, comisiones
│   └── trade_statistics.py     # lectura de backtest/SQLite y reportes
├── storage/
│   └── database.py             # log de auditoría SQLite
├── ui/                         # panel web local (HTTP + SSE, sin dependencias)
│   ├── app.py                  # fachada de estado y acciones
│   ├── server.py               # servidor HTTP, seguridad y streaming
│   ├── bot.py                  # ciclo de vida del proceso de Freqtrade
│   ├── analyzer.py             # análisis periódico con datos en vivo/locales
│   ├── config_editor.py        # edición validada y escritura atómica
│   ├── secrets.py              # secretos locales fuera de config.json
│   ├── jobs.py                 # descarga, backtest, asesor y preflight
│   └── static/                 # HTML, CSS y JavaScript sin dependencias
├── user_data/
│   ├── strategies/TrendFollowingStrategy.py
│   ├── data/binance/           # OHLCV descargado (no versionado)
│   ├── backtest_results/       # resultados finales (no versionados)
│   ├── secrets.env             # tokens locales (ignorado por git)
│   └── logs/                   # logs de ejecución (no versionados)
├── scripts/
│   ├── dashboard.py            # entrada del panel local
│   ├── download_data.py
│   ├── backtest.py
│   ├── preflight.py
│   └── status.py
├── tests/                      # 160 pruebas
├── docker-compose.yml
├── requirements-dev.txt
├── pyproject.toml
└── README.md
```

Freqtrade es el motor: no se reimplementan órdenes, cartera, exchange, base de
datos de trades ni el bucle de trading. CryptoBot aporta la estrategia, la capa
de riesgo, la analítica y las salvaguardas.

---

## 3. Requisitos

Probado en:

| Componente | Versión |
|---|---|
| Windows | 11 |
| Python | 3.12.10 |
| Freqtrade | 2026.10 |
| TA-Lib | 0.8.3.post1 |
| pandas | 3.1.1 |
| numpy | 2.5.5 |
| CCXT | 4.5.94 |
| Git | 2.56.1 |

Docker y WSL2 **no** están instalados en el entorno de desarrollo. El archivo
`docker-compose.yml` se entrega y se validó con PyYAML, pero **no se ejecutó**.

---

## 4. Instalación en Windows

```powershell
# 1. Crear el entorno virtual
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Actualizar pip e instalar dependencias
python -m pip install --upgrade pip
pip install -r requirements-dev.txt

# 3. Crear la configuración local a partir del ejemplo seguro
Copy-Item config\config.example.json config\config.json
```

Si TA-Lib intenta compilar en Windows, instalá primero el wheel de CPython 3.12:

```powershell
pip install TA-Lib==0.8.3.post1
```

También podés usar `.\.venv\Scripts\python.exe -m pip ...` sin activar el
entorno. Todos los comandos del README funcionan con esa forma.

### Variables de entorno

- `CRYPTOBOT_CONFIG`: ruta alternativa al JSON de configuración. Si no se
  define, se usa `config/config.json` y, si no existe, `config/config.example.json`.
- El archivo `.env.example` documenta variables opcionales; no se cargan
  secretos automáticamente.

---

## 5. Configuración y seguridad

La configuración de Freqtrade y la sección propia `cryptobot` viven en el mismo
JSON. `config/settings.py` valida ambas y aborta si algo es inseguro.

Límites duros de la versión 0.1:

- `dry_run` debe ser `true`.
- `trading_mode` debe ser `spot`; `margin_mode` vacío.
- Sin `exchange.api_key`, `exchange.key` ni `exchange.secret`.
- `max_open_trades` exactamente `1`.
- Riesgo por operación entre `0.5%` y `1%` (configurado: `0.75%`).
- Pérdida diaria máxima `<= 1.5%` (configurada: `1.5%`).
- `stoploss` debe coincidir con `risk.stop_loss_pct` (configurado: `-2.5%`).
- `minimal_roi` vacío: el take-profit se gestiona en la estrategia.
- Filtro de régimen configurado: sesión `12–20 UTC` de lunes a viernes,
  liquidez/volatilidad razonables y `ADX14(1h)` entre `10` y `25` (evita
  tendencias demasiado débiles y también las sobrecalentadas).
- Sin apalancamiento, sin cortos y sin promediar pérdidas.

Comprobación rápida:

```powershell
.\.venv\Scripts\python.exe scripts\preflight.py
```

El script verifica Python, Freqtrade, TA-Lib, pandas, numpy, configuración,
seguridad, datos descargados y el YAML de Docker Compose.

### Cómo verificar que no opera con dinero real

1. `config/config.json` tiene `"dry_run": true` y `"trading_mode": "spot"`.
2. `exchange.api_key` y `exchange.secret` están vacíos.
3. La estrategia aborta en `bot_start` si `dry_run` no es `true`, si el modo no
   es spot, si hay claves o si `max_open_trades` no coincide.
4. `can_short = False` y `leverage()` devuelve `1.0`.
5. No hay funciones de retiro ni de transferencia en el código.
6. En el log de Freqtrade aparece:
   `Dry run is enabled. All trades are simulated.`
7. La base `user_data/tradesv3.dryrun.sqlite` es la base de simulación de
   Freqtrade. No hay claves reales configuradas.

---

## 6. Estrategia

### Temporalidades

- **4h:** tendencia estructural con `@informative("4h")`.
- **1h:** entrada y gestión de la operación.

### Entrada (`trend_pullback`)

Se requiere simultáneamente:

- `EMA50(4h) > EMA200(4h)` (tendencia de fondo alcista).
- `close(4h) > EMA50(4h)` (precio por encima de la media de tendencia 4h).
- `close(1h) > EMA50(1h)`.
- `EMA20(1h) > EMA50(1h)` (impulso de corto plazo alineado).
- Recuperación de `EMA20(1h)`: el cierre cruza de abajo hacia arriba.
- `RSI14` entre `50` y `68` (impulso sano, sin sobrecompra extrema).
- Volumen de la vela por encima de su media de 20 y distinto de cero.
- Precio no extendido: `close <= EMA20 + 2 * ATR14`.
- Contexto de régimen (1h): horario `12–20 UTC` sin fines de semana,
  liquidez y volatilidad dentro de rango y `10 <= ADX14 <= 25`.

### Salida

- **Stop-loss duro:** `2.5%` (configurable).
- **Take-profit:** `2R` (`5%` con el stop actual).
- **Trailing:** se activa a `1.5R` de beneficio y sigue a `0.75 * ATR14`.
- **Deterioro de tendencia:** `EMA50(4h) < EMA200(4h)` o `20` cierres
  consecutivos de 1h por debajo de `EMA50(1h)`.
- **Protecciones de Freqtrade:** `StoplossGuard` (3 stops en 1440 minutos,
  bloqueo de 720) y `CooldownPeriod` (240 minutos).

Todas las condiciones usan la vela actual y anteriores (`shift(1)`); no se usan
`shift(-n)` ni índices futuros.

### Riesgo

- Capital inicial simulado: `100 USDT`.
- Riesgo por operación: `0.75%` (`0.75 USDT` con 100 USDT).
- Stop del `2.5%` => stake aproximado `30%` del capital por operación.
- Máximo `1` operación abierta; BTC y ETH compiten por el mismo cupo.
- Pérdida diaria máxima: `1.5%`; al alcanzarla se rechazan entradas.
- `3` pérdidas consecutivas => cooldown de `12` horas.
- Stake mínimo: `5 USDT`; se rechaza la entrada si no se puede respetar el riesgo.
- No se promedia a la baja ni se aumenta el tamaño de una posición perdedora.

---

## 7. Datos históricos

Los datos se descargan de Binance spot con Freqtrade:

```powershell
.\.venv\Scripts\python.exe scripts\download_data.py --timerange 20230901-20261101
```

Resultado real de la descarga:

| Par | 1h | 4h |
|---|---:|---:|
| BTC/USDT | 27.999 velas | 6.999 velas |
| ETH/USDT | 27.999 velas | 6.999 velas |

Cobertura de los archivos: `2023-09-01` a `2026-11-10`. Los backtests usan
`--timerange 20230901-20261101`, por lo que el corte efectivo es
`2026-11-01`. Freqtrade descarta las primeras 1000 velas de 1h para el
calentamiento de indicadores; por eso el backtest completo empieza el
`2023-10-20`.

Los archivos están en `user_data/data/binance/` y no se versionan.

---

## 8. Backtesting

Comando principal:

```powershell
.\.venv\Scripts\python.exe scripts\backtest.py --timerange 20230901-20261101
```

El script ejecuta `freqtrade backtesting` con:

- estrategia `TrendFollowingStrategy`;
- comisión `0.1%` por lado (`--fee 0.001`);
- `--enable-protections`;
- exportación de trades;
- directorio `user_data/backtest_results/`.

Al terminar, lee el ZIP real de Freqtrade y calcula el reporte con
`analytics/performance.py` y `analytics/trade_statistics.py`.

### Resultados reales

Todos los resultados usan 100 USDT iniciales, spot, sin apalancamiento, máximo
1 operación abierta y comisión de 0.1% por lado. No se han inventado ni
extrapolado métricas.

#### Período completo y comparación por par

| Ejecución | Período efectivo | Trades | Ganadoras | Acierto | Rentabilidad | Profit factor | Drawdown máx. | Comisiones |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| BTC + ETH | 2023-10-12 → 2026-11-01 | 53 | 25 | 47.17% | **+10.68%** | 1.572 | 3.44% | 3.30 USDT |
| BTC solo | 2023-10-12 → 2026-11-01 | 32 | 12 | 37.50% | **+0.65%** | 1.055 | 3.60% | 1.92 USDT |
| ETH solo | 2023-10-12 → 2026-11-01 | 31 | 17 | 54.84% | **+10.53%** | 2.039 | 3.19% | 1.93 USDT |

En la ejecución conjunta, el desglose por par fue:

| Par | Trades | Neto | Acierto | Drawdown |
|---|---:|---:|---:|---:|
| BTC/USDT | 30 | -0.40 USDT | 36.7% | 4.1% |
| ETH/USDT | 23 | +11.08 USDT | 60.9% | 0.8% |

#### Subperíodos

| Período | Trades | Acierto | Rentabilidad | Profit factor | Drawdown máx. | Comisiones |
|---|---:|---:|---:|---:|---:|---:|
| 2024 | 18 | 50.00% | **+3.23%** | 1.494 | 3.42% | 1.07 USDT |
| 2025 | 18 | 44.44% | **+1.75%** | 1.282 | 1.80% | 1.07 USDT |
| 2026 (ene–oct) | 12 | 41.67% | **+3.65%** | 2.004 | 1.59% | 0.73 USDT |

Lectura honesta: mejora el resultado histórico y reduce el drawdown frente a la
configuración anterior, con los tres subperíodos positivos, pero la muestra es
corta (53 trades), la ganancia depende casi por completo de ETH/USDT y BTC/USDT
queda ligeramente negativo. Los umbrales se eligieron tras analizar estos
mismos datos, así que existe riesgo de overfitting. No es una estrategia
validada para dinero real.

La configuración actual viene de comparar variantes sobre el mismo período y
descartar las que no eran consistentes en los dos semestres del histórico
(`2023-09 → 2025-05` y `2025-05 → 2026-11`). Aun así, hace falta
walk-forward/out-of-sample antes de considerarla madura.

### Resultados guardados

```text
user_data/backtest_results/
├── backtest-full-20230901-20261101.zip
├── backtest-btc-20230901-20261101.zip
├── backtest-eth-20230901-20261101.zip
├── backtest-2024.zip
├── backtest-2025.zip
└── backtest-2026.zip
```

Cada ZIP contiene los trades, la configuración y una copia de la estrategia.
Para volver a generar el reporte sin ejecutar el backtest:

```powershell
.\.venv\Scripts\python.exe scripts\backtest.py --report-only user_data\backtest_results\backtest-full-20230901-20261101.zip
```

También se puede usar el comando nativo de Freqtrade:

```powershell
.\.venv\Scripts\python.exe -m freqtrade backtesting-show --backtest-directory user_data/backtest_results
```

### Comandos de subperíodos

```powershell
.\.venv\Scripts\python.exe scripts\backtest.py --timerange 20240101-20250101
.\.venv\Scripts\python.exe scripts\backtest.py --timerange 20250101-20260101
.\.venv\Scripts\python.exe scripts\backtest.py --timerange 20260101-20261101
```

---

## 9. Dry-run

Comando:

```powershell
.\.venv\Scripts\python.exe -m freqtrade trade `
  --config config/config.json `
  --strategy TrendFollowingStrategy `
  --userdir user_data `
  --dry-run
```

Detener con `Ctrl+C`. En la prueba real de este proyecto se ejecutó durante
unos 90 segundos y se verificó:

- `Instance is running with dry_run enabled`.
- `Dry run is enabled. All trades are simulated.`
- `CryptoBot iniciado en dry-run spot. Pares=BTC/USDT, ETH/USDT riesgo/operación=0.75%`.
- `user_data/cryptobot_audit.sqlite` con el evento `bot_start`.
- `user_data/tradesv3.dryrun.sqlite` con `0` trades y `0` posiciones abiertas
  (no hubo señal en la ventana corta).
- Sin claves privadas y sin órdenes reales.

El log de la prueba está en `user_data/logs/dry_run_console.log`.

Para inspeccionar el estado:

```powershell
.\.venv\Scripts\python.exe scripts\status.py --events 20
```

### Reiniciar la auditoría

El log de auditoría es local y no se versiona. Para empezar de cero:

```powershell
Remove-Item user_data\cryptobot_audit.sqlite -ErrorAction SilentlyContinue
```

La estrategia sólo escribe auditoría en `dry_run` y `live`; en backtest no
genera miles de eventos.

---

## 10. Panel de control local

El panel es un servidor HTTP que sólo usa la biblioteca estándar de Python y una
página estática. No es necesario instalar Flask, FastAPI ni Node. Arranca el
bot, muestra el análisis de mercado en vivo, edita la configuración con las
mismas validaciones que el guardián de seguridad y lanza las tareas auxiliares.

### Arranque

```powershell
.\.venv\Scripts\python.exe scripts\dashboard.py
```

Abre automáticamente `http://127.0.0.1:8787/`. Opciones:

```powershell
# Sin abrir el navegador y en otro puerto
.\.venv\Scripts\python.exe scripts\dashboard.py --port 9000 --no-open

# Sólo datos locales (no consulta Binance)
.\.venv\Scripts\python.exe scripts\dashboard.py --no-live

# Validar configuración y entorno, imprimir JSON y salir
.\.venv\Scripts\python.exe scripts\dashboard.py --check --no-live
```

El panel escucha en `127.0.0.1` por defecto. `--host 0.0.0.0` exige además
`--allow-remote`; no se recomienda exponerlo: no tiene autenticación y está
pensado para una sola persona en la misma máquina.

### Qué permite hacer

- **Panel**: estado del proceso, decisión operativa, riesgo diario, equity,
  curva de equity/PnL acumulado, profit factor, drawdown máximo, mejores y
  peores operaciones, posiciones y avisos del entorno. Incluye una guía de
  primeros pasos cuando todavía no hay datos ni operaciones.
- **Mercado**: checklist de condiciones por par, RSI, ADX (mínimo y máximo),
  liquidez, volatilidad, serie de cierres y origen de los datos (en vivo o
  feather).
- **Operaciones**: posiciones abiertas e historial (hasta 50 cierres) leído en
  modo sólo lectura desde `user_data/tradesv3.dryrun.sqlite`, con búsqueda por
  texto y filtro por par.
- **Configuración**: edición de `strategy`, `risk`, `regime` (incluido
  `max_adx`) y `notifications`, más la lista de pares. Al guardar se validan los
  límites y se recalculan `stoploss`, `dry_run_wallet`, `max_open_trades`,
  `timeframe`, `minimal_roi` y `exchange.pair_whitelist`. Se escribe de forma
  atómica y se conserva un `.bak`. La interfaz marca los cambios sin guardar,
  pide confirmación al salir si hay ediciones pendientes y no las pisa cuando
  llega una actualización en vivo.
- **Conexiones**: tokens de Telegram y URL de webhook en
  `user_data/secrets.env` (ignorado por git). La interfaz sólo muestra pistas
  enmascaradas y permite enviar un mensaje de prueba. **Nunca** se guardan
  secretos en `config.json`.
- **Datos y backtest**: descarga OHLCV, backtest, asesor y preflight como
  procesos separados, con salida en streaming, botón para copiar el comando y
  contador de líneas. Sólo se ejecuta una tarea a la vez.
- **Registro**: consola del bot y de las tareas, auditoría SQLite,
  notificaciones JSONL y acciones del propio panel. Permite filtrar por texto,
  ver sólo errores y conservar la posición de lectura al refrescar.

### Atajos y accesibilidad

- `Alt+1` … `Alt+7` cambian de sección; cada sección tiene enlace directo por
  hash (`#operaciones`, `#configuracion`, etc.).
- Indicador de conexión en tiempo real (`Conectando…`, `En vivo`,
  `Reconectando…`) en la cabecera.
- Enlace "Saltar al contenido", foco visible, modal con trampa de foco y
  restauración, avisos con `role="status"`/`alert`, soporte de
  `prefers-reduced-motion`, navegación con etiquetas también en móvil y
  contraste de texto secundario mejorado.

### Comportamiento y seguridad

- Las acciones `POST` exigen la cabecera `X-CryptoBot-UI: 1` y comprueban
  `Origin`/`Host`; además hay CSP, `X-Frame-Options: DENY`, límite de cuerpo y
  protección contra rutas fuera de `ui/static`.
- El bot se lanza con la configuración validada y `--dry-run`. Si el panel se
  cierra, el proceso de Freqtrade sigue vivo; al reabrir el panel se adopta el
  PID guardado en `user_data/logs/dashboard_bot.json`.
- **No ejecutes a la vez** el panel y el watchdog `scripts/run_bot.ps1` o la
  tarea de inicio automático: ambos usan la misma base de datos dry-run.
- Los secretos del archivo `secrets.env` tienen prioridad sobre las variables de
  entorno del sistema. Los nombres esperados son `CRYPTOBOT_TELEGRAM_TOKEN`,
  `CRYPTOBOT_TELEGRAM_CHAT_ID` y `CRYPTOBOT_WEBHOOK_URL`.
- Si Binance no es accesible, `--no-live` mantiene el análisis y los backtests
  con los archivos feather descargados; el bot puede arrancar igualmente, pero
  sus velas en vivo dependerán de la conexión.

---

## 11. Pruebas y calidad

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check . --exclude .venv
```

Estado real de la entrega:

- **160 pruebas pasan**.
- `ruff check . --exclude .venv`: **All checks passed**.
- `freqtrade show-config` y `freqtrade list-strategies` validan la configuración
  y la estrategia.

Cobertura de pruebas:

- indicadores y ausencia de lookahead;
- condiciones de entrada/salida y etiquetas;
- contrato de la estrategia y protecciones;
- sizing, límites, pérdida diaria y rachas;
- métricas, drawdown, comisiones y lectura de JSON/ZIP/SQLite de Freqtrade;
- validación de seguridad y configuración;
- auditoría SQLite;
- panel: editor de configuración, secretos, búfer de logs, análisis en vivo y
  sin conexión, fachada `AppState` y servidor HTTP (rutas, seguridad, SSE).

---

## 12. Docker Compose

El archivo `docker-compose.yml` usa `freqtradeorg/freqtrade:2026.10`, monta
`user_data`, `config`, `core`, `risk`, `analytics`, `storage` y `scripts`, y
ejecuta `trade --dry-run`.

```powershell
docker compose up -d
docker compose logs -f
docker compose down
```

**No se ejecutó en este entorno** porque no hay Docker, WSL2 ni virtualización
activa. Sí se validó la sintaxis YAML con PyYAML:

```powershell
.\.venv\Scripts\python.exe -c "import yaml; print(yaml.safe_load(open('docker-compose.yml', encoding='utf-8'))['services'])"
```

---

## 13. Limitaciones y siguientes pasos

- Los resultados son de backtest, no de operación real. No garantizan
  rentabilidad futura.
- La muestra es corta (53 trades en el período completo). El resultado es
  positivo en los tres subperíodos, pero depende de ETH/USDT y BTC/USDT queda
  ligeramente negativo.
- La configuración final se eligió tras un análisis de sensibilidad. Ese
  análisis puede introducir overfitting; antes de operar en real haría falta
  walk-forward, out-of-sample y validación con costes reales de ejecución.
- No se modelan slippage ni profundidad de mercado más allá de lo que hace
  Freqtrade con las órdenes configuradas.
- Binance puede estar restringido geográficamente o sufrir cortes. La descarga y
  el dry-run se probaron, pero en la última sesión las velas en vivo por
  WebSocket sufrieron timeouts; el análisis offline siguió funcionando.
- El bot no usa apalancamiento, futuros, cortos ni retiros.
- No se expone el API server de Freqtrade. Las notificaciones de Telegram y
  webhook son opcionales y sus secretos se guardan fuera de `config.json`.
- El panel no tiene autenticación: está pensado para `127.0.0.1`. Exponerlo en
  red requiere `--allow-remote` y un proxy con autenticación por delante.
- Docker queda documentado pero no probado en ejecución.
- `config/config.json` es local y está ignorado por git; hay que copiarlo del
  ejemplo en cada instalación.

Mejoras recomendadas:

1. Walk-forward con ventanas móviles y un período totalmente fuera de muestra.
2. Añadir slippage y comisiones variables por exchange.
3. Evaluar más pares y filtrar por liquidez.
4. Medir la degradación entre backtest y dry-run prolongado.
5. Antes de considerar dinero real, exigir varios meses de dry-run estable,
   revisión de riesgo y una decisión explícita fuera del código.

---

## 14. Solución de problemas

**`freqtrade` no se reconoce como comando**

Usá el intérprete del entorno:

```powershell
.\.venv\Scripts\python.exe -m freqtrade --version
```

**TA-Lib falla al instalar**

Asegurate de usar Python 3.12 y el wheel `TA-Lib==0.8.3.post1` para Windows.
Si pip intenta compilar, instalá el wheel precompilado correspondiente a
`cp312` y `win_amd64`.

**Falta `config/config.json`**

```powershell
Copy-Item config\config.example.json config\config.json
```

**El dry-run avisa de desfase de reloj**

Sincronizá el reloj de Windows (NTP). Freqtrade advirtió un desfase de unos
4.9 segundos en la prueba; no impidió arrancar, pero conviene corregirlo.

**Error de geobloqueo del exchange**

Binance puede rechazar peticiones según la región. No se recomienda evadir
restricciones; usá una red y un exchange permitidos, y ajustá la configuración
sólo si la versión lo admite.

**Quiero usar otra ruta de configuración**

Definí `CRYPTOBOT_CONFIG` antes de arrancar:

```powershell
$env:CRYPTOBOT_CONFIG = "C:\ruta\a\config.json"
```

La estrategia y los scripts leen esa variable; Freqtrade también debe recibir
`--config` con la misma ruta.

---

## 15. Descargo de responsabilidad

Este software se entrega con fines educativos y de investigación. No es asesoría
financiera. El trading de criptomonedas implica riesgo de pérdida. La versión
0.1 está diseñada para **no** operar con dinero real; no elimines las
validaciones de seguridad ni configures claves privadas para intentar saltarte
ese diseño.
