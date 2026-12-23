/* ==========================================================================
   CryptoBot · panel de control (JavaScript sin dependencias)
   ========================================================================== */
'use strict';

/* --------------------------------------------------------------------------
   Catálogo de secciones y etiquetas
   -------------------------------------------------------------------------- */
const TABS = {
  panel: { title: 'Panel', subtitle: 'Estado general del bot, el riesgo y la actividad.' },
  mercado: { title: 'Mercado', subtitle: 'Análisis en vivo de los pares configurados.' },
  operaciones: { title: 'Operaciones', subtitle: 'Posiciones abiertas e historial cerrado de Freqtrade.' },
  configuracion: { title: 'Configuración', subtitle: 'Estrategia, riesgo y régimen con validación previa al guardado.' },
  conexiones: { title: 'Conexiones', subtitle: 'Telegram, webhook y secretos locales de notificación.' },
  datos: { title: 'Datos y backtest', subtitle: 'Descarga de velas, backtesting y tareas de diagnóstico.' },
  registro: { title: 'Registro', subtitle: 'Consola del bot, tareas y eventos auditados.' },
};

const ACTION_LABELS = {
  operar: 'OPERAR',
  esperar: 'ESPERAR',
  no_operar: 'NO OPERAR',
  gestionar_salida: 'GESTIONAR SALIDA',
};

const SOURCE_LABELS = {
  live: 'Datos en vivo',
  local: 'Datos locales',
  mixed: 'Fuentes mixtas',
  none: 'Sin datos',
  unknown: 'Sin origen',
};

const CONDITIONS = [
  ['trend_up_4h', 'Tendencia 4h', 'EMA50(4h) por encima de EMA200(4h)'],
  ['price_above_ema50_4h', 'Sobre EMA50 4h', 'Cierre 4h por encima de EMA50(4h)'],
  ['price_above_ema50', 'Sobre EMA50 1h', 'Cierre 1h por encima de EMA50(1h)'],
  ['ema20_above_ema50', 'EMA20 > EMA50', 'Impulso de corto plazo alineado'],
  ['reclaim_ema20', 'Recupera EMA20', 'El cierre cruza EMA20 de abajo hacia arriba'],
  ['rsi_positive', 'RSI 50–68', 'Impulso sano sin sobrecompra extrema'],
  ['volume_ok', 'Volumen', 'Volumen por encima de su media de 20'],
  ['not_extended', 'No extendido', 'Precio dentro de 2 ATR de EMA20'],
  ['session_ok', 'Ventana', 'Dentro de la ventana de actividad'],
  ['liquidity_ok', 'Liquidez', 'Volumen suficiente frente a la media larga'],
  ['volatility_ok', 'Volatilidad', 'Sin pico anómalo de ATR'],
  ['trend_strength_ok', 'ADX', 'Fuerza de tendencia por encima del mínimo'],
];

const SECTION_INFO = {
  strategy: {
    title: 'Estrategia',
    desc: 'Tendencia estructural en 4h, entradas en 1h y salidas por ATR y múltiplos de riesgo (R).',
  },
  risk: {
    title: 'Riesgo y capital',
    desc: 'Límites duros de la versión dry-run. Los porcentajes se guardan como ratios internos.',
  },
  regime: {
    title: 'Régimen y sesión',
    desc: 'Filtros de actividad, liquidez, volatilidad y fuerza de tendencia.',
  },
  notifications: {
    title: 'Notificaciones',
    desc: 'Canales y umbrales. Los tokens y URLs se cargan en Conexiones, nunca en este JSON.',
  },
};

const FIELD_ORDER = {
  strategy: [
    'timeframe', 'informative_timeframe',
    'ema_fast', 'ema_slow', 'ema_trend',
    'rsi_period', 'atr_period', 'volume_ma_period', 'volume_multiplier',
    'rsi_entry_min', 'rsi_entry_max', 'max_extension_atr', 'exit_below_ema50_candles',
    'startup_candle_count',
    'take_profit_r', 'trailing_atr_mult', 'trailing_activation_r',
    'require_price_above_ema50_4h', 'require_ema20_above_ema50',
  ],
  risk: [
    'initial_capital', 'risk_per_trade', 'max_daily_loss_pct', 'stop_loss_pct',
    'min_stake_quote', 'fee_rate',
    'max_open_trades', 'max_position_pct', 'max_consecutive_losses',
    'cooldown_after_losses_hours',
  ],
  regime: [
    'enabled', 'session_filter_enabled', 'context_filter_enabled', 'avoid_weekends',
    'timezone', 'session_start_hour_utc', 'session_end_hour_utc',
    'liquidity_ma_period', 'min_liquidity_ratio',
    'volatility_ma_period', 'max_volatility_ratio',
    'adx_period', 'min_adx', 'max_adx',
  ],
  notifications: [
    'enabled', 'console', 'telegram_enabled',
    'jsonl_path', 'min_severity', 'dedup_seconds', 'heartbeat_hours',
    'telegram_token_env', 'telegram_chat_id_env', 'webhook_url_env',
  ],
};

const FIELD_META = {
  strategy: {
    timeframe: { label: 'Temporalidad base', kind: 'select', options: ['15m', '30m', '1h', '2h', '4h', '1d'], help: 'Debe coincidir con config.timeframe.' },
    informative_timeframe: { label: 'Tendencia informativa', kind: 'select', options: ['1h', '4h', '1d'], help: 'Temporalidad estructural para EMA50/EMA200.' },
    ema_fast: { label: 'EMA rápida', min: 1 },
    ema_slow: { label: 'EMA lenta', min: 1 },
    ema_trend: { label: 'EMA de tendencia', min: 1 },
    rsi_period: { label: 'Período RSI', min: 1 },
    atr_period: { label: 'Período ATR', min: 1 },
    volume_ma_period: { label: 'Media de volumen', min: 1 },
    volume_multiplier: { label: 'Multiplicador de volumen', step: 0.05, min: 0.1, help: 'La vela debe superar esta fracción de la media.' },
    rsi_entry_min: { label: 'RSI mínimo', step: 0.5, min: 0, max: 100 },
    rsi_entry_max: { label: 'RSI máximo', step: 0.5, min: 0, max: 100 },
    max_extension_atr: { label: 'Extensión máxima (ATR)', step: 0.1, min: 0.1, help: 'Distancia máxima permitida respecto de EMA20.' },
    exit_below_ema50_candles: { label: 'Cierres bajo EMA50', min: 1, help: 'Salida por deterioro de tendencia.' },
    startup_candle_count: { label: 'Velas de calentamiento', min: 1 },
    take_profit_r: { label: 'Take-profit (R)', step: 0.1, min: 0.1, help: 'Múltiplo del riesgo. 2R con stop 2.5% = 5% de beneficio.' },
    trailing_atr_mult: { label: 'Trailing (ATR)', step: 0.1, min: 0.1 },
    trailing_activation_r: { label: 'Activa trailing (R)', step: 0.1, min: 0 },
    require_price_above_ema50_4h: { label: 'Exigir precio sobre EMA50 4h', help: 'Confirmación extra de tendencia estructural.' },
    require_ema20_above_ema50: { label: 'Exigir EMA20 > EMA50', help: 'Impulso de corto plazo alineado con la tendencia.' },
  },
  risk: {
    initial_capital: { label: 'Capital inicial (USDT)', step: 1, min: 1 },
    risk_per_trade: { label: 'Riesgo por operación', pct: true, step: 0.01, min: 0.5, max: 1, help: 'Permitido: 0.5% a 1%.' },
    max_daily_loss_pct: { label: 'Pérdida diaria máxima', pct: true, step: 0.01, min: 0.01, max: 1.5, help: 'Al alcanzarla se rechazan nuevas entradas.' },
    stop_loss_pct: { label: 'Stop-loss', pct: true, step: 0.05, min: 0.5, max: 5, help: 'Stop duro inicial; debe coincidir con config.stoploss.' },
    min_stake_quote: { label: 'Stake mínimo (USDT)', step: 0.5, min: 0.1 },
    fee_rate: { label: 'Comisión por lado', pct: true, step: 0.01, min: 0, max: 5, help: 'Sólo se usa en analítica y backtest.' },
    max_open_trades: { label: 'Operaciones simultáneas', step: 1, min: 1, max: 1, help: 'La versión 1 exige exactamente 1.' },
    max_position_pct: { label: 'Posición máxima', pct: true, step: 1, min: 1, max: 100 },
    max_consecutive_losses: { label: 'Pérdidas consecutivas', min: 1 },
    cooldown_after_losses_hours: { label: 'Cooldown (horas)', min: 0, help: 'Bloqueo de entradas tras la racha de pérdidas.' },
  },
  regime: {
    enabled: { label: 'Activar régimen', help: 'Si se desactiva, no se aplican filtros de sesión ni contexto.' },
    session_filter_enabled: { label: 'Filtrar por ventana horaria' },
    context_filter_enabled: { label: 'Filtrar liquidez/volatilidad/ADX' },
    avoid_weekends: { label: 'Evitar fines de semana' },
    timezone: { label: 'Zona horaria de la ventana', kind: 'text', help: "'UTC' (por defecto), 'local' (zona del equipo donde corre el bot) o nombre IANA, por ejemplo America/Argentina/Buenos_Aires." },
    session_start_hour_utc: { label: 'Inicio de ventana (hora local de la zona)', min: 0, max: 23 },
    session_end_hour_utc: { label: 'Fin de ventana (hora local de la zona)', min: 1, max: 24 },
    liquidity_ma_period: { label: 'Media larga de volumen', min: 1 },
    min_liquidity_ratio: { label: 'Liquidez mínima', step: 0.05, min: 0, max: 2 },
    volatility_ma_period: { label: 'Media larga de volatilidad', min: 1 },
    max_volatility_ratio: { label: 'Volatilidad máxima', step: 0.05, min: 0.1, max: 10 },
    adx_period: { label: 'Período ADX', min: 1 },
    min_adx: { label: 'ADX mínimo', step: 0.5, min: 0, max: 100, help: 'Fuerza mínima de tendencia para habilitar entradas.' },
    max_adx: { label: 'ADX máximo', step: 0.5, min: 0, max: 100, help: 'Techo de fuerza de tendencia; 0 lo desactiva. Si está activo debe ser mayor que el mínimo.' },
  },
  notifications: {
    enabled: { label: 'Notificaciones activas' },
    console: { label: 'Escribir en consola', help: 'También se registra en el JSONL configurado.' },
    telegram_enabled: { label: 'Enviar a Telegram', help: 'Requiere token y chat ID en Conexiones.' },
    jsonl_path: { label: 'Archivo JSONL', kind: 'text', help: 'Ruta relativa al repositorio.' },
    min_severity: { label: 'Severidad mínima', kind: 'select', options: ['debug', 'info', 'warning', 'error', 'critical'] },
    dedup_seconds: { label: 'Deduplicación (s)', min: 0 },
    heartbeat_hours: { label: 'Latido (horas)', step: 0.5, min: 0, help: '0 desactiva el latido periódico.' },
    telegram_token_env: { label: 'Variable del token', kind: 'text' },
    telegram_chat_id_env: { label: 'Variable del chat ID', kind: 'text' },
    webhook_url_env: { label: 'Variable del webhook', kind: 'text' },
  },
};

const S = {
  status: null,
  tab: 'panel',
  renderedTab: null,
  stream: null,
  streamRetry: null,
  botLogs: [],
  jobLogs: [],
  botCursor: -1,
  jobCursor: -1,
  jobStartedAt: null,
  config: null,
  configNotice: '',
  configDirty: false,
  logSource: 'bot',
  logFilter: '',
  logErrorsOnly: false,
  autoScroll: true,
  jobTimerange: '',
  streamState: 'connecting',
  lastPayloadAt: null,
  tradeQuery: '',
  tradePair: '',
  modalResolve: null,
  modalReturnFocus: null,
};

const $ = (selector) => document.querySelector(selector);
const view = () => document.getElementById('view');

/* --------------------------------------------------------------------------
   Arranque
   -------------------------------------------------------------------------- */
document.addEventListener('DOMContentLoaded', () => {
  bindNavigation();
  bindHeader();
  bindViewEvents();
  bindModal();
  bindShortcuts();
  updateClock();
  window.setInterval(updateClock, 1000);
  window.addEventListener('beforeunload', (event) => {
    if (!S.configDirty) return;
    event.preventDefault();
    event.returnValue = '';
  });
  loadStatus().then(async () => {
    const initial = window.location.hash.replace(/^#/, '');
    if (TABS[initial] && initial !== S.tab) {
      await switchTab(initial, { skipConfirm: true });
    }
    connectStream();
  });
});

function bindNavigation() {
  document.querySelectorAll('.nav-item').forEach((button) => {
    button.addEventListener('click', () => switchTab(button.dataset.tab));
  });
}

function bindHeader() {
  $('#btn-start').addEventListener('click', startBot);
  $('#btn-stop').addEventListener('click', stopBot);
}

function bindShortcuts() {
  document.addEventListener('keydown', (event) => {
    if (!event.altKey || event.ctrlKey || event.metaKey) return;
    const tabs = Object.keys(TABS);
    const index = Number(event.key) - 1;
    if (!Number.isInteger(index) || index < 0 || index >= tabs.length) return;
    event.preventDefault();
    switchTab(tabs[index]);
  });
}

function bindModal() {
  $('#modal-cancel').addEventListener('click', () => closeModal(false));
  $('#modal-confirm').addEventListener('click', () => closeModal(true));
  $('#modal').addEventListener('click', (event) => {
    if (event.target.id === 'modal') closeModal(false);
  });
  document.addEventListener('keydown', (event) => {
    const modal = $('#modal');
    if (modal.classList.contains('hidden')) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      closeModal(false);
      return;
    }
    if (event.key !== 'Tab') return;
    const focusable = Array.from(modal.querySelectorAll('button, [href], input, select, textarea'))
      .filter((node) => !node.disabled && !node.classList.contains('hidden'));
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });
}

