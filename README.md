# CryptoBot v0.1

Bot de trading algorítmico **educativo y sólo para simulación (dry-run)** sobre
[Freqtrade](https://www.freqtrade.io/), pensado para `BTC/USDT` y `ETH/USDT`.
Incluye una estrategia de seguimiento de tendencia, gestión de riesgo propia,
backtesting con comisiones, auditoría local y un **panel web** para usar el bot
sin tocar la línea de comandos.

> **Importante:** este proyecto no opera con dinero real. Usa `dry_run=true`
> de forma obligatoria, no pide claves privadas, no admite apalancamiento ni
> cortos y no tiene funciones de retiro. Los resultados de backtest son
> históricos y no garantizan ganancias futuras.

¿Buscás el detalle técnico de cada carpeta, módulo y decisión de diseño?
Está en **[ARQUITECTURA.md](ARQUITECTURA.md)**.

---

## 1. Qué vas a poder hacer

- Abrir un panel en el navegador y ver el estado del bot, el mercado y las
  operaciones simuladas.
- Descargar datos históricos y correr un backtest con un botón.
- Editar la configuración con validaciones de seguridad y guardar copias.
- Iniciar y detener el bot en modo simulado (`dry-run`).
- Ver la curva de equity, el PnL, el drawdown y las estadísticas de las
  operaciones.
- Probar notificaciones opcionales (Telegram o webhook) sin guardar secretos
  en `config.json`.
- Revisar logs, auditoría y tareas en curso.

Todo funciona en tu computadora, en `127.0.0.1`, sin instalar servidores web ni
dependencias de frontend.

---

## 2. Inicio rápido (Windows)

Requisitos: Windows 11, Python 3.12 y PowerShell. El proyecto fue probado con
Freqtrade 2026.10, TA-Lib 0.8.3.post1, pandas 3.1.1 y numpy 2.5.5.

Copiá y pegá estos comandos en PowerShell, desde la carpeta del proyecto:

```powershell
# 1. Crear el entorno virtual del proyecto
py -3.12 -m venv .venv

# 2. Instalar dependencias (Freqtrade, TA-Lib, pytest, ruff, etc.)
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# 3. Crear tu configuración local segura a partir del ejemplo
Copy-Item config\config.example.json config\config.json

# 4. Comprobar que el entorno y la configuración están bien
.\.venv\Scripts\python.exe scripts\preflight.py

# 5. Abrir el panel de control
.\.venv\Scripts\python.exe scripts\dashboard.py
```

El último comando abre solo el navegador en **http://127.0.0.1:8787/**.

> Si `pip install` falla al compilar TA-Lib en Windows, instalá primero el
> wheel precompilado para CPython 3.12 y después repetí el paso 2:
>
> ```powershell
> .\.venv\Scripts\python.exe -m pip install TA-Lib==0.8.3.post1
> ```

No hace falta activar el entorno virtual: todos los comandos usan
`.\.venv\Scripts\python.exe` directamente. En Linux o macOS los comandos son
equivalentes con `.venv/bin/python`, aunque el proyecto se desarrolló y probó en
Windows.

---

## 3. Abrir y usar el panel

### Cómo abrirlo, cambiarlo de puerto o cerrarlo

```powershell
# Uso normal: abre http://127.0.0.1:8787/ en el navegador
.\.venv\Scripts\python.exe scripts\dashboard.py

# Si el puerto 8787 está ocupado, usar otro
.\.venv\Scripts\python.exe scripts\dashboard.py --port 9000

# No abrir el navegador automáticamente
.\.venv\Scripts\python.exe scripts\dashboard.py --no-open

# Trabajar sólo con los datos ya descargados (sin consultar Binance)
.\.venv\Scripts\python.exe scripts\dashboard.py --no-live

# Validar configuración y entorno, imprimir el resultado y salir
.\.venv\Scripts\python.exe scripts\dashboard.py --check --no-live
```

- Mientras el panel esté abierto, dejá la ventana de PowerShell abierta.
- **Para cerrar el panel:** presioná `Ctrl+C` en esa ventana.
- Cerrar el panel **no detiene el bot** si está corriendo. Para detenerlo,
  volvé a abrir el panel y usá el botón **Detener bot**.
- El panel escucha sólo en tu computadora. Exponerlo en la red no es
  recomendable: no tiene usuario ni contraseña.

### Secciones del panel

La barra lateral tiene siete secciones. Arriba siempre ves el estado del bot
(`Detenido` / `En ejecución`), el precio de BTC y ETH, y el indicador de
conexión en tiempo real (`Conectando…`, `En vivo`, `Reconectando…`).

| Sección | Para qué sirve |
|---|---|
| **Panel** | Resumen general: estado del bot, decisión actual, riesgo del día, equity, PnL, curva de equity, profit factor, drawdown, mejores/peores operaciones y posiciones abiertas. Si es tu primera vez, muestra una lista de **primeros pasos**. |
| **Mercado** | Análisis por par (`BTC/USDT`, `ETH/USDT`): si se cumplen las condiciones de entrada, RSI, ADX, liquidez, volatilidad y una pequeña serie de precios. Indica si los datos son en vivo o locales. |
| **Operaciones** | Posiciones abiertas e historial de las últimas 50 operaciones cerradas. Podés buscar por texto o filtrar por par, y ver la curva de equity simulada. |
| **Configuración** | Editar estrategia, riesgo, régimen de mercado (incluida la zona horaria de la sesión), pares y notificaciones. Al guardar se validan todos los límites de seguridad y se recalcula lo necesario. También podés descartar cambios y recargar desde disco. |
| **Conexiones** | Cargar opcionalmente el token y chat de Telegram o una URL de webhook, ver pistas enmascaradas y enviar un mensaje de prueba. Los secretos se guardan en `user_data/secrets.env`, nunca en `config.json`. |
| **Datos y backtest** | Lanzar descarga de datos, backtest, asesor de mercado o verificación del entorno. Muestra el comando ejecutado (con botón para copiar) y la salida en vivo. |
| **Registro** | Consolas del bot, de las tareas y del propio panel, más la auditoría y las notificaciones. Permite filtrar por texto y ver sólo errores. |

### Primer recorrido recomendado

1. **Verificá el entorno:** en *Datos y backtest*, ejecutá *Verificación del
   entorno* (o corré `scripts\preflight.py`). Tiene que terminar sin errores.
2. **Descargá datos:** en *Datos y backtest*, elegí *Descargar datos OHLCV* y
   dejá el rango `20230901-20261101` (o el que quieras). Es un proceso aparte:
   podés seguir usando el panel mientras corre.
3. **Corré un backtest:** en la misma sección, *Ejecutar backtest*. Al terminar,
   el resumen aparece en el panel y en *Registro*. No es dinero real: es una
   simulación con comisiones.
4. **Mirá el mercado:** en *Mercado* revisá si los pares están en condiciones y
   por qué sí o por qué no.
5. **Ajustá la configuración si hace falta:** en *Configuración* cambiá sólo lo
   que entiendas y guardá. Si el bot estaba corriendo, reinicialo para aplicar
   los cambios.
6. **Iniciá el bot en simulación:** botón **Iniciar bot** en la cabecera.
   Freqtrade se lanza siempre con `--dry-run`. El botón está deshabilitado si
   falta Freqtrade, la configuración es inválida o el bot ya corre.
7. **Seguí el resultado:** *Panel* y *Operaciones* se actualizan en vivo.
   *Registro* muestra lo que hace el bot y las tareas.
8. **Detené el bot:** botón **Detener bot** en la cabecera. Después podés cerrar
   el panel con `Ctrl+C`.

### Horarios y zona horaria

En *Configuración → Régimen y sesión* podés elegir la **zona horaria de la
ventana** (`regime.timezone`):

- `UTC` (valor por defecto del ejemplo): conserva la ventana histórica
  `12:00–20:00` y los resultados de backtest.
- `local`: usa la zona horaria del equipo donde se ejecuta el bot.
- Un nombre IANA, por ejemplo `America/Argentina/Buenos_Aires` o
  `Europe/Madrid`. Es la opción recomendada si la zona tiene horario de verano
  o si vas a comparar fechas históricas.

Los campos `session_start_hour_utc` y `session_end_hour_utc` (los nombres se
conservan por compatibilidad) se interpretan en esa zona. La puntuación de
actividad de mercado siempre se calcula con la hora UTC, porque la tabla
histórica se construyó así. La configuración local incluida en este equipo usa
`local` con `09:00–17:00`, que equivale a `12:00–20:00 UTC` en Argentina
(`UTC-03:00`). Si tu equipo cambia de horario por horario de verano, preferí un
nombre IANA para que el backtest y el bot apliquen las mismas reglas.

### Cosas importantes del panel

- **Cambios sin guardar:** si editás *Configuración*, aparece el aviso
  *Cambios sin guardar*. La interfaz no pisa tus ediciones cuando llegan
  actualizaciones en vivo y te pide confirmación si cambiás de sección.
- **Guardar configuración:** se valida con el mismo guardián de seguridad que
  usa el bot. Se escribe de forma atómica y se conserva `config.json.bak`.
- **Tareas:** sólo se ejecuta una tarea a la vez (descarga, backtest, asesor o
  preflight). Podés detenerla desde el mismo panel.
- **Atajos de teclado:** `Alt+1` a `Alt+7` cambian de sección en este orden:
  Panel, Mercado, Operaciones, Configuración, Conexiones, Datos y backtest,
  Registro. Cada sección tiene su enlace directo, por ejemplo
  `http://127.0.0.1:8787/#operaciones`.
- **No ejecutes a la vez** el panel y el watchdog `scripts/run_bot.ps1` (o la
  tarea de inicio automático): ambos usan la misma base de simulación.

### Cómo leer las métricas principales

- **Equity:** capital simulado total si se cerraran las ganancias/pérdidas
  acumuladas (empieza en 100 USDT).
- **PnL neto:** ganancia o pérdida acumulada después de comisiones.
- **Acierto (win rate):** porcentaje de operaciones cerradas con ganancia.
- **Profit factor:** ganancia bruta dividida por pérdida bruta. Mayor que 1 es
  positivo; `∞` significa que todavía no hubo pérdidas.
- **Drawdown máximo:** la mayor caída desde un máximo hasta un mínimo de la
  curva de equity. Cuanto más chico, mejor.
- **Mejor / peor operación:** el mayor resultado positivo y el más negativo,
  en USDT.
- **Riesgo del día:** pérdida realizada en el día contra el límite diario
  (`1.5%`). Si se alcanza, el bot deja de tomar entradas nuevas.

---

## 4. Comandos útiles

Todos se ejecutan desde la raíz del proyecto con `.\.venv\Scripts\python.exe`.

| Quiero… | Comando |
|---|---|
| Verificar entorno y configuración | `scripts\preflight.py` |
| Abrir el panel | `scripts\dashboard.py` |
| Descargar velas de 1h y 4h | `scripts\download_data.py --timerange 20230901-20261101` |
| Correr un backtest | `scripts\backtest.py --timerange 20230901-20261101` |
| Regenerar el reporte de un backtest ya hecho | `scripts\backtest.py --report-only user_data\backtest_results\backtest-full-20230901-20261101.zip` |
| Ver una recomendación de mercado | `scripts\advisor.py` |
| Ver el estado resumido del bot | `scripts\status.py --events 20` |
| Probar notificaciones por consola | `scripts\notify_test.py` |
| Correr las pruebas | `-m pytest -q` |
| Revisar el estilo del código | `-m ruff check . --exclude .venv` |

También podés usar los comandos nativos de Freqtrade, por ejemplo:

```powershell
.\.venv\Scripts\python.exe -m freqtrade backtesting-show --backtest-directory user_data/backtest_results
```

El detalle de cada script y sus opciones está en
[ARQUITECTURA.md](ARQUITECTURA.md).

---

## 5. Seguridad y límites de la versión 0.1

La configuración se valida al arrancar y antes de guardar desde el panel. Si
algo rompe estos límites, el bot no arranca:

- `dry_run` debe ser `true` y `trading_mode` debe ser `spot`.
- Sin claves de exchange (`api_key`, `key`, `secret` vacíos).
- `max_open_trades` exactamente `1`.
- Riesgo por operación entre `0.5%` y `1%` (configurado: `0.75%`).
- Pérdida diaria máxima de hasta `1.5%`.
- `stoploss` debe coincidir con `risk.stop_loss_pct` (configurado: `-2.5%`).
- `minimal_roi` vacío: el take-profit lo maneja la estrategia.
- Sin apalancamiento, sin cortos y sin promediar posiciones perdedoras.
- Filtro de régimen: sesión configurable (por defecto `12–20 UTC`; en la
  configuración local, `09–17` hora local de Argentina), de lunes a viernes,
  liquidez y volatilidad razonables, y `ADX14(1h)` entre `10` y `25`.

Cómo comprobar que no opera con dinero real:

1. `config/config.json` tiene `"dry_run": true` y `"trading_mode": "spot"`.
2. `exchange.api_key` y `exchange.secret` están vacíos.
3. La estrategia aborta si `dry_run` no es `true`, si el modo no es spot, si hay
   claves o si `max_open_trades` no coincide.
4. `can_short = False` y `leverage()` devuelve `1.0`.
5. En el log de Freqtrade aparece `Dry run is enabled. All trades are simulated.`
6. La base de operaciones es `user_data/tradesv3.dryrun.sqlite`.

Para una comprobación rápida de todo:

```powershell
.\.venv\Scripts\python.exe scripts\preflight.py
```

### Dónde se guarda cada cosa

| Archivo | Contenido | ¿Se sube a git? |
|---|---|---|
| `config/config.json` | Tu configuración local | No |
| `config/config.json.bak` | Copia de seguridad al guardar | No |
| `config/config.example.json` | Configuración segura de ejemplo | Sí |
| `user_data/secrets.env` | Tokens de notificaciones | No |
| `user_data/data/binance/` | Velas históricas descargadas | No |
| `user_data/backtest_results/` | Resultados de backtests | No |
| `user_data/tradesv3.dryrun.sqlite` | Operaciones simuladas de Freqtrade | No |
| `user_data/cryptobot_audit.sqlite` | Auditoría de eventos del bot | No |
| `user_data/logs/` | Logs y PID del bot lanzado por el panel | No |

---

## 6. Estrategia y resultados (resumen)

La estrategia `TrendFollowingStrategy` busca comprar retrocesos dentro de una
tendencia alcista:

- **Contexto 4h:** `EMA50 > EMA200` y precio por encima de `EMA50(4h)`.
- **Entrada 1h:** precio sobre `EMA50(1h)`, `EMA20 > EMA50`, recuperación de
  `EMA20`, RSI entre `50` y `68`, volumen por encima de su media y precio no
  demasiado extendido (`cierre <= EMA20 + 2 * ATR14`).
- **Régimen:** sólo en la sesión configurada (zona horaria `UTC`, `local` o
  IANA), sin fines de semana, con liquidez y volatilidad dentro de rango y ADX
  entre `10` y `25`.
- **Salidas:** stop duro `2.5%`, take-profit `2R`, trailing a `1.5R` que sigue
  a `0.75 * ATR14`, salida por deterioro de tendencia y protecciones de
  Freqtrade (`StoplossGuard` y `CooldownPeriod`).
- **Riesgo:** 100 USDT iniciales, `0.75%` de riesgo por operación, máximo una
  posición abierta, límite de pérdida diaria `1.5%` y pausa tras 3 pérdidas
  consecutivas.

Backtest principal (`2023-09-01` → `2026-11-01`, comisión `0.1%` por lado,
datos de Binance spot):

| Ejecución | Trades | Acierto | Rentabilidad | Profit factor | Drawdown máx. |
|---|---:|---:|---:|---:|---:|
| BTC + ETH | 53 | 47.17% | **+10.68%** | 1.572 | 3.44% |
| BTC solo | 32 | 37.50% | **+0.65%** | 1.055 | 3.60% |
| ETH solo | 31 | 54.84% | **+10.53%** | 2.039 | 3.19% |

Subperíodos del backtest conjunto: 2024 **+3.23%**, 2025 **+1.75%** y 2026
(enero–octubre) **+3.65%**.

**Lectura honesta:** la muestra es corta (53 trades), la ganancia depende casi
por completo de ETH/USDT y BTC/USDT queda levemente negativo. Los umbrales se
eligieron analizando estos mismos datos, así que puede haber overfitting. Hace
falta validación walk-forward/out-of-sample antes de considerar la estrategia
madura. Los detalles y tablas completas están en
[ARQUITECTURA.md](ARQUITECTURA.md#12-resultados-de-referencia).

---

## 7. Pruebas y calidad

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check . --exclude .venv
```

Estado actual: **160 pruebas pasan** y `ruff` no reporta problemas. Las pruebas
cubren indicadores sin lookahead, estrategia, riesgo, métricas, seguridad de la
configuración, auditoría, lectura de operaciones y el servidor/panel web.

---

## 8. Solución de problemas

**`freqtrade` no se reconoce como comando**

Usá el intérprete del entorno virtual:

```powershell
.\.venv\Scripts\python.exe -m freqtrade --version
```

**TA-Lib falla al instalar**

Asegurate de usar Python 3.12 e instalá primero el wheel
`TA-Lib==0.8.3.post1` para Windows. Si pip intenta compilar, necesitás el wheel
precompilado para `cp312` y `win_amd64`.

**No aparece `config/config.json`**

```powershell
Copy-Item config\config.example.json config\config.json
```

**El panel no abre o el puerto está ocupado**

Probá otro puerto con `scripts\dashboard.py --port 9000`. Si el navegador no se
abre solo, entrá manualmente a `http://127.0.0.1:8787/` (o al puerto elegido).

**El indicador de conexión dice `Reconectando…`**

El panel reintenta cada 3 segundos. Revisá que la ventana de PowerShell siga
abierta y que nada esté bloqueando `127.0.0.1`. Si el bot y los datos locales
siguen disponibles, podés seguir consultando la interfaz.

**El bot no arranca desde el panel**

Mirá el aviso en *Panel* o *Registro*. Las causas habituales son Freqtrade no
instalado en `.venv`, configuración inválida o una tarea de datos/backtest en
curso.

**Error de geobloqueo de Binance**

Binance puede rechazar pedidos según la región. No evadas restricciones; usá
una red y un exchange permitidos. Con `--no-live` podés seguir usando el panel
y los backtests con los datos ya descargados.

**Falta el archivo de datos o el backtest no encuentra velas**

Descargá primero los datos desde *Datos y backtest* o con
`scripts\download_data.py`. Freqtrade necesita velas de 1h y 4h de cada par.

**Quiero usar otra ruta de configuración**

Definí `CRYPTOBOT_CONFIG` antes de arrancar:

```powershell
$env:CRYPTOBOT_CONFIG = "C:\ruta\a\config.json"
```

La estrategia y los scripts leen esa variable; Freqtrade también debe recibir
`--config` con la misma ruta.

**El dry-run avisa de desfase de reloj**

Sincronizá el reloj de Windows por NTP. Freqtrade puede advertir un desfase de
algunos segundos; no impide arrancar, pero conviene corregirlo.

---

## 9. Documentación técnica

- **[ARQUITECTURA.md](ARQUITECTURA.md)**: arquitectura general, flujo de datos,
  descripción de cada carpeta y archivo, API interna del panel, esquema de
  configuración, estrategia, riesgo, resultados completos y decisiones de
  seguridad.

---

## 10. Descargo de responsabilidad

Este software se entrega con fines educativos y de investigación. No es asesoría
financiera. El trading de criptomonedas implica riesgo de pérdida. La versión
0.1 está diseñada para **no** operar con dinero real: no elimines las
validaciones de seguridad ni configures claves privadas para intentar saltarte
ese diseño.