function bindViewEvents() {
  view().addEventListener('click', onViewClick);
  view().addEventListener('submit', onViewSubmit);
  view().addEventListener('input', (event) => {
    const target = event.target;
    if (target.matches('[data-job-timerange]')) {
      S.jobTimerange = target.value;
    }
    if (target.id === 'log-filter') {
      S.logFilter = target.value;
      updateLogConsole();
    }
    if (target.id === 'trade-filter') {
      S.tradeQuery = target.value;
      applyTradeFilters();
    }
    if (target.closest && target.closest('#config-form')) markConfigDirty();
  });
  view().addEventListener('change', (event) => {
    const target = event.target;
    if (target.id === 'analysis-interval') {
      setAnalysisInterval(Number(target.value));
    }
    if (target.id === 'log-autoscroll') {
      S.autoScroll = target.checked;
      if (S.autoScroll) updateLogConsole();
    }
    if (target.id === 'log-errors-only') {
      S.logErrorsOnly = target.checked;
      updateLogConsole();
    }
    if (target.id === 'trade-pair-filter') {
      S.tradePair = target.value;
      applyTradeFilters();
    }
    if (target.closest && target.closest('#config-form')) markConfigDirty();
  });
}

/* --------------------------------------------------------------------------
   Estado y streaming
   -------------------------------------------------------------------------- */
async function loadStatus() {
  try {
    S.status = await api('/api/status');
    applyStatus();
  } catch (error) {
    view().innerHTML = renderErrorCard(
      'No se pudo consultar el panel',
      `${error.message}. ¿Está el servidor en ejecución?`
    );
  }
}

function connectStream() {
  if (S.stream) {
    S.stream.close();
    S.stream = null;
  }
  if (S.streamRetry) {
    window.clearTimeout(S.streamRetry);
    S.streamRetry = null;
  }
  setStreamState('connecting');
  const url = `/api/stream?bot_seq=${S.botCursor}&job_seq=${S.jobCursor}`;
  const source = new EventSource(url);
  S.stream = source;
  source.onopen = () => setStreamState('live');
  source.onmessage = (event) => {
    try {
      setStreamState('live');
      applyPayload(JSON.parse(event.data));
    } catch (error) {
      console.error('Payload SSE inválido', error);
    }
  };
  source.onerror = () => {
    source.close();
    if (S.stream === source) S.stream = null;
    setStreamState('reconnecting');
    if (!S.streamRetry) {
      S.streamRetry = window.setTimeout(() => {
        S.streamRetry = null;
        connectStream();
      }, 3000);
    }
  };
}

function setStreamState(state) {
  S.streamState = state;
  const pill = document.getElementById('stream-pill');
  const text = document.getElementById('stream-text');
  if (!pill || !text) return;
  pill.classList.remove('connecting', 'live', 'reconnecting');
  pill.classList.add(state);
  if (state === 'live') {
    text.textContent = 'En vivo';
    pill.title = 'Conexión en tiempo real activa';
  } else if (state === 'reconnecting') {
    text.textContent = 'Reconectando…';
    pill.title = 'Se perdió la conexión en tiempo real; reintentando cada 3 s';
  } else {
    text.textContent = 'Conectando…';
    pill.title = 'Estableciendo conexión en tiempo real con el panel';
  }
}

function applyPayload(payload) {
  if (!payload || !payload.status) return;
  S.lastPayloadAt = Date.now();
  const started = payload.status.jobs ? payload.status.jobs.started_at : null;
  if (S.jobStartedAt && started && started !== S.jobStartedAt) {
    S.jobLogs = [];
  }
  if (started) S.jobStartedAt = started;
  if (Array.isArray(payload.bot_logs)) appendLogs('bot', payload.bot_logs);
  if (Array.isArray(payload.job_logs)) appendLogs('job', payload.job_logs);
  if (typeof payload.bot_cursor === 'number') S.botCursor = payload.bot_cursor;
  if (typeof payload.job_cursor === 'number') S.jobCursor = payload.job_cursor;
  S.status = payload.status;
  applyStatus();
}

function applyStatus() {
  renderHeader();
  renderWarnings();
  renderView(false);
  renderFooter();
}

function appendLogs(target, lines) {
  const buffer = target === 'bot' ? S.botLogs : S.jobLogs;
  for (const line of lines) {
    buffer.push(line);
  }
  const limit = target === 'bot' ? 1800 : 2200;
  if (buffer.length > limit) buffer.splice(0, buffer.length - limit);
}

/* --------------------------------------------------------------------------
   API
   -------------------------------------------------------------------------- */
async function api(path, options = {}) {
  const method = options.method || 'GET';
  const headers = {};
  if (options.body !== undefined) headers['Content-Type'] = 'application/json';
  if (options.action) headers['X-CryptoBot-UI'] = '1';
  const response = await fetch(path, {
    method,
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });
  let data = null;
  try {
    data = await response.json();
  } catch (error) {
    data = null;
  }
  if (!response.ok) {
    const message = data && data.error ? data.error : `HTTP ${response.status}`;
    throw new Error(message);
  }
  return data;
}

async function action(path, body = {}, options = {}) {
  try {
    const result = await api(path, { method: 'POST', body, action: true });
    if (options.toast) toast(options.toast, 'ok');
    return result;
  } catch (error) {
    toast(error.message, 'err', options.errorTitle || 'Acción rechazada');
    return null;
  }
}

/* --------------------------------------------------------------------------
   Acciones de cabecera
   -------------------------------------------------------------------------- */
async function startBot() {
  const confirmed = await confirmAction({
    title: 'Iniciar el bot en dry-run',
    message:
      'Se lanzará Freqtrade con la configuración validada, sin claves y en modo simulado.\n' +
      'El panel comenzará a transmitir logs y el análisis de mercado seguirá activo.',
    confirmLabel: 'Iniciar bot',
  });
  if (!confirmed) return;
  const result = await action('/api/bot/start', {}, { toast: 'Bot iniciado en dry-run.' });
  if (result) {
    S.logSource = 'bot';
    await loadStatus();
  }
}

async function stopBot() {
  const confirmed = await confirmAction({
    title: 'Detener el bot',
    message:
      'Se enviará una parada ordenada al proceso de Freqtrade. Las órdenes abiertas del dry-run se cancelan al salir según la configuración.',
    confirmLabel: 'Detener',
    danger: true,
  });
  if (!confirmed) return;
  const result = await action('/api/bot/stop', {}, { toast: 'Bot detenido.' });
  if (result) await loadStatus();
}

/* --------------------------------------------------------------------------
   Eventos delegados
   -------------------------------------------------------------------------- */
async function onViewClick(event) {
  const target = event.target.closest('[data-action]');
  if (!target) return;
  const actionName = target.dataset.action;

  if (actionName === 'open-tab') {
    switchTab(target.dataset.tab);
    return;
  }
  if (actionName === 'start-bot') {
    await startBot();
    return;
  }
  if (actionName === 'refresh-analysis') {
    await action('/api/analysis/refresh', {}, { toast: 'Análisis solicitado.' });
    return;
  }
  if (actionName === 'set-interval') {
    setAnalysisInterval(Number(target.dataset.value));
    return;
  }
  if (actionName === 'copy') {
    await copyText(target.dataset.copy || '');
    return;
  }
  if (actionName === 'reload-config') {
    try {
      S.config = await api('/api/config');
      S.configNotice = 'Configuración recargada desde disco.';
      S.configDirty = false;
      renderView(true);
      toast('Configuración recargada desde disco.', 'ok');
    } catch (error) {
      toast(error.message, 'err');
    }
    return;
  }
  if (actionName === 'test-channel') {
    await testChannel(target.dataset.channel, target);
    return;
  }
  if (actionName === 'delete-secret') {
    await deleteSecret(target.dataset.key);
    return;
  }
  if (actionName === 'clear-secrets') {
    await clearSecrets();
    return;
  }
  if (actionName === 'start-job') {
    await startJob(target.dataset.kind);
    return;
  }
  if (actionName === 'stop-job') {
    await stopJob();
    return;
  }
  if (actionName === 'log-source') {
    S.logSource = target.dataset.value;
    renderView(true);
    return;
  }
}

async function onViewSubmit(event) {
  if (event.target.id === 'config-form') {
    event.preventDefault();
    await saveConfig(event.target);
  }
  if (event.target.id === 'secrets-form') {
    event.preventDefault();
    await saveSecrets(event.target);
  }
}

/* --------------------------------------------------------------------------
   Navegación
   -------------------------------------------------------------------------- */
async function switchTab(tab, options = {}) {
  if (!TABS[tab]) return;
  if (
    !options.skipConfirm &&
    S.tab === 'configuracion' &&
    S.configDirty &&
    tab !== 'configuracion'
  ) {
    const leave = await confirmAction({
      title: 'Descartar cambios sin guardar',
      message: 'Hay cambios en la configuración que todavía no guardaste. Si salís de esta sección se perderán.',
      confirmLabel: 'Descartar y salir',
      danger: true,
    });
    if (!leave) return;
    S.configDirty = false;
  }
  S.tab = tab;
  document.querySelectorAll('.nav-item').forEach((button) => {
    const active = button.dataset.tab === tab;
    button.classList.toggle('active', active);
    if (active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  $('#page-title').textContent = TABS[tab].title;
  $('#page-subtitle').textContent = TABS[tab].subtitle;
  try {
    if (tab === 'configuracion') await ensureConfig(true);
    if (tab === 'conexiones') await ensureConfig(false);
  } catch (error) {
    toast(error.message, 'err', 'No se pudo cargar la configuración');
  }
  const hash = tab === 'panel' ? '' : `#${tab}`;
  try {
    window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}${hash}`);
  } catch (error) {
    /* replaceState puede fallar en algunos contextos embebidos */
  }
  renderView(true);
}

async function ensureConfig(force = false) {
  if (S.config && !force) return S.config;
  S.config = await api('/api/config');
  return S.config;
}

/* --------------------------------------------------------------------------
   Render de cabecera y avisos
   -------------------------------------------------------------------------- */
function renderHeader() {
  const status = S.status;
  if (!status) return;
  const bot = status.bot || {};
  const environment = status.environment || {};
  const config = status.config || {};
  const pill = $('#bot-pill');
  const pillText = $('#bot-pill-text');
  pill.className = 'bot-pill';
  if (bot.running) {
    if (bot.adopted) {
      pill.classList.add('adopted');
      pillText.textContent = `Proceso adoptado · PID ${bot.pid ?? '—'}`;
    } else {
      pill.classList.add('running');
      pillText.textContent = `En ejecución · ${fmtDuration(bot.uptime_seconds)}`;
    }
  } else {
    pill.classList.add('stopped');
    pillText.textContent = 'Detenido';
  }

  const startButton = $('#btn-start');
  const stopButton = $('#btn-stop');
  startButton.disabled = Boolean(bot.running || !environment.freqtrade || config.error);
  stopButton.disabled = !bot.running;
  startButton.title = !environment.freqtrade
    ? 'Freqtrade no está instalado en este intérprete'
    : config.error
      ? 'Corregí la configuración antes de arrancar'
      : 'Iniciar el bot en dry-run';

  document.title = bot.running ? '● CryptoBot · En ejecución' : 'CryptoBot · Panel de control';
  $('#version-label').textContent = status.app ? status.app.version : '—';
}

function renderFooter() {
  const status = S.status;
  if (!status) return;
  const analysis = status.analysis || {};
  const mode = SOURCE_LABELS[analysis.source_mode] || 'Sin datos';
  const generated = analysis.generated_at ? ` · ${fmtTime(analysis.generated_at)}` : '';
  $('#footer-meta').textContent = `${mode}${generated} · ${status.config ? status.config.path : ''}`;
}

function renderWarnings() {
  const container = $('#warnings');
  const warnings = (S.status && S.status.warnings) || [];
  if (!warnings.length) {
    container.classList.add('hidden');
    container.innerHTML = '';
    return;
  }
  container.classList.remove('hidden');
  container.innerHTML = `
    <details ${warnings.length <= 2 ? 'open' : ''}>
      <summary>⚠ ${warnings.length} aviso${warnings.length === 1 ? '' : 's'} del entorno y la configuración</summary>
      <ul>${warnings.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul>
    </details>`;
}

/* --------------------------------------------------------------------------
   Render principal
   -------------------------------------------------------------------------- */
const RENDERERS = {
  panel: renderPanel,
  mercado: renderMarket,
  operaciones: renderTrades,
  configuracion: renderConfig,
  conexiones: renderConnections,
  datos: renderData,
  registro: renderLogs,
};

function renderView(force) {
  if (!S.status) return;
  const active = document.activeElement;
  const editing =
    active &&
    view().contains(active) &&
    ['INPUT', 'TEXTAREA', 'SELECT'].includes(active.tagName);
  if (!force && editing) return;
  if (!force && S.tab === 'configuracion' && S.configDirty) return;

  const previousConsole = document.getElementById('log-console');
  const previousConsoleScroll = previousConsole ? previousConsole.scrollTop : null;
  const renderer = RENDERERS[S.tab] || renderPanel;
  try {
    view().innerHTML = renderer(S.status);
  } catch (error) {
    console.error(error);
    view().innerHTML = renderErrorCard('Error al dibujar la sección', error.message);
    return;
  }
  S.renderedTab = S.tab;
  postRender(previousConsoleScroll);
}

function postRender(previousLogScroll) {
  if (S.tab === 'registro') updateLogConsole(previousLogScroll);
  if (S.tab === 'datos') updateJobConsole();
  if (S.tab === 'operaciones') applyTradeFilters();
  if (S.tab === 'configuracion') updateConfigDirtyUi();
  const dot = $('#nav-market-dot');
  const decision = S.status && S.status.analysis ? S.status.analysis.decision : null;
  if (dot) dot.classList.toggle('hidden', !(decision && decision.action === 'operar'));
}

/* --------------------------------------------------------------------------
   Panel
   -------------------------------------------------------------------------- */
function renderPanel(status) {
  const analysis = status.analysis || {};
  const trades = status.trades || {};
  const summary = trades.summary || {};
  const risk = analysis.risk || null;
  const config = status.config || {};
  const onboarding = !trades.available && !(status.bot && status.bot.running);

  return `
    ${onboarding ? renderOnboarding(status) : ''}

    <div class="grid grid-3">
      ${renderBotCard(status)}
      ${renderDecisionCard(analysis)}
      ${renderRiskCard(risk, config.summary || {})}
    </div>

    <div class="grid grid-4">
      ${statCard('Equity simulado', `${fmtMoney(summary.equity)} <span class="small muted">USDT</span>`, `Inicial ${fmtMoney(summary.initial_capital)} USDT`)}
      ${statCard('Operaciones cerradas', fmtInt(summary.closed), `${fmtInt(summary.open)} abierta${summary.open === 1 ? '' : 's'}`)}
      ${statCard('Acierto', fmtPct(summary.win_rate, 1), `${fmtInt(summary.wins)} ganadoras · ${fmtInt(summary.losses)} perdedoras`)}
      ${statCard(
        'PnL neto',
        `<span class="${summary.net_profit >= 0 ? 'profit-pos' : 'profit-neg'}">${fmtSigned(summary.net_profit)}</span> <span class="small muted">USDT</span>`,
        `Comisiones ${fmtMoney(summary.fees)} USDT`
      )}
    </div>

    <section class="card pad">
      <div class="card-head" style="padding:0 0 10px">
        <div><div class="card-title">Salvaguardas activas</div>
        <div class="card-sub">Se validan al cargar la configuración y antes de cada arranque.</div></div>
        <span class="badge ok">DRY-RUN</span>
      </div>
      <div class="chips">
        ${(config.safety || []).map((item) => `<span class="chip ${item.ok ? 'ok' : 'bad'}" title="${escapeHtml(item.detail || '')}">${item.ok ? '✓' : '✕'} ${escapeHtml(item.label)}</span>`).join('')}
      </div>
    </section>

    <div class="grid grid-2">
      <section class="card">
        <div class="card-head">
          <div><div class="card-title">Operación actual</div><div class="card-sub">Sólo puede haber una posición abierta.</div></div>
          <span class="badge ${summary.open ? 'info' : 'muted'}">${summary.open ? 'ABIERTA' : 'SIN POSICIÓN'}</span>
        </div>
        <div class="card-body">
          ${renderOpenPositions(trades.open || [])}
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <div><div class="card-title">Actividad reciente</div><div class="card-sub">Auditoría de decisiones y eventos del bot.</div></div>
          <button class="btn small ghost" data-action="open-tab" data-tab="registro">Ver todo</button>
        </div>
        <div class="card-body">
          ${renderTimeline((status.activity && status.activity.events) || [], 7)}
        </div>
      </section>
    </div>

    <div class="grid grid-2">
      ${renderEquityCard(trades)}
      <section class="card">
        <div class="card-head">
          <div><div class="card-title">Últimas operaciones cerradas</div><div class="card-sub">Leídas en modo sólo lectura desde Freqtrade.</div></div>
          <button class="btn small ghost" data-action="open-tab" data-tab="operaciones">Historial</button>
        </div>
        <div class="card-body">
          ${renderClosedTable(trades.recent || [], 7)}
        </div>
      </section>
    </div>
  `;
}

function renderOnboarding(status) {
  const config = status.config || {};
  const environment = status.environment || {};
  const data = status.data || [];
  const backtests = status.backtests || [];
  const steps = [
    {
      done: Boolean(environment.freqtrade && environment.pandas && environment.talib),
      title: 'Entorno listo',
      desc: environment.freqtrade && environment.pandas && environment.talib
        ? 'Freqtrade, pandas y TA-Lib disponibles.'
        : 'Verificá Python, Freqtrade y TA-Lib antes de ejecutar tareas.',
      action: `<button class="btn small ghost" data-action="start-job" data-kind="preflight">Verificar</button>`,
    },
    {
      done: !config.error,
      title: 'Configuración validada',
      desc: 'Riesgo, régimen y salvaguardas dry-run.',
      action: `<button class="btn small ghost" data-action="open-tab" data-tab="configuracion">Revisar</button>`,
    },
    {
      done: data.length > 0,
      title: 'Datos históricos',
      desc: data.length ? `${data.length} archivo(s) feather disponibles.` : 'Descargá velas 1h y 4h para backtest y análisis local.',
      action: `<button class="btn small ghost" data-action="open-tab" data-tab="datos">Datos</button>`,
    },
    {
      done: backtests.length > 0,
      title: 'Primer backtest',
      desc: backtests.length ? `${backtests.length} resultado(s) guardados.` : 'Validá la estrategia antes de operar.',
      action: `<button class="btn small ghost" data-action="open-tab" data-tab="datos">Backtest</button>`,
    },
  ];
  return `
    <section class="card pad onboarding">
      <div class="card-head" style="padding:0 0 12px">
        <div><div class="card-title">Primeros pasos</div><div class="card-sub">Completá esta lista para operar en dry-run con datos y configuración verificados.</div></div>
        <span class="badge info">${steps.filter((step) => step.done).length}/${steps.length} listos</span>
      </div>
      <div class="onboarding-grid">
        ${steps.map((step, index) => `
          <div class="onboarding-step ${step.done ? 'done' : ''}">
            <span class="step-check">${step.done ? '✓' : index + 1}</span>
            <div class="step-body"><strong>${escapeHtml(step.title)}</strong><span>${escapeHtml(step.desc)}</span></div>
            ${step.action}
          </div>`).join('')}
      </div>
    </section>`;
}

function renderEquityCard(trades) {
  const summary = trades.summary || {};
  const curve = trades.equity_curve || [];
  const closed = Number(summary.closed || 0);
  const initial = Number(summary.initial_capital || 0);
  const pnl = Number(summary.net_profit || 0);
  const pnlPct = initial > 0 ? pnl / initial : 0;
  return `
    <section class="card">
      <div class="card-head">
        <div><div class="card-title">Curva de equity simulado</div><div class="card-sub">Capital inicial y resultado acumulado de cada cierre.</div></div>
        <span class="badge ${pnl > 0 ? 'ok' : pnl < 0 ? 'bad' : 'muted'}">${fmtSigned(pnl)} USDT · ${fmtSignedPct(pnlPct)}</span>
      </div>
      <div class="card-body">
        ${closed && curve.length ? equityChart(curve, initial) : `<div class="empty"><strong>Sin cierres todavía</strong><span>La curva aparecerá cuando Freqtrade cierre su primera operación.</span></div>`}
        <div class="chart-meta">
          <span>Inicial <strong>${fmtMoney(initial)}</strong></span>
          <span>Actual <strong>${fmtMoney(summary.equity)}</strong></span>
          <span>Drawdown máx. <strong>${fmtPct(summary.max_drawdown_pct, 2)}</strong></span>
          <span>Profit factor <strong>${closed ? fmtFactor(summary.profit_factor) : '—'}</strong></span>
        </div>
      </div>
    </section>`;
}

function renderBotCard(status) {
  const bot = status.bot || {};
  const analysis = status.analysis || {};
  const environment = status.environment || {};
  const running = Boolean(bot.running);
  return `
    <section class="card pad ${running ? 'accent' : ''}">
      <div class="card-head" style="padding:0 0 8px">
        <div><div class="card-title">Motor de trading</div><div class="card-sub">Freqtrade 2026.10 · spot · dry-run</div></div>
        <span class="badge ${running ? 'ok' : 'muted'}">${running ? (bot.adopted ? 'ADOPTADO' : 'ACTIVO') : 'DETENIDO'}</span>
      </div>
      <div class="stat-value ${running ? 'pos' : ''}" style="font-size:28px">${running ? fmtDuration(bot.uptime_seconds) : '—'}</div>
      <div class="stat-sub">${running ? `PID ${escapeHtml(String(bot.pid ?? '—'))} · iniciado ${fmtTime(bot.started_at)}` : 'El bot no está analizando velas ni evaluando entradas.'}</div>
      <div class="kv" style="margin-top:14px">
        <div class="kv-row"><span class="k">Intérprete</span><span class="v mono small">${escapeHtml(shortPath(environment.python))}</span></div>
        <div class="kv-row"><span class="k">Freqtrade</span><span class="v">${environment.freqtrade ? '<span class="profit-pos">disponible</span>' : '<span class="profit-neg">no instalado</span>'}</span></div>
        <div class="kv-row"><span class="k">Análisis</span><span class="v">${analysis.running ? `activo · cada ${analysis.interval_seconds}s` : 'detenido'}</span></div>
        <div class="kv-row"><span class="k">Último ciclo</span><span class="v">${fmtTime(analysis.generated_at)}</span></div>
      </div>
      ${bot.last_error ? `<div class="banner error" style="margin-top:12px"><span class="banner-icon">✕</span><div><strong>Último error del proceso</strong><br>${escapeHtml(bot.last_error)}</div></div>` : ''}
    </section>`;
}

function renderDecisionCard(analysis) {
  const decision = analysis.decision;
  if (!decision) {
    return `
      <section class="card pad">
        <div class="card-title">Decisión operativa</div>
        <div class="card-sub">Todavía no hay un ciclo de análisis válido.</div>
        <div class="empty">
          <strong>Sin recomendación</strong>
          <span>${escapeHtml(analysis.last_error || 'Esperando datos de mercado.')}</span>
          <button class="btn small" data-action="refresh-analysis">Reintentar ahora</button>
        </div>
      </section>`;
  }
  const session = analysis.session || {};
  return `
    <section class="card pad">
      <div class="card-head" style="padding:0 0 10px">
        <div><div class="card-title">Decisión operativa</div><div class="card-sub">${session.tradeable ? 'Ventana abierta' : 'Ventana cerrada'} · ${escapeHtml(session.weekday_name || '')}</div></div>
        <span class="badge ${session.tradeable ? 'ok' : 'warn'}">${session.tradeable ? 'SESIÓN ABIERTA' : 'SESIÓN CERRADA'}</span>
      </div>
      <div class="decision ${decision.action}">
        <div class="decision-head">
          <span class="decision-action">${ACTION_LABELS[decision.action] || decision.action}</span>
          <span class="badge muted">${fmtTime(analysis.generated_at)}</span>
        </div>
        <div class="decision-headline">${escapeHtml(decision.headline)}</div>
        <ul class="decision-reasons">
          ${(decision.reasons || []).slice(0, 5).map((reason) => `<li>${escapeHtml(reason)}</li>`).join('')}
        </ul>
      </div>
      <div class="kv" style="margin-top:12px">
        <div class="kv-row"><span class="k">Hora de sesión</span><span class="v">${pad2(session.hour_local)}:00 · ${escapeHtml(session.timezone_label || 'UTC')}</span></div>
        <div class="kv-row"><span class="k">Actividad horaria (UTC)</span><span class="v">${fmtNum(session.activity_score, 2)} · ${escapeHtml(session.activity_label || '')}</span></div>
        <div class="kv-row"><span class="k">Próxima ventana</span><span class="v">${fmtDateTime(session.next_open || decision.next_window)}</span></div>
        <div class="kv-row"><span class="k">Pares listos</span><span class="v">${(decision.ready_pairs || []).length ? escapeHtml(decision.ready_pairs.join(', ')) : '—'}</span></div>
      </div>
    </section>`;
}

function renderRiskCard(risk, summary) {
  if (!risk) {
    return `
      <section class="card pad">
        <div class="card-title">Riesgo del día</div>
        <div class="card-sub">Pérdida realizada contra el límite diario.</div>
        <div class="empty">
          <strong>Análisis de riesgo no disponible</strong>
          <span>Se calcula con el analizador de mercado. Revisá los datos locales o la conexión en vivo; las operaciones siguen visibles en Operaciones.</span>
          <button class="btn small ghost" data-action="open-tab" data-tab="mercado">Ir a Mercado</button>
        </div>
      </section>`;
  }
  const limit = Number(risk.daily_limit || 0);
  const pnl = Number(risk.daily_pnl || 0);
  const used = limit > 0 ? Math.min(100, (Math.abs(Math.min(pnl, 0)) / limit) * 100) : 0;
  const progressClass = pnl < 0 ? (used > 75 ? 'bad' : 'warn') : '';
  return `
    <section class="card pad">
      <div class="card-head" style="padding:0 0 8px">
        <div><div class="card-title">Riesgo del día</div><div class="card-sub">Pérdida realizada contra el límite diario.</div></div>
        <span class="badge ${risk.cooldown ? 'warn' : 'muted'}">${risk.cooldown ? 'COOLDOWN' : 'NORMAL'}</span>
      </div>
      <div class="stat-value sm ${pnl < 0 ? 'neg' : pnl > 0 ? 'pos' : ''}">${fmtSigned(pnl)} <span class="small muted">USDT</span></div>
      <div class="stat-sub">Límite diario ${fmtMoney(limit)} USDT · ${used.toFixed(0)}% consumido</div>
      <div class="progress ${progressClass}"><i style="width:${used.toFixed(1)}%"></i></div>
      <div class="kv" style="margin-top:14px">
        <div class="kv-row"><span class="k">Abiertas</span><span class="v">${(risk.open_pairs || []).length} / ${summary.max_open_trades ?? '—'}</span></div>
        <div class="kv-row"><span class="k">Pérdidas consecutivas</span><span class="v">${fmtInt(risk.consecutive_losses)}</span></div>
        <div class="kv-row"><span class="k">Base de Freqtrade</span><span class="v">${risk.db_available ? 'disponible' : 'sin crear'}</span></div>
        <div class="kv-row"><span class="k">Riesgo por operación</span><span class="v">${summary.risk_per_trade ? fmtPct(summary.risk_per_trade) : '—'}</span></div>
      </div>
      ${(risk.warnings || []).map((warning) => `<div class="note" style="margin-top:8px">⚠ ${escapeHtml(warning)}</div>`).join('')}
    </section>`;
}

/* --------------------------------------------------------------------------
   Mercado
   -------------------------------------------------------------------------- */
function renderMarket(status) {
  const analysis = status.analysis || {};
  if (!analysis.available && !analysis.session) {
    return `
      ${renderErrorCard(
        'El análisis de mercado no está disponible',
        analysis.last_error || 'No hay dependencias o datos suficientes para calcular indicadores.'
      )}
      <section class="card pad">
        <div class="card-title">Cómo habilitarlo</div>
        <div class="card-body" style="padding:12px 0 0">
          <ol class="note" style="margin:0;padding-left:18px;display:flex;flex-direction:column;gap:6px">
            <li>Instalá las dependencias con <span class="code">pip install -r requirements-dev.txt</span>.</li>
            <li>Descargá datos desde <strong>Datos y backtest</strong> si preferís no usar red en vivo.</li>
            <li>Verificá el entorno con la tarea <strong>Verificación del entorno</strong>.</li>
          </ol>
          <div style="margin-top:14px"><button class="btn" data-action="refresh-analysis">Reintentar ahora</button></div>
        </div>
      </section>`;
  }

  const session = analysis.session || {};
  const decision = analysis.decision || {};
  const risk = analysis.risk || {};
  const intervalOptions = [15, 30, 60, 120, 300];
  if (!intervalOptions.includes(Number(analysis.interval_seconds))) {
    intervalOptions.push(Number(analysis.interval_seconds));
    intervalOptions.sort((a, b) => a - b);
  }

  return `
    <div class="toolbar">
      <span class="badge ${sourceBadgeClass(analysis.source_mode)}">${SOURCE_LABELS[analysis.source_mode] || 'Sin datos'}</span>
      <span class="badge muted">ciclo ${fmtInt(analysis.cycle)}</span>
      <span class="label">Generado ${fmtTime(analysis.generated_at)}</span>
      <span class="label">Próximo ${fmtTime(analysis.next_run_at)}</span>
      <div class="spacer"></div>
      <div class="toolbar-group">
        <span class="label">Intervalo</span>
        <select class="input" id="analysis-interval" style="width:auto">
          ${intervalOptions.map((value) => `<option value="${value}" ${Number(analysis.interval_seconds) === value ? 'selected' : ''}>${value}s</option>`).join('')}
        </select>
        <button class="btn small" data-action="refresh-analysis">Actualizar</button>
      </div>
    </div>

    <div class="decision ${decision.action || 'esperar'}">
      <div class="decision-head">
        <span class="decision-action">${ACTION_LABELS[decision.action] || 'SIN DECISIÓN'}</span>
        <span class="badge ${session.tradeable ? 'ok' : 'warn'}">${session.tradeable ? 'VENTANA ABIERTA' : 'VENTANA CERRADA'}</span>
      </div>
      <div class="decision-headline">${escapeHtml(decision.headline || 'Sin recomendación todavía.')}</div>
      <ul class="decision-reasons">
        ${(decision.reasons || []).map((reason) => `<li>${escapeHtml(reason)}</li>`).join('')}
      </ul>
    </div>

    <div class="grid grid-4">
      ${statCard('Sesión', session.tradeable ? 'ABIERTA' : 'CERRADA', `${session.weekday_name || ''} · ${fmtNum(session.activity_score, 2)} actividad`)}
      ${statCard('Ventana horaria', `${pad2(status.config.summary.session_start_hour_utc)}:00–${pad2(status.config.summary.session_end_hour_utc)}:00`, `${status.config.summary.timezone_label || status.config.summary.timezone || 'UTC'} · Fines de semana: ${status.config.summary.avoid_weekends ? 'excluidos' : 'incluidos'}`)}
      ${statCard('Próxima apertura', fmtTime(session.next_open), `Zona ${session.timezone_label || status.config.summary.timezone || 'UTC'}`)}
      ${statCard('Riesgo diario', `${fmtSigned(risk.daily_pnl)} / ${fmtMoney(risk.daily_limit)}`, `USDT · cooldown ${risk.cooldown ? 'activo' : 'inactivo'}`, risk.cooldown ? 'neg' : '')}
    </div>

    <div class="grid grid-auto">
      ${(analysis.pairs || []).map(renderPairCard).join('')}
    </div>

    ${Object.keys(analysis.errors || {}).length ? `
      <section class="card pad">
        <div class="card-title">Pares sin datos</div>
        <div class="card-body" style="padding:10px 0 0">
          ${Object.entries(analysis.errors).map(([pair, error]) => `<div class="note"><strong>${escapeHtml(pair)}</strong>: ${escapeHtml(error)}</div>`).join('')}
        </div>
      </section>` : ''}
  `;
}

function renderPairCard(pair) {
  const conditions = pair.conditions || {};
  const ready = Boolean(pair.ready);
  const blocked = Boolean(pair.entry_long) && !ready;
  const change = pair.series && pair.series.length > 1
    ? (pair.series[pair.series.length - 1] / pair.series[0] - 1) * 100
    : 0;
  const age = Number(pair.data_age_minutes ?? 0);
  const isLive = pair.data_source === 'live';
  const stale = !isLive && age > 120;
  return `
    <section class="card pair-card ${ready ? 'ready' : blocked ? 'blocked' : ''}">
      <div class="pair-head">
        <div>
          <div class="pair-symbol">${escapeHtml(pair.pair)}</div>
          <div class="pair-price">${fmtPrice(pair.close)}</div>
          <div class="pair-change ${change >= 0 ? 'profit-pos' : 'profit-neg'}">${change >= 0 ? '+' : ''}${change.toFixed(2)}% en la serie</div>
        </div>
        <span class="badge ${ready ? 'ok' : blocked ? 'warn' : 'muted'}">${ready ? 'SEÑAL' : blocked ? 'BLOQUEADO' : 'SIN SEÑAL'}</span>
      </div>
      ${sparkline(pair.series || [])}
      <div class="pair-metrics">
        ${metric('RSI', fmtNum(pair.rsi, 1))}
        ${metric('ADX', fmtNum(pair.adx, 1))}
        ${metric('Liquidez', fmtNum(pair.liquidity_ratio, 2))}
        ${metric('Volatilidad', fmtNum(pair.volatility_ratio, 2))}
      </div>
      <div class="pair-conditions">
        <div class="chips">${conditionChips(conditions)}</div>
        ${(pair.blockers || []).length ? `<div class="blockers">${pair.blockers.map((item) => `<span class="chip bad">${escapeHtml(item)}</span>`).join('')}</div>` : ''}
      </div>
      <div class="pair-foot">
        <span class="${isLive ? 'source-live' : ''}">${isLive ? '● en vivo' : `◐ ${escapeHtml(pair.data_detail || 'datos locales')}`}</span>
        <span class="${stale ? 'profit-neg' : ''}">${age < 1 ? 'vela actual' : `hace ${age} min`}${stale ? ' · desactualizado' : ''}</span>
      </div>
      ${pair.live_error ? `<div class="note" style="padding:0 18px 14px">En vivo no disponible: ${escapeHtml(pair.live_error)}</div>` : ''}
    </section>`;
}

function conditionChips(conditions) {
  return CONDITIONS
    .filter(([key]) => Object.prototype.hasOwnProperty.call(conditions, key))
    .map(([key, label, title]) => {
      const ok = Boolean(conditions[key]);
      return `<span class="chip ${ok ? 'ok' : 'off'}" title="${escapeHtml(title)}">${ok ? '✓' : '✕'} ${escapeHtml(label)}</span>`;
    })
    .join('');
}

/* --------------------------------------------------------------------------
   Operaciones
   -------------------------------------------------------------------------- */
function renderTrades(status) {
  const trades = status.trades || {};
  if (!trades.available) {
    return `
      ${renderErrorCard(
        'Todavía no hay base de operaciones',
        'Freqtrade crea user_data/tradesv3.dryrun.sqlite al arrancar. Iniciá el bot desde el panel para empezar a registrar operaciones.'
      )}
    `;
  }
  const summary = trades.summary || {};
  const closed = Number(summary.closed || 0);
  const byPair = Object.entries(trades.by_pair || {});
  return `
    <div class="grid grid-4">
      ${statCard('Equity', `${fmtMoney(summary.equity)} <span class="small muted">USDT</span>`, `Inicial ${fmtMoney(summary.initial_capital)} USDT`)}
      ${statCard('Cerradas', fmtInt(summary.closed), `${fmtInt(summary.open)} abierta${summary.open === 1 ? '' : 's'}`)}
      ${statCard('Acierto', fmtPct(summary.win_rate, 1), `${fmtInt(summary.wins)} / ${fmtInt(summary.closed)}`)}
      ${statCard('PnL neto', `<span class="${summary.net_profit >= 0 ? 'profit-pos' : 'profit-neg'}">${fmtSigned(summary.net_profit)}</span> <span class="small muted">USDT</span>`, `Comisiones ${fmtMoney(summary.fees)} USDT`)}
    </div>

    <div class="grid grid-4">
      ${statCard('Profit factor', closed ? fmtFactor(summary.profit_factor) : '—', `Bruto ${fmtMoney(summary.gross_profit)} · Pérdida ${fmtMoney(summary.gross_loss)}`)}
      ${statCard('Drawdown máximo', closed ? fmtPct(summary.max_drawdown_pct, 2) : '—', `Expectativa ${closed ? fmtSigned(summary.avg_trade) : '—'} USDT/op.`)}
      ${statCard('Mejor operación', closed ? fmtSigned(summary.best_trade) : '—', `Media ganadora ${fmtMoney(summary.avg_win)} USDT`, closed && summary.best_trade >= 0 ? 'pos' : '')}
      ${statCard('Peor operación', closed ? fmtSigned(summary.worst_trade) : '—', `Media perdedora ${fmtMoney(summary.avg_loss)} USDT`, closed && summary.worst_trade < 0 ? 'neg' : '')}
    </div>

    ${renderEquityCard(trades)}

    <section class="card">
      <div class="card-head">
        <div><div class="card-title">Posiciones abiertas</div><div class="card-sub">Gestión de stop, trailing y take-profit por la estrategia.</div></div>
        <span class="badge ${summary.open ? 'info' : 'muted'}">${fmtInt(summary.open)}</span>
      </div>
      <div class="card-body">${renderOpenPositions(trades.open || [], true)}</div>
    </section>

    <div class="grid grid-2 align-start">
      <section class="card history-card">
        <div class="card-head">
          <div><div class="card-title">Historial cerrado</div><div class="card-sub">Últimas ${(trades.recent || []).length} operaciones, de la más reciente a la más antigua.</div></div>
        </div>
        <div class="card-body">${renderClosedTable(trades.recent || [], 50, { filterable: true })}</div>
      </section>
      <section class="card">
        <div class="card-head">
          <div><div class="card-title">Resultado por par</div><div class="card-sub">Neto y acierto acumulados.</div></div>
        </div>
        <div class="card-body">
          ${byPair.length ? `<div class="table-wrap"><table>
            <thead><tr><th>Par</th><th class="num">Trades</th><th class="num">Acierto</th><th class="num">Neto</th></tr></thead>
            <tbody>${byPair.map(([pair, stats]) => `
              <tr>
                <td>${escapeHtml(pair)}</td>
                <td class="num">${fmtInt(stats.closed)}</td>
                <td class="num">${fmtPct(stats.closed ? stats.wins / stats.closed : 0, 1)}</td>
                <td class="num ${stats.net_profit >= 0 ? 'profit-pos' : 'profit-neg'}">${fmtSigned(stats.net_profit)}</td>
              </tr>`).join('')}
            </tbody>
          </table></div>` : `<div class="empty"><strong>Sin operaciones cerradas</strong><span>Aún no hay resultados por par.</span></div>`}
        </div>
      </section>
    </div>

    <div class="note">Base: <span class="mono">${escapeHtml(trades.path || '')}</span> · actualizada ${fmtTime(trades.updated_at)}</div>
  `;
}

function renderOpenPositions(open, detailed = false) {
  if (!open.length) {
    return `<div class="empty"><strong>Sin posición abierta</strong><span>El bot espera una señal que pase el gestor de riesgo.</span></div>`;
  }
  return `<div class="table-wrap"><table>
    <thead><tr><th>Par</th><th>Apertura</th><th class="num">Entrada</th><th class="num">Stake</th>${detailed ? '<th class="num">Cantidad</th>' : ''}</tr></thead>
    <tbody>${open.map((trade) => `
      <tr>
        <td><strong>${escapeHtml(trade.pair)}</strong></td>
        <td class="nowrap">${fmtDateTime(trade.open_date)}</td>
        <td class="num">${fmtPrice(trade.open_rate)}</td>
        <td class="num">${fmtMoney(trade.stake_amount)}</td>
        ${detailed ? `<td class="num">${fmtNum(trade.amount, 6)}</td>` : ''}
      </tr>`).join('')}
    </tbody></table></div>`;
}

function renderClosedTable(rows, limit, options = {}) {
  if (!rows.length) {
    return `<div class="empty"><strong>Sin operaciones cerradas</strong><span>El historial aparecerá cuando Freqtrade cierre una operación.</span></div>`;
  }
  const filterable = Boolean(options.filterable);
  const visible = rows.slice(0, limit);
  const pairs = Array.from(new Set(rows.map((trade) => trade.pair).filter(Boolean))).sort();
  const activePair = pairs.includes(S.tradePair) ? S.tradePair : '';
  const controls = filterable
    ? `<div class="toolbar filter-bar">
        <input class="input" id="trade-filter" type="search" placeholder="Buscar por par o motivo de salida…" value="${escapeHtml(S.tradeQuery)}" aria-label="Filtrar operaciones cerradas">
        <select class="input" id="trade-pair-filter" aria-label="Filtrar por par">
          <option value="">Todos los pares</option>
          ${pairs.map((pair) => `<option value="${escapeHtml(pair)}" ${pair === activePair ? 'selected' : ''}>${escapeHtml(pair)}</option>`).join('')}
        </select>
        <span class="note" id="trade-filter-count">${visible.length} de ${rows.length}</span>
      </div>`
    : '';
  return `${controls}<div class="table-wrap" id="trade-history-table"><table>
    <thead><tr><th>Par</th><th>Cierre</th><th>Motivo</th><th class="num">PnL</th><th class="num">%</th></tr></thead>
    <tbody>${visible.map((trade) => `
      <tr ${filterable ? `data-trade-row data-pair="${escapeHtml(trade.pair || '')}" data-search="${escapeHtml(`${trade.pair || ''} ${trade.exit_reason || ''}`.toLowerCase())}"` : ''}>
        <td><strong>${escapeHtml(trade.pair)}</strong></td>
        <td class="nowrap">${fmtDateTime(trade.close_date)}</td>
        <td>${escapeHtml(trade.exit_reason || '—')}</td>
        <td class="num ${trade.profit_abs >= 0 ? 'profit-pos' : 'profit-neg'}">${fmtSigned(trade.profit_abs)}</td>
        <td class="num ${trade.profit_abs >= 0 ? 'profit-pos' : 'profit-neg'}">${fmtPct(trade.profit_ratio, 2)}</td>
      </tr>`).join('')}
    </tbody></table></div>${filterable ? `<div class="empty hidden" id="trade-filter-empty"><strong>Sin coincidencias</strong><span>Probá con otro par o texto de búsqueda.</span></div>` : ''}`;
}

function applyTradeFilters() {
  const rows = Array.from(view().querySelectorAll('[data-trade-row]'));
  if (!rows.length) return;
  const pairSelect = document.getElementById('trade-pair-filter');
  const available = Array.from(new Set(rows.map((row) => row.dataset.pair)));
  if (S.tradePair && !available.includes(S.tradePair)) {
    S.tradePair = '';
    if (pairSelect) pairSelect.value = '';
  }
  const query = (S.tradeQuery || '').trim().toLowerCase();
  const pair = S.tradePair || '';
  let shown = 0;
  rows.forEach((row) => {
    const matchesPair = !pair || row.dataset.pair === pair;
    const matchesQuery = !query || (row.dataset.search || '').includes(query);
    const visible = matchesPair && matchesQuery;
    row.classList.toggle('hidden', !visible);
    if (visible) shown += 1;
  });
  const count = document.getElementById('trade-filter-count');
  if (count) count.textContent = `${shown} de ${rows.length}`;
  const empty = document.getElementById('trade-filter-empty');
  if (empty) empty.classList.toggle('hidden', shown !== 0);
  const wrap = document.getElementById('trade-history-table');
  if (wrap) wrap.classList.toggle('hidden', shown === 0);
}

/* --------------------------------------------------------------------------
   Configuración
   -------------------------------------------------------------------------- */
function renderConfig() {
  const cfg = S.config;
  if (!cfg) {
    return `<section class="card pad"><div class="loading"><div class="spinner"></div><p>Cargando configuración…</p></div></section>`;
  }
  const sections = cfg.sections || {};
  return `
    ${cfg.settings_error ? `<div class="banner error"><span class="banner-icon">✕</span><div><strong>La configuración no es válida</strong><br>${escapeHtml(cfg.settings_error)}</div></div>` : ''}
    ${cfg.using_example ? `<div class="banner warn"><span class="banner-icon">⚠</span><div>Se está leyendo el ejemplo seguro. Al guardar se creará <span class="code">config/config.json</span>.</div></div>` : ''}
    ${S.configNotice ? `<div class="banner info"><span class="banner-icon">i</span><div>${escapeHtml(S.configNotice)}</div></div>` : ''}

    <form id="config-form" autocomplete="off">
      <div id="config-error" class="banner error hidden" role="alert"></div>

      <div class="grid grid-2">
        <section class="card pad">
          <div class="card-title">Pares negociados</div>
          <div class="card-sub">La lista se sincroniza con el par whitelist de Freqtrade.</div>
          <div class="field full" style="margin-top:14px">
            <label for="pairs-input">Pares separados por coma</label>
            <input id="pairs-input" type="text" data-kind="pairs" value="${escapeHtml((cfg.pairs || []).join(', '))}" placeholder="BTC/USDT, ETH/USDT">
            <div class="help">Spot contra USDT. La configuración exige al menos un par y ningún duplicado.</div>
          </div>
        </section>

        <section class="card pad">
          <div class="card-title">Campos derivados (sólo lectura)</div>
          <div class="card-sub">Se recalculan a partir de las secciones editables.</div>
          <div class="kv" style="margin-top:14px">
            <div class="kv-row"><span class="k">dry_run</span><span class="v"><span class="badge ok">true</span></span></div>
            <div class="kv-row"><span class="k">trading_mode</span><span class="v">${escapeHtml(cfg.trading_mode || 'spot')}</span></div>
            <div class="kv-row"><span class="k">exchange</span><span class="v">${escapeHtml(cfg.exchange || 'binance')}</span></div>
            <div class="kv-row"><span class="k">stoploss</span><span class="v">${fmtPct(Math.abs(cfg.derived.stoploss), 2)}</span></div>
            <div class="kv-row"><span class="k">dry_run_wallet</span><span class="v">${fmtMoney(cfg.derived.dry_run_wallet)} USDT</span></div>
            <div class="kv-row"><span class="k">timeframe</span><span class="v">${escapeHtml(cfg.derived.timeframe)}</span></div>
            <div class="kv-row"><span class="k">max_open_trades</span><span class="v">${escapeHtml(String(cfg.derived.max_open_trades))}</span></div>
          </div>
        </section>
      </div>

      <div class="chips" style="margin:16px 0 2px">
        ${(cfg.safety || []).map((item) => `<span class="chip ${item.ok ? 'ok' : 'bad'}" title="${escapeHtml(item.detail || '')}">${item.ok ? '✓' : '✕'} ${escapeHtml(item.label)}</span>`).join('')}
      </div>

      <div class="grid grid-2" style="margin-top:16px">
        ${Object.keys(SECTION_INFO).map((section) => renderConfigSection(section, sections[section] || {})).join('')}
      </div>

      <div class="toolbar config-savebar" style="margin-top:16px;position:sticky;bottom:12px;z-index:5">
        <span class="badge warn hidden" id="config-dirty-badge">Cambios sin guardar</span>
        <div class="note grow">Los cambios se validan con el guardián de seguridad antes de escribir el JSON. Si el bot está activo, reinicialo para aplicarlos.</div>
        <button type="button" class="btn ghost" data-action="reload-config">Descartar y recargar</button>
        <button type="submit" class="btn primary">Guardar configuración</button>
      </div>
    </form>
  `;
}

function renderConfigSection(section, values) {
  const info = SECTION_INFO[section];
  const order = FIELD_ORDER[section] || Object.keys(values);
  const fields = order
    .filter((name) => Object.prototype.hasOwnProperty.call(values, name))
    .map((name) => renderConfigField(section, name, values[name]))
    .join('');
  return `
    <section class="card pad">
      <div class="card-head" style="padding:0 0 12px">
        <div><div class="card-title">${escapeHtml(info.title)}</div><div class="card-sub">${escapeHtml(info.desc)}</div></div>
      </div>
      <div class="form-grid">${fields}</div>
    </section>`;
}

function renderConfigField(section, name, value) {
  const meta = (FIELD_META[section] && FIELD_META[section][name]) || {};
  const label = meta.label || prettyName(name);
  const help = meta.help ? `<div class="help">${escapeHtml(meta.help)}</div>` : '';
  const id = `${section}-${name}`;

  if (typeof value === 'boolean') {
    return `
      <div class="field full">
        <div class="switch-row">
          <div>
            <label for="${id}">${escapeHtml(label)}</label>
            ${help}
          </div>
          <label class="switch">
            <input id="${id}" type="checkbox" data-section="${section}" data-name="${name}" data-kind="bool" ${value ? 'checked' : ''}>
            <span></span>
          </label>
        </div>
      </div>`;
  }

  if (meta.kind === 'select') {
    return `
      <div class="field">
        <label for="${id}">${escapeHtml(label)}</label>
        <select id="${id}" data-section="${section}" data-name="${name}" data-kind="text">
          ${(meta.options || []).map((option) => `<option value="${escapeHtml(option)}" ${String(value) === String(option) ? 'selected' : ''}>${escapeHtml(option)}</option>`).join('')}
        </select>
        ${help}
      </div>`;
  }

  const kind = meta.pct ? 'pct' : meta.kind === 'text' ? 'text' : 'number';
  const display = meta.pct ? parseFloat((Number(value) * 100).toFixed(6)) : value;
  const type = kind === 'text' ? 'text' : 'number';
  const attrs = [
    `id="${id}"`,
    `type="${type}"`,
    `data-section="${section}"`,
    `data-name="${name}"`,
    `data-kind="${kind}"`,
    `value="${escapeHtml(String(display ?? ''))}"`,
  ];
  if (kind === 'number' || kind === 'pct') {
    attrs.push(`step="${meta.step ?? 1}"`);
    if (meta.min !== undefined) attrs.push(`min="${meta.min}"`);
    if (meta.max !== undefined) attrs.push(`max="${meta.max}"`);
  }
  attrs.push('spellcheck="false"');

  const input = `<input ${attrs.join(' ')}>`;
  return `
    <div class="field">
      <label for="${id}">${escapeHtml(label)}</label>
      ${meta.pct ? `<div class="input-with-suffix">${input}<span>%</span></div>` : input}
      ${help}
    </div>`;
}

function markConfigDirty() {
  if (S.configDirty) return;
  S.configDirty = true;
  updateConfigDirtyUi();
}

function updateConfigDirtyUi() {
  const badge = document.getElementById('config-dirty-badge');
  if (badge) badge.classList.toggle('hidden', !S.configDirty);
}

async function saveConfig(form) {
  const errorBox = document.getElementById('config-error');
  if (errorBox) {
    errorBox.classList.add('hidden');
    errorBox.textContent = '';
  }
  const button = form.querySelector('button[type="submit"]');
  if (button) button.disabled = true;

  try {
    const sections = {};
    form.querySelectorAll('[data-section]').forEach((input) => {
      const section = input.dataset.section;
      if (!section) return;
      const name = input.dataset.name;
      const kind = input.dataset.kind;
      let value;
      if (kind === 'bool') {
        value = input.checked;
      } else if (kind === 'pct') {
        value = Number(input.value) / 100;
      } else if (kind === 'number') {
        value = Number(input.value);
      } else {
        value = input.value;
      }
      if ((kind === 'number' || kind === 'pct') && !Number.isFinite(value)) {
        throw new Error(`El campo ${name} debe ser numérico.`);
      }
      if (!sections[section]) sections[section] = {};
      sections[section][name] = value;
    });
    const pairsInput = form.querySelector('[data-kind="pairs"]');
    const pairs = pairsInput
      ? pairsInput.value.split(',').map((item) => item.trim().toUpperCase()).filter(Boolean)
      : undefined;

    const result = await api('/api/config', {
      method: 'POST',
      action: true,
      body: { sections, pairs },
    });
    S.config = result.config;
    S.configNotice = result.message;
    S.configDirty = false;
    toast(result.message, 'ok', 'Configuración guardada');
    renderView(true);
  } catch (error) {
    if (errorBox) {
      errorBox.textContent = error.message;
      errorBox.classList.remove('hidden');
      errorBox.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
    toast(error.message, 'err', 'No se pudo guardar');
  } finally {
    if (button && document.body.contains(button)) button.disabled = false;
  }
}

/* --------------------------------------------------------------------------
   Conexiones
   -------------------------------------------------------------------------- */
function renderConnections(status) {
  const secrets = (status.secrets && status.secrets.values) || {};
  const notif = (S.config && S.config.sections && S.config.sections.notifications) || {};
  const notificationsEnabled = Boolean(notif.enabled);
  const telegramEnabled = Boolean(notif.telegram_enabled);

  return `
    <div class="banner info">
      <span class="banner-icon">i</span>
      <div>Los secretos se guardan en <span class="code">user_data/secrets.env</span> (ignorado por git) y se inyectan al proceso del bot. Nunca se muestran completos en la interfaz.</div>
    </div>

    <div class="grid grid-2">
      <section class="card connection-card">
        <div class="card-head">
          <div><div class="card-title">Telegram</div><div class="card-sub">Mensajes de entrada, salida, rechazos y latidos.</div></div>
          <span class="badge ${telegramEnabled && notificationsEnabled ? 'ok' : 'muted'}">${telegramEnabled && notificationsEnabled ? 'ACTIVO' : 'DESACTIVADO'}</span>
        </div>
        <div class="card-body">
          <div class="chips">
            <span class="badge ${notificationsEnabled ? 'ok' : 'muted'}">Notificaciones ${notificationsEnabled ? 'on' : 'off'}</span>
            <span class="badge ${telegramEnabled ? 'ok' : 'muted'}">Telegram ${telegramEnabled ? 'on' : 'off'}</span>
            <button class="btn small ghost" data-action="open-tab" data-tab="configuracion">Cambiar en configuración</button>
          </div>
          <div class="field">
            <label for="secret-token">Token del bot</label>
            <input id="secret-token" type="password" data-secret="CRYPTOBOT_TELEGRAM_TOKEN" autocomplete="off" spellcheck="false"
              placeholder="${secrets.CRYPTOBOT_TELEGRAM_TOKEN && secrets.CRYPTOBOT_TELEGRAM_TOKEN.configured ? `Configurado (${escapeHtml(secrets.CRYPTOBOT_TELEGRAM_TOKEN.hint)}) — vacío para no cambiar` : 'Pegá el token de BotFather'}">
            <div class="help">${secretSourceText(secrets.CRYPTOBOT_TELEGRAM_TOKEN)}</div>
          </div>
          <div class="field">
            <label for="secret-chat">Chat ID</label>
            <input id="secret-chat" type="text" data-secret="CRYPTOBOT_TELEGRAM_CHAT_ID" autocomplete="off" spellcheck="false"
              placeholder="${secrets.CRYPTOBOT_TELEGRAM_CHAT_ID && secrets.CRYPTOBOT_TELEGRAM_CHAT_ID.configured ? `Configurado (${escapeHtml(secrets.CRYPTOBOT_TELEGRAM_CHAT_ID.hint)}) — vacío para no cambiar` : 'Por ejemplo 123456789'}">
            <div class="help">${secretSourceText(secrets.CRYPTOBOT_TELEGRAM_CHAT_ID)}</div>
          </div>
          <div class="connection-actions">
            <button type="button" class="btn small" data-action="test-channel" data-channel="telegram">Probar Telegram</button>
            ${secrets.CRYPTOBOT_TELEGRAM_TOKEN && secrets.CRYPTOBOT_TELEGRAM_TOKEN.configured ? `<button type="button" class="btn small danger-ghost" data-action="delete-secret" data-key="CRYPTOBOT_TELEGRAM_TOKEN">Borrar token</button>` : ''}
            ${secrets.CRYPTOBOT_TELEGRAM_CHAT_ID && secrets.CRYPTOBOT_TELEGRAM_CHAT_ID.configured ? `<button type="button" class="btn small danger-ghost" data-action="delete-secret" data-key="CRYPTOBOT_TELEGRAM_CHAT_ID">Borrar chat</button>` : ''}
          </div>
        </div>
      </section>

      <section class="card connection-card">
        <div class="card-head">
          <div><div class="card-title">Webhook HTTP</div><div class="card-sub">POST JSON a una URL propia para integrar otro sistema.</div></div>
          <span class="badge ${secrets.CRYPTOBOT_WEBHOOK_URL && secrets.CRYPTOBOT_WEBHOOK_URL.configured ? 'ok' : 'muted'}">${secrets.CRYPTOBOT_WEBHOOK_URL && secrets.CRYPTOBOT_WEBHOOK_URL.configured ? 'CONFIGURADO' : 'SIN URL'}</span>
        </div>
        <div class="card-body">
          <div class="field">
            <label for="secret-webhook">URL del webhook</label>
            <input id="secret-webhook" type="password" data-secret="CRYPTOBOT_WEBHOOK_URL" autocomplete="off" spellcheck="false"
              placeholder="${secrets.CRYPTOBOT_WEBHOOK_URL && secrets.CRYPTOBOT_WEBHOOK_URL.configured ? `Configurado (${escapeHtml(secrets.CRYPTOBOT_WEBHOOK_URL.hint)}) — vacío para no cambiar` : 'https://example.com/cryptobot-hook'}">
            <div class="help">${secretSourceText(secrets.CRYPTOBOT_WEBHOOK_URL)}</div>
          </div>
          <div class="note">El webhook se envía cuando <span class="code">notifications.enabled=true</span> y la URL está definida. Un fallo del canal no detiene el bot.</div>
          <div class="connection-actions">
            <button type="button" class="btn small" data-action="test-channel" data-channel="webhook">Probar webhook</button>
            ${secrets.CRYPTOBOT_WEBHOOK_URL && secrets.CRYPTOBOT_WEBHOOK_URL.configured ? `<button type="button" class="btn small danger-ghost" data-action="delete-secret" data-key="CRYPTOBOT_WEBHOOK_URL">Borrar URL</button>` : ''}
          </div>
        </div>
      </section>
    </div>

    <form id="secrets-form" autocomplete="off">
      <section class="card pad">
        <div class="card-head" style="padding:0 0 12px">
          <div><div class="card-title">Guardar secretos</div><div class="card-sub">Escribí sólo lo que quieras cambiar. Los campos vacíos conservan el valor actual.</div></div>
          <span class="badge ${(status.secrets && Object.values(status.secrets.values).some((item) => item.configured)) ? 'ok' : 'muted'}">ARCHIVO LOCAL</span>
        </div>
        <div class="grid grid-3" style="margin-bottom:14px">
          ${secretInput('CRYPTOBOT_TELEGRAM_TOKEN', 'Token de Telegram', 'password', secrets)}
          ${secretInput('CRYPTOBOT_TELEGRAM_CHAT_ID', 'Chat ID de Telegram', 'text', secrets)}
          ${secretInput('CRYPTOBOT_WEBHOOK_URL', 'URL de webhook', 'password', secrets)}
        </div>
        <div class="toolbar" style="background:transparent;padding:0;border:none">
          <div class="note grow">Los valores nunca vuelven al navegador: sólo se muestran pistas enmascaradas.</div>
          <button type="button" class="btn ghost danger-ghost" data-action="clear-secrets">Eliminar todos</button>
          <button type="submit" class="btn primary">Guardar secretos</button>
        </div>
      </section>
    </form>

    <section class="card pad">
      <div class="card-title">Diagnóstico de canales</div>
      <div class="card-sub">Una prueba envía un mensaje real por el canal elegido y no altera la configuración.</div>
      <div class="grid grid-2" style="margin-top:12px">
        ${diagRow('Telegram', 'Requiere token y chat ID guardados.', 'telegram', secrets)}
        ${diagRow('Webhook', 'Requiere una URL http(s) guardada.', 'webhook', secrets)}
      </div>
    </section>
  `;
}

function secretInput(key, label, type, secrets) {
  const item = secrets[key] || {};
  return `
    <div class="field">
      <label for="form-${key}">${escapeHtml(label)}</label>
      <input id="form-${key}" type="${type}" data-secret="${key}" autocomplete="off" spellcheck="false"
        placeholder="${item.configured ? `Configurado (${escapeHtml(item.hint)})` : 'No configurado'}">
      <div class="help">${item.configured ? `Origen: ${escapeHtml(sourceText(item.source))}` : 'Sin valor local'}</div>
    </div>`;
}

function diagRow(title, description, channel, secrets) {
  const configured =
    channel === 'telegram'
      ? (secrets.CRYPTOBOT_TELEGRAM_TOKEN || {}).configured && (secrets.CRYPTOBOT_TELEGRAM_CHAT_ID || {}).configured
      : (secrets.CRYPTOBOT_WEBHOOK_URL || {}).configured;
  return `
    <div class="toolbar" style="justify-content:space-between">
      <div>
        <div class="card-title">${escapeHtml(title)}</div>
        <div class="note">${escapeHtml(description)}</div>
      </div>
      <button type="button" class="btn small" data-action="test-channel" data-channel="${channel}" ${configured ? '' : 'disabled'}>Enviar prueba</button>
    </div>`;
}

async function saveSecrets(form) {
  const values = {};
  form.querySelectorAll('[data-secret]').forEach((input) => {
    const value = input.value.trim();
    if (value) values[input.dataset.secret] = value;
  });
  if (!Object.keys(values).length) {
    toast('No hay valores nuevos para guardar.', 'info');
    return;
  }
  const result = await action('/api/secrets', { values }, { toast: 'Secretos guardados en user_data/secrets.env.' });
  if (result) await loadStatus();
}

async function deleteSecret(key) {
  const confirmed = await confirmAction({
    title: 'Borrar secreto',
    message: `Se eliminará ${key} de user_data/secrets.env. El bot dejará de usar ese valor al reiniciarse.`,
    confirmLabel: 'Borrar',
    danger: true,
  });
  if (!confirmed) return;
  const result = await action('/api/secrets', { values: { [key]: '' } }, { toast: 'Secreto eliminado.' });
  if (result) await loadStatus();
}

async function clearSecrets() {
  const confirmed = await confirmAction({
    title: 'Eliminar todos los secretos',
    message: 'Se vaciará user_data/secrets.env. Telegram y el webhook dejarán de enviar hasta que los configures de nuevo.',
    confirmLabel: 'Eliminar todo',
    danger: true,
  });
  if (!confirmed) return;
  const result = await action('/api/secrets/clear', {}, { toast: 'Secretos eliminados.' });
  if (result) await loadStatus();
}

async function testChannel(channel, button) {
  if (button) button.disabled = true;
  try {
    const result = await api('/api/secrets/test', {
      method: 'POST',
      action: true,
      body: { channel },
    });
    toast(result.detail || (result.ok ? 'Prueba enviada.' : 'La prueba falló.'), result.ok ? 'ok' : 'err', `Prueba de ${channel}`);
  } catch (error) {
    toast(error.message, 'err', `Prueba de ${channel}`);
  } finally {
    if (button && document.body.contains(button)) button.disabled = false;
  }
}

function secretSourceText(item) {
  if (!item || !item.configured) return 'No configurado.';
  return `Configurado · origen ${escapeHtml(sourceText(item.source))} · pista ${escapeHtml(item.hint)}`;
}

function sourceText(source) {
  if (source === 'file') return 'archivo local';
  if (source === 'environment') return 'variable de entorno';
  return 'sin valor';
}

/* --------------------------------------------------------------------------
   Datos y backtest
   -------------------------------------------------------------------------- */
function renderData(status) {
  const jobs = status.jobs || {};
  const kinds = jobs.kinds || {};
  const timerange = S.jobTimerange || jobs.default_timerange || '20230901-20261101';
  const environment = status.environment || {};
  const data = status.data || [];
  const backtests = status.backtests || [];

  return `
    <div class="toolbar">
      <span class="badge ${environment.freqtrade ? 'ok' : 'bad'}">Freqtrade ${environment.freqtrade ? 'disponible' : 'no instalado'}</span>
      <span class="badge ${environment.pandas && environment.talib ? 'ok' : 'warn'}">Análisis ${environment.pandas && environment.talib ? 'listo' : 'incompleto'}</span>
      <span class="badge ${environment.using_venv ? 'ok' : 'warn'}">${environment.using_venv ? 'Entorno .venv' : 'Otro intérprete'}</span>
      <div class="spacer"></div>
      <span class="note mono">${escapeHtml(status.environment.python_version || '')}</span>
    </div>

    <div class="grid grid-2">
      <section class="card pad">
        <div class="card-title">${escapeHtml(kinds.download ? kinds.download.label : 'Descargar datos')}</div>
        <div class="card-sub">${escapeHtml(kinds.download ? kinds.download.description : '')}</div>
        <div class="field" style="margin-top:14px">
          <label for="job-timerange-download">Rango</label>
          <input id="job-timerange-download" type="text" data-job-timerange value="${escapeHtml(timerange)}" placeholder="YYYYMMDD-YYYYMMDD">
          <div class="help">Descarga las temporalidades de la estrategia con <span class="code">--erase</span>.</div>
        </div>
        <div class="card-actions" style="margin-top:14px">
          <button type="button" class="btn primary" data-action="start-job" data-kind="download" ${jobs.active ? 'disabled' : ''}>Descargar datos</button>
          <button type="button" class="btn ghost" data-action="start-job" data-kind="preflight" ${jobs.active ? 'disabled' : ''}>Verificar entorno</button>
        </div>
      </section>

      <section class="card pad">
        <div class="card-title">${escapeHtml(kinds.backtest ? kinds.backtest.label : 'Ejecutar backtest')}</div>
        <div class="card-sub">${escapeHtml(kinds.backtest ? kinds.backtest.description : '')}</div>
        <div class="field" style="margin-top:14px">
          <label for="job-timerange-backtest">Rango</label>
          <input id="job-timerange-backtest" type="text" data-job-timerange value="${escapeHtml(timerange)}" placeholder="YYYYMMDD-YYYYMMDD">
          <div class="help">Usa las comisiones de la configuración y las protecciones de la estrategia.</div>
        </div>
        <div class="card-actions" style="margin-top:14px">
          <button type="button" class="btn primary" data-action="start-job" data-kind="backtest" ${jobs.active ? 'disabled' : ''}>Ejecutar backtest</button>
          <button type="button" class="btn ghost" data-action="start-job" data-kind="advisor" ${jobs.active ? 'disabled' : ''}>Ejecutar asesor</button>
        </div>
      </section>
    </div>

    <section class="card">
      <div class="card-head">
        <div>
          <div class="card-title">Tarea actual</div>
          <div class="card-sub">${jobs.active ? `${escapeHtml(jobs.label || jobs.kind)} en ejecución · desde ${fmtTime(jobs.started_at)}` : jobs.kind ? `Última: ${escapeHtml(jobs.label || jobs.kind)} · ${fmtDateTime(jobs.finished_at || jobs.started_at)}` : 'Sin tareas ejecutadas en esta sesión.'}</div>
        </div>
        <div class="card-actions">
          ${jobs.active ? `<span class="badge warn">EN EJECUCIÓN</span><button class="btn small danger-ghost" data-action="stop-job">Cancelar</button>` : jobs.kind ? `<span class="badge ${jobs.exit_code === 0 ? 'ok' : 'bad'}">SALIDA ${escapeHtml(String(jobs.exit_code ?? '—'))}</span>` : ''}
        </div>
      </div>
      <div class="card-body">
        ${jobs.command && jobs.command.length ? `<div class="command-line">
          <code class="mono small">${escapeHtml(jobs.command.join(' '))}</code>
          <button type="button" class="btn small ghost" data-action="copy" data-copy="${escapeHtml(jobs.command.join(' '))}">Copiar</button>
        </div>` : ''}
        <pre class="log-console sm" id="job-console">Sin actividad.</pre>
      </div>
    </section>

    <div class="grid grid-2">
      <section class="card">
        <div class="card-head"><div><div class="card-title">Datos históricos</div><div class="card-sub">Archivos feather en user_data/data.</div></div></div>
        <div class="card-body">
          ${data.length ? `<div class="table-wrap"><table><thead><tr><th>Archivo</th><th class="num">KB</th><th class="num">Modificado</th></tr></thead><tbody>
            ${data.map((file) => `<tr><td class="mono small">${escapeHtml(file.name)}</td><td class="num">${fmtNum(file.size_kb, 1)}</td><td class="num nowrap">${fmtDateTime(file.modified)}</td></tr>`).join('')}
          </tbody></table></div>` : `<div class="empty"><strong>Sin datos descargados</strong><span>Descargá velas para backtest y análisis sin conexión.</span></div>`}
        </div>
      </section>
      <section class="card">
        <div class="card-head"><div><div class="card-title">Resultados de backtest</div><div class="card-sub">Archivos en user_data/backtest_results.</div></div></div>
        <div class="card-body">
          ${backtests.length ? `<div class="table-wrap"><table><thead><tr><th>Archivo</th><th class="num">KB</th><th class="num">Modificado</th></tr></thead><tbody>
            ${backtests.map((file) => `<tr><td class="mono small">${escapeHtml(file.name)}</td><td class="num">${fmtNum(file.size_kb, 1)}</td><td class="num nowrap">${fmtDateTime(file.modified)}</td></tr>`).join('')}
          </tbody></table></div>` : `<div class="empty"><strong>Sin resultados</strong><span>Ejecutá un backtest desde el panel.</span></div>`}
        </div>
      </section>
    </div>
  `;
}

async function startJob(kind) {
  const jobs = (S.status && S.status.jobs) || {};
  const spec = (jobs.kinds || {})[kind] || {};
  const needsRange = Boolean(spec.needs_timerange);
  const timerange = S.jobTimerange || jobs.default_timerange;
  const confirmed = await confirmAction({
    title: `Ejecutar: ${spec.label || kind}`,
    message: needsRange
      ? `Se ejecutará la tarea con el rango ${timerange || '(sin rango)'}.\nPuede tardar varios minutos y consume CPU/red.`
      : 'La tarea se ejecutará en segundo plano y su salida aparecerá en la consola.',
    confirmLabel: 'Ejecutar',
  });
  if (!confirmed) return;
  const result = await action(
    '/api/jobs/start',
    { kind, timerange: needsRange ? timerange : null },
    { toast: 'Tarea iniciada.' }
  );
  if (result) {
    S.jobLogs = [];
    S.jobStartedAt = result.started_at || null;
    if (S.tab !== 'datos') await switchTab('datos');
    else renderView(true);
  }
}

async function stopJob() {
  const confirmed = await confirmAction({
    title: 'Cancelar la tarea',
    message: 'Se terminará el proceso de la tarea en curso. Los archivos parciales pueden quedar incompletos.',
    confirmLabel: 'Cancelar tarea',
    danger: true,
  });
  if (!confirmed) return;
  await action('/api/jobs/stop', {}, { toast: 'Tarea cancelada.' });
  await loadStatus();
}

/* --------------------------------------------------------------------------
   Registro
   -------------------------------------------------------------------------- */
function renderLogs(status) {
  const activity = status.activity || {};
  const bot = status.bot || {};
  return `
    <div class="toolbar">
      <div class="segmented" role="tablist" aria-label="Fuente del registro">
        ${logSourceButton('bot', 'Bot')}
        ${logSourceButton('jobs', 'Tareas')}
        ${logSourceButton('activity', 'Actividad')}
      </div>
      <div class="spacer"></div>
      <input class="input" id="log-filter" type="search" placeholder="Filtrar líneas…" value="${escapeHtml(S.logFilter)}" style="max-width:220px" aria-label="Filtrar registro">
      <label class="note" style="display:flex;align-items:center;gap:6px;cursor:pointer">
        <input id="log-errors-only" type="checkbox" ${S.logErrorsOnly ? 'checked' : ''}> Sólo errores
      </label>
      <label class="note" style="display:flex;align-items:center;gap:6px;cursor:pointer">
        <input id="log-autoscroll" type="checkbox" ${S.autoScroll ? 'checked' : ''}> Auto-scroll
      </label>
    </div>

    <section class="card">
      <div class="card-head">
        <div>
          <div class="card-title">${S.logSource === 'bot' ? 'Consola del bot' : S.logSource === 'jobs' ? 'Consola de tareas' : 'Actividad auditada'}</div>
          <div class="card-sub">${S.logSource === 'bot' ? `PID ${escapeHtml(String(bot.pid ?? '—'))} · ${bot.running ? 'en ejecución' : 'detenido'} · ${escapeHtml(shortPath(bot.log_path || ''))}` : S.logSource === 'jobs' ? 'Salida combinada de descargas, backtests y diagnósticos.' : 'Auditoría SQLite, notificaciones JSONL y acciones del panel.'}</div>
        </div>
        <div class="card-actions">
          <span class="note" id="log-count" style="align-self:center"></span>
          <a class="btn small ghost" href="/api/logs/download?target=bot">Descargar bot</a>
          <a class="btn small ghost" href="/api/logs/download?target=freqtrade">Freqtrade</a>
          <a class="btn small ghost" href="/api/logs/download?target=notifications">Notificaciones</a>
          <a class="btn small ghost" href="/api/logs/download?target=panel">Panel</a>
        </div>
      </div>
      <div class="card-body">
        <pre class="log-console" id="log-console">Cargando…</pre>
      </div>
    </section>

    <div class="grid grid-2">
      <section class="card">
        <div class="card-head">
          <div><div class="card-title">Eventos de auditoría</div><div class="card-sub">${fmtInt(activity.audit_count)} evento(s) en la base local.</div></div>
        </div>
        <div class="card-body" style="max-height:420px;overflow:auto">
          ${renderTimeline(activity.events || [], 40)}
        </div>
      </section>
      <section class="card">
        <div class="card-head">
          <div><div class="card-title">Notificaciones</div><div class="card-sub">Últimas entradas del JSONL de notificaciones.</div></div>
        </div>
        <div class="card-body" style="max-height:420px;overflow:auto">
          ${renderNotificationList(activity.notifications || [])}
        </div>
      </section>
    </div>

    <section class="card">
      <div class="card-head"><div><div class="card-title">Acciones del panel</div><div class="card-sub">Arranques, paradas, cambios de configuración y pruebas.</div></div></div>
      <div class="card-body">
        ${renderPanelEvents(activity.panel_events || [])}
      </div>
    </section>
  `;
}

function logSourceButton(source, label) {
  return `<button type="button" class="seg-btn ${S.logSource === source ? 'active' : ''}" data-action="log-source" data-value="${source}">${label}</button>`;
}

function updateLogConsole(preserveScroll = null) {
  const pre = document.getElementById('log-console');
  if (!pre) return;
  let text = '';
  if (S.logSource === 'bot') {
    text = S.botLogs.map((line) => line.text).join('\n');
  } else if (S.logSource === 'jobs') {
    text = S.jobLogs.map((line) => line.text).join('\n');
  } else {
    text = activityLogText();
  }
  let lines = text ? text.split('\n') : [];
  if (S.logFilter) {
    const needle = S.logFilter.toLowerCase();
    lines = lines.filter((line) => line.toLowerCase().includes(needle));
  }
  if (S.logErrorsOnly) {
    lines = lines.filter((line) => /error|fatal|exception|traceback|failed|cr[ií]tico|rechaz/i.test(line));
  }
  const output = lines.join('\n').trim();
  pre.textContent = output || 'Sin registros todavía.';
  const count = document.getElementById('log-count');
  if (count) count.textContent = output ? `${lines.length} línea${lines.length === 1 ? '' : 's'}` : '0 líneas';
  if (S.autoScroll) pre.scrollTop = pre.scrollHeight;
  else if (typeof preserveScroll === 'number') pre.scrollTop = preserveScroll;
}

function updateJobConsole() {
  const pre = document.getElementById('job-console');
  if (!pre) return;
  const text = S.jobLogs.map((line) => line.text).join('\n').trim() || 'Sin actividad.';
  if (pre.textContent !== text) pre.textContent = text;
  pre.scrollTop = pre.scrollHeight;
}

function activityLogText() {
  const status = S.status || {};
  const activity = status.activity || {};
  const lines = [];
  (activity.events || []).slice().reverse().forEach((event) => {
    const pair = event.pair ? ` [${event.pair}]` : '';
    lines.push(`${event.ts}  ${event.event_type}${pair}  ${compactDetails(event.details)}`);
  });
  (activity.notifications || []).slice().reverse().forEach((item) => {
    lines.push(`${item.ts || ''}  NOTIFY ${item.severity || 'info'}  ${item.title || ''}  ${item.message || ''}`);
  });
  (activity.panel_events || []).slice().reverse().forEach((event) => {
    lines.push(`${event.ts || ''}  PANEL  ${event.event || ''}  ${compactDetails(event.details)}`);
  });
  return lines.join('\n');
}

function renderTimeline(events, limit) {
  if (!events.length) {
    return `<div class="empty"><strong>Sin eventos</strong><span>El bot escribe aquí sus decisiones cuando arranca en dry-run.</span></div>`;
  }
  return `<div class="timeline">
    ${events.slice(0, limit).map((event) => {
      const tone = eventTone(event.event_type);
      return `<div class="event">
        <span class="event-dot ${tone}"></span>
        <div class="event-body">
          <div class="event-top">
            <span class="event-type">${escapeHtml(event.event_type)}</span>
            ${event.pair ? `<span class="badge muted">${escapeHtml(event.pair)}</span>` : ''}
            <span class="event-time">${fmtTime(event.ts)}</span>
          </div>
          <div class="event-detail">${escapeHtml(compactDetails(event.details))}</div>
        </div>
      </div>`;
    }).join('')}
  </div>`;
}

function renderNotificationList(items) {
  if (!items.length) {
    return `<div class="empty"><strong>Sin notificaciones</strong><span>Se registran cuando el bot detecta señales, rechazos o salidas.</span></div>`;
  }
  return `<div class="timeline">
    ${items.map((item) => `
      <div class="event">
        <span class="event-dot ${severityTone(item.severity)}"></span>
        <div class="event-body">
          <div class="event-top">
            <span class="event-type">${escapeHtml(item.title || item.event || 'Notificación')}</span>
            <span class="event-time">${fmtTime(item.ts)}</span>
          </div>
          <div class="event-detail">${escapeHtml(item.message || '')}</div>
        </div>
      </div>`).join('')}
  </div>`;
}

function renderPanelEvents(items) {
  if (!items.length) {
    return `<div class="empty"><strong>Sin acciones registradas</strong><span>Desde esta sesión del panel todavía no se ejecutó ninguna acción.</span></div>`;
  }
  return `<div class="table-wrap"><table>
    <thead><tr><th>Hora</th><th>Acción</th><th>Detalle</th></tr></thead>
    <tbody>${items.map((item) => `
      <tr>
        <td class="nowrap">${fmtTime(item.ts)}</td>
        <td><strong>${escapeHtml(item.event || '')}</strong></td>
        <td class="small">${escapeHtml(compactDetails(item.details))}</td>
      </tr>`).join('')}
    </tbody></table></div>`;
}

function eventTone(type) {
  if (!type) return '';
  if (type.includes('rejected') || type.includes('error')) return 'bad';
  if (type.includes('start') || type.includes('approved') || type.includes('filled')) return 'ok';
  if (type.includes('trailing') || type.includes('exit')) return 'info';
  return 'warn';
}

function severityTone(severity) {
  if (severity === 'error' || severity === 'critical') return 'bad';
  if (severity === 'warning') return 'warn';
  if (severity === 'info') return 'ok';
  return '';
}

/* --------------------------------------------------------------------------
   Piezas compartidas
   -------------------------------------------------------------------------- */
function statCard(label, value, sub, tone = '') {
  return `
    <div class="stat">
      <div class="stat-label">${escapeHtml(label)}</div>
      <div class="stat-value ${tone}">${value}</div>
      <div class="stat-sub">${sub}</div>
    </div>`;
}

function metric(label, value) {
  return `<div class="metric"><div class="m-label">${escapeHtml(label)}</div><div class="m-value">${value}</div></div>`;
}

function renderErrorCard(title, message) {
  return `
    <section class="card pad">
      <div class="card-title">${escapeHtml(title)}</div>
      <div class="banner error" style="margin-top:12px">
        <span class="banner-icon">✕</span>
        <div>${escapeHtml(message)}</div>
      </div>
    </section>`;
}

function sparkline(values) {
  const numbers = (values || []).map(Number).filter(Number.isFinite);
  if (numbers.length < 2) {
    return `<div class="spark" style="display:flex;align-items:center;justify-content:center;color:var(--muted-2);font-size:11px">Serie insuficiente</div>`;
  }
  const width = 300;
  const height = 74;
  const pad = 6;
  const min = Math.min(...numbers);
  const max = Math.max(...numbers);
  const span = max - min || 1;
  const points = numbers.map((value, index) => {
    const x = pad + (index * (width - pad * 2)) / (numbers.length - 1);
    const y = height - pad - ((value - min) / span) * (height - pad * 2);
    return [x, y];
  });
  const path = points.map((point, index) => `${index ? 'L' : 'M'}${point[0].toFixed(1)} ${point[1].toFixed(1)}`).join(' ');
  const last = points[points.length - 1];
  const first = points[0];
  const area = `${path} L ${last[0].toFixed(1)} ${height - pad} L ${first[0].toFixed(1)} ${height - pad} Z`;
  const color = numbers[numbers.length - 1] >= numbers[0] ? '#34d399' : '#f87171';
  return `<svg class="spark" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" aria-hidden="true">
    <path d="${area}" fill="${color}" opacity="0.08"></path>
    <path d="${path}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"></path>
  </svg>`;
}

function equityChart(curve, initialCapital) {
  const initial = Number(initialCapital) || 0;
  const points = [
    { equity: initial },
    ...curve.map((point) => ({ ...point, equity: Number(point.equity) || 0 })),
  ];
  if (points.length < 2) {
    return `<div class="empty"><strong>Serie insuficiente</strong><span>Hace falta al menos un cierre para dibujar la curva.</span></div>`;
  }
  const values = points.map((point) => point.equity);
  const width = 640;
  const height = 190;
  const padX = 12;
  const padTop = 16;
  const padBottom = 14;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const coords = values.map((value, index) => {
    const x = padX + (index * (width - padX * 2)) / (values.length - 1);
    const y = padTop + (1 - (value - min) / span) * (height - padTop - padBottom);
    return [x, y];
  });
  const path = coords
    .map((point, index) => `${index ? 'L' : 'M'}${point[0].toFixed(1)} ${point[1].toFixed(1)}`)
    .join(' ');
  const first = coords[0];
  const last = coords[coords.length - 1];
  const area = `${path} L ${last[0].toFixed(1)} ${height - padBottom} L ${first[0].toFixed(1)} ${height - padBottom} Z`;
  const color = values[values.length - 1] >= values[0] ? '#34d399' : '#f87171';
  const grid = [0, 0.25, 0.5, 0.75, 1].map((fraction) => {
    const y = padTop + fraction * (height - padTop - padBottom);
    return `<line x1="${padX}" y1="${y.toFixed(1)}" x2="${width - padX}" y2="${y.toFixed(1)}" stroke="rgba(255,255,255,0.06)" stroke-width="1" vector-effect="non-scaling-stroke"></line>`;
  }).join('');
  return `<div class="equity-chart-wrap">
    <svg class="equity-chart" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img" aria-label="Evolución del equity simulado desde ${fmtMoney(initial)} hasta ${fmtMoney(values[values.length - 1])} USDT en ${curve.length} cierre(s)">
      ${grid}
      <path d="${area}" fill="${color}" opacity="0.10"></path>
      <path d="${path}" fill="none" stroke="${color}" stroke-width="2.2" vector-effect="non-scaling-stroke" stroke-linejoin="round" stroke-linecap="round"></path>
    </svg>
    <div class="chart-range">
      <span>${fmtMoney(min)}</span>
      <span>Rango de equity (USDT) · ${fmtInt(curve.length)} cierre${curve.length === 1 ? '' : 's'}</span>
      <span>${fmtMoney(max)}</span>
    </div>
  </div>`;
}

/* --------------------------------------------------------------------------
   Utilidades
   -------------------------------------------------------------------------- */
function fmtMoney(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return '—';
  return number.toLocaleString('es-AR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function fmtSigned(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return '—';
  return `${number > 0 ? '+' : ''}${fmtMoney(number)}`;
}

function fmtNum(value, digits = 2) {
  const number = Number(value);
  if (!Number.isFinite(number)) return '—';
  return number.toLocaleString('es-AR', { maximumFractionDigits: digits });
}

function fmtInt(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return '0';
  return Math.trunc(number).toLocaleString('es-AR');
}

function fmtPct(value, digits = 2) {
  const number = Number(value);
  if (!Number.isFinite(number)) return '—';
  return `${(number * 100).toFixed(digits)}%`;
}

function fmtSignedPct(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return '—';
  return `${number > 0 ? '+' : ''}${(number * 100).toFixed(2)}%`;
}

function fmtFactor(value) {
  if (value === null || value === undefined) return '∞';
  const number = Number(value);
  if (!Number.isFinite(number)) return '—';
  return number.toFixed(2);
}

function fmtPrice(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return '—';
  const digits = number >= 1000 ? 2 : number >= 1 ? 4 : 6;
  return number.toLocaleString('es-AR', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

function parseTs(value) {
  if (value === null || value === undefined || value === '') return null;
  if (typeof value === 'number') {
    const stamp = value > 1e11 ? value : value * 1000;
    const date = new Date(stamp);
    return Number.isNaN(date.getTime()) ? null : date;
  }
  let text = String(value);
  if (/^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}/.test(text) && !/[zZ]|[+-]\d{2}:?\d{2}$/.test(text)) {
    text = `${text.replace(' ', 'T')}Z`;
  }
  const date = new Date(text);
  return Number.isNaN(date.getTime()) ? null : date;
}

function fmtTime(value) {
  const date = parseTs(value);
  if (!date) return '—';
  return date.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function fmtDateTime(value) {
  const date = parseTs(value);
  if (!date) return '—';
  return date.toLocaleString('es-AR', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function fmtDuration(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (days > 0) return `${days}d ${hours}h ${minutes}m`;
  if (hours > 0) return `${hours}h ${minutes}m`;
  if (minutes > 0) return `${minutes}m ${String(secs).padStart(2, '0')}s`;
  return `${secs}s`;
}

function pad2(value) {
  const number = Number(value);
  return Number.isFinite(number) ? String(Math.trunc(number)).padStart(2, '0') : '--';
}

function shortPath(value) {
  if (!value) return '—';
  const text = String(value);
  if (text.length <= 44) return text;
  return `…${text.slice(-42)}`;
}

function prettyName(name) {
  const text = String(name).replace(/_/g, ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function compactDetails(details) {
  if (details === null || details === undefined) return '';
  if (typeof details !== 'object') return String(details);
  try {
    const text = Object.entries(details)
      .map(([key, value]) => `${key}: ${formatDetailValue(value)}`)
      .join(' · ');
    return text.length > 200 ? `${text.slice(0, 197)}…` : text;
  } catch (error) {
    return '';
  }
}

function formatDetailValue(value) {
  if (value === null || value === undefined) return '—';
  if (Array.isArray(value)) {
    if (!value.length) return '—';
    return value.map((item) => (item && typeof item === 'object' ? '{…}' : String(item))).join(', ');
  }
  if (typeof value === 'object') return '{…}';
  return String(value);
}

function sourceBadgeClass(mode) {
  if (mode === 'live') return 'ok';
  if (mode === 'mixed') return 'info';
  if (mode === 'local') return 'warn';
  return 'bad';
}

function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

/* --------------------------------------------------------------------------
   Toasts, modal y reloj
   -------------------------------------------------------------------------- */
function toast(message, type = 'ok', title = '') {
  const container = document.getElementById('toasts');
  if (!container) return;
  const node = document.createElement('div');
  node.className = `toast ${type === 'err' ? 'err' : type === 'info' ? 'info' : 'ok'}`;
  node.setAttribute('role', type === 'err' ? 'alert' : 'status');
  node.title = 'Clic para cerrar';
  const icon = type === 'err' ? '✕' : type === 'info' ? 'i' : '✓';
  node.innerHTML = `
    <span class="t-icon">${icon}</span>
    <span class="t-body">${title ? `<strong>${escapeHtml(title)}</strong>` : ''}${escapeHtml(message)}</span>`;
  container.appendChild(node);
  const dismiss = () => {
    node.style.opacity = '0';
    node.style.transform = 'translateY(6px)';
    node.style.transition = 'opacity .25s, transform .25s';
    window.setTimeout(() => node.remove(), 260);
  };
  node.addEventListener('click', dismiss);
  window.setTimeout(dismiss, type === 'err' ? 7000 : 4500);
}

function confirmAction({ title, message, confirmLabel = 'Confirmar', danger = false }) {
  return new Promise((resolve) => {
    S.modalResolve = resolve;
    S.modalReturnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    document.getElementById('modal-title').textContent = title;
    document.getElementById('modal-message').textContent = message;
    const confirm = document.getElementById('modal-confirm');
    confirm.textContent = confirmLabel;
    confirm.className = `btn ${danger ? 'danger' : 'primary'}`;
    document.getElementById('modal').classList.remove('hidden');
    const target = danger ? document.getElementById('modal-cancel') : confirm;
    target.focus();
  });
}

function closeModal(result) {
  document.getElementById('modal').classList.add('hidden');
  const resolve = S.modalResolve;
  S.modalResolve = null;
  if (resolve) resolve(result);
  const returnTo = S.modalReturnFocus;
  S.modalReturnFocus = null;
  if (returnTo && document.body.contains(returnTo) && typeof returnTo.focus === 'function') {
    returnTo.focus();
  }
}

function updateClock() {
  const clock = document.getElementById('clock');
  const now = new Date();
  if (clock) {
    clock.textContent = `${now.toISOString().slice(11, 19)} UTC`;
    clock.title = now.toLocaleString('es-AR');
  }
  const pill = document.getElementById('stream-pill');
  if (pill && S.streamState === 'live' && S.lastPayloadAt) {
    const age = Math.max(0, Math.round((Date.now() - S.lastPayloadAt) / 1000));
    pill.title = `Conexión en tiempo real activa · última actualización hace ${age} s`;
  }
}

async function copyText(text) {
  if (!text) return;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      const area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', '');
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.appendChild(area);
      area.select();
      const ok = document.execCommand('copy');
      area.remove();
      if (!ok) throw new Error('No se pudo copiar');
    }
    toast('Copiado al portapapeles.', 'ok');
  } catch (error) {
    toast('No se pudo copiar al portapapeles.', 'err');
  }
}
