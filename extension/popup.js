// PageReader popup: a view over the state the service worker keeps. Every control sends one message.
const $ = (s) => document.querySelector(s);
let tabId = null;

// ---- a mock for looking at the popup outside Chrome (popup.html?demo=playing|idle|down|starting|done) -----
// The default states are an English-only install; ?demo=bilingual and ?demo=skipping show a second language.
// Served over http (e.g. python3 -m http.server in extension/), the mock reads _locales/<?lang=en>/messages.json;
// from file:// it cannot, and dynamic labels then show their message keys.
let demoMessages = Promise.resolve({});
if (!globalThis.chrome?.runtime?.id) {
  const q = new URLSearchParams(location.search);
  const mode = q.get('demo') || 'playing';
  const english = {
    serverLangs: ['en'],
    defaultVoices: { en: 'en_0' },
    serverVoices: { en: Array.from({ length: 118 }, (_, i) => `en_${i}`) },
  };
  const both = {
    serverLangs: ['en', 'ru'],
    defaultVoices: { en: 'en_0', ru: 'xenia' },
    serverVoices: {
      en: Array.from({ length: 118 }, (_, i) => `en_${i}`),
      ru: ['aidar', 'baya', 'kseniya', 'eugene', 'xenia'],
    },
  };
  const demo = {
    idle: { ...english, status: 'idle', server: 'ok', count: 0, index: 0, rate: 1, volume: 0.8 },
    down: { status: 'idle', server: 'down', count: 0, index: 0, rate: 1, volume: 0.8 },
    starting: { status: 'idle', server: 'loading', starting: true, count: 0, index: 0, rate: 1, volume: 0.8 },
    playing: {
      ...english, status: 'playing', server: 'ok', count: 48, index: 11, t: 6.2, d: 14.8, rate: 1.25, volume: 0.8,
      tabId: 1, lang: 'auto', currentLang: 'en', rateLang: 'en', voices: { en: 'en_0' },
      title: 'How local speech synthesis runs on a CPU faster than real time',
      current: 'In 2015 the server synthesised 25,000 paragraphs without a single error, and nobody noticed the fan.',
    },
    bilingual: {
      ...both, status: 'playing', server: 'ok', count: 48, index: 11, t: 6.2, d: 14.8, rate: 1.25, volume: 0.8,
      tabId: 1, lang: 'auto', currentLang: 'en', rateLang: 'en', voices: { en: 'en_0' },
      title: 'How local speech synthesis runs on a CPU faster than real time',
      current: 'In 2015 the server synthesised 25,000 paragraphs without a single error, and nobody noticed the fan.',
    },
    skipping: {
      status: 'playing', server: 'ok', count: 12, index: 3, t: 2.1, d: 9.5, rate: 1, volume: 0.8, tabId: 1,
      lang: 'auto', currentLang: 'en', rateLang: 'en', serverLangs: ['en'], defaultVoices: { en: 'en_0' },
      serverVoices: { en: ['en_0', 'en_1'] }, note: { key: 'noteSkipped', args: ['4', 'ru'] },
      title: 'A page in two languages', current: 'Only the English paragraphs of this page are read.',
    },
    done: {
      ...english, status: 'done', server: 'ok', count: 48, index: 47, rate: 1, volume: 0.8,
      title: 'How local speech synthesis works', current: '',
    },
  };
  demoMessages = fetch(`_locales/${q.get('lang') || 'en'}/messages.json`).then((r) => r.json()).catch(() => ({}));
  let messages = {};
  demoMessages.then((m) => {
    messages = m;
  });
  const getMessage = (key, subs = []) => {
    const m = messages[key];
    if (!m) return '';
    return m.message.replace(/\$(\w+)\$/g, (_, name) =>
      (m.placeholders?.[name.toLowerCase()]?.content || '').replace(/\$(\d)/g, (_, d) => subs[d - 1] ?? ''));
  };
  globalThis.chrome = {
    runtime: { id: 'demo', sendMessage: async () => demo[mode], onMessage: { addListener() {} } },
    tabs: { query: async () => [{ id: 1 }] },
    i18n: { getMessage, getUILanguage: () => q.get('lang') || 'en' },
  };
}

// chrome.i18n: the browser's language when the extension has it (_locales/<lang>), else English
const tr = (key, ...subs) => chrome.i18n.getMessage(key, subs.map(String)) || key;
const langName = (l) => tr(`lang_${l}`);
function localize() {
  document.documentElement.lang = chrome.i18n.getUILanguage?.().split('-')[0] || 'en';
  for (const el of document.querySelectorAll('[data-i18n]')) el.textContent = tr(el.dataset.i18n);
  for (const el of document.querySelectorAll('[data-i18n-title]')) el.title = tr(el.dataset.i18nTitle);
  for (const el of document.querySelectorAll('[data-i18n-aria]')) {
    el.setAttribute('aria-label', tr(el.dataset.i18nAria));
  }
}

const send = (msg) => chrome.runtime.sendMessage({ to: 'bg', ...msg });
const LANGS = ['en', 'ru'];      // languages the panel has controls for; the server says which are installed
const NAMES = { xenia: 'Xenia', baya: 'Baya', kseniya: 'Kseniya', aidar: 'Aidar', eugene: 'Eugene' };
let voiceKey = '';            // which server voice list the selects were filled from

function renderVoices(s) {
  const list = s.serverVoices || {};
  const langs = LANGS.filter((l) => (list[l] || []).length);
  $('#voice-row').hidden = !langs.length;
  if (!langs.length) return;
  const key = JSON.stringify(list);
  if (key !== voiceKey) {                                   // fill once per server voice list
    voiceKey = key;
    for (const l of LANGS) {
      $(`#voice-${l}`).replaceChildren(...(list[l] || []).map((v) => new Option(NAMES[v] || v, v)));
    }
  }
  for (const l of LANGS) {
    $(`.pick[data-lang="${l}"]`).hidden = !langs.includes(l);
    const sel = $(`#voice-${l}`);
    if (document.activeElement !== sel) sel.value = (s.voices || {})[l] || (s.defaultVoices || {})[l] || sel.value;
  }
  $('.vsel').classList.toggle('single', langs.length === 1);
}
let ratePrefix = '';          // "EN " / "RU " when the server has both voices: whose speed the slider sets
const rateText = (r) => `${ratePrefix}${Number(r).toFixed(2).replace(/0$/, '')}×`;
const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

function render(s) {
  if (!s) return;
  document.body.dataset.status = s.status;
  document.body.dataset.server = s.server;
  const reading = s.count > 0 && s.status !== 'idle';
  const serverKey = { ok: 'serverOk', loading: 'serverLoading', down: 'serverDown' }[s.server] || 'serverUnknown';
  $('#server-label').textContent = tr(serverKey);
  $('#notice').hidden = s.server !== 'down' && !s.starting;
  $('#notice-title').textContent = tr(s.starting ? 'noticeStarting' : 'noticeDown');
  $('#start').disabled = !!s.starting;
  $('#start').toggleAttribute('data-busy', !!s.starting);
  $('#start-label').textContent = tr(s.starting ? 'starting' : 'startServer');

  $('#title').textContent = reading ? s.title || tr('untitled') : tr('idleTitle');
  $('#snippet').textContent = reading ? (s.status === 'done' ? tr('finished') : s.current) : tr('idleSnippet');
  const frac = reading ? (s.index + (s.d ? Math.min(1, s.t / s.d) : 0)) / s.count : 0;
  $('#fill').style.width = `${(s.status === 'done' ? 1 : frac) * 100}%`;
  // the language switch only matters with a second language installed, and offers only installed ones
  const installed = s.serverLangs || [];
  const bilingual = installed.length > 1;
  $('#lang-row').hidden = !bilingual;
  const picked = installed.includes(s.lang) ? s.lang : 'auto';
  const tag = bilingual && reading && s.currentLang ? ` · ${s.currentLang.toUpperCase()}` : '';
  $('#counter').textContent = reading ? tr('counter', s.index + 1, s.count) + tag : '—';
  document.querySelectorAll('.seg button').forEach((b) => {
    b.hidden = b.dataset.lang !== 'auto' && !installed.includes(b.dataset.lang);
    b.setAttribute('aria-checked', String(b.dataset.lang === picked));
  });
  $('#clock').textContent = reading && s.d ? `${fmt(s.t)} / ${fmt(s.d)}` : '';

  const playing = s.status === 'playing' || s.status === 'loading';
  $('#play-glyph').setAttribute('href', playing ? '#i-pause' : '#i-play');
  $('#play').title = tr(playing ? 'pause' : (s.status === 'paused' ? 'resume' : 'play'));
  $('#play').setAttribute('aria-label', $('#play').title);
  $('#prev').disabled = !reading || s.index === 0;
  $('#next').disabled = !reading || s.index >= s.count - 1;

  ratePrefix = bilingual && s.rateLang ? `${s.rateLang.toUpperCase()} ` : '';
  $('#rate').setAttribute('aria-label', bilingual && s.rateLang ? tr('speedFor', langName(s.rateLang)) : tr('speed'));
  if (document.activeElement !== $('#rate')) $('#rate').value = s.rate;
  if (document.activeElement !== $('#volume')) $('#volume').value = s.volume;
  $('#rate-v').textContent = rateText(s.rate);
  $('#volume-v').textContent = `${Math.round(s.volume * 100)}%`;

  renderVoices(s);
  // an error, or else a note about the reading (paragraphs skipped because their language is not installed)
  const note = s.note ? tr(s.note.key, s.note.args[0], langName(s.note.args[1])) : '';
  $('#error').hidden = !s.error && !note;
  $('#error').textContent = s.error || note;
  $('#error').classList.toggle('note', !s.error && !!note);
  $('#here').hidden = !(reading && tabId && s.tabId !== tabId);
}

async function init() {
  await demoMessages;
  localize();
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  tabId = tab?.id ?? null;
  render(await send({ type: 'get-state' }));
  chrome.runtime.onMessage.addListener((m) => {
    if (m.to === 'popup' && m.type === 'state') render(m.state);
  });
  setInterval(() => send({ type: 'check-server' }).catch(() => {}), 3000);

  $('#play').onclick = () => send({ type: 'toggle', tabId }).then(render);
  $('#prev').onclick = () => send({ type: 'prev' }).then(render);
  $('#next').onclick = () => send({ type: 'next' }).then(render);
  $('#here').onclick = () => send({ type: 'start', tabId }).then(render);
  $('#server').onclick = () => send({ type: 'check-server' });
  $('#start').onclick = async () => {
    $('#start-status').hidden = true;
    $('#host-missing').hidden = true;
    const r = await send({ type: 'start-server' }).catch((e) => ({ ok: false, message: e.message }));
    if (r && r.ok) return;
    $('#host-missing').hidden = !r?.missingHost;
    $('#start-status').hidden = !!r?.missingHost;
    $('#start-status').textContent = tr('startFailed', r?.message || tr('noAnswer'));
  };
  for (const l of LANGS) {
    $(`#voice-${l}`).onchange = (e) => send({ type: 'set-voice', lang: l, voice: e.target.value }).then(render);
  }
  document.querySelectorAll('.seg button').forEach((b) => {
    b.onclick = () => send({ type: 'set-lang', lang: b.dataset.lang }).then(render);
  });
  $('#rate').oninput = (e) => {
    $('#rate-v').textContent = rateText(e.target.value);
    send({ type: 'set-rate', rate: +e.target.value });
  };
  $('#volume').oninput = (e) => {
    $('#volume-v').textContent = `${Math.round(e.target.value * 100)}%`;
    send({ type: 'set-volume', volume: +e.target.value });
  };
  document.addEventListener('keydown', (e) => {
    if (e.target.tagName === 'INPUT') return;
    if (e.code === 'Space') {
      e.preventDefault();
      $('#play').click();
    }
    if (e.key === 'ArrowLeft') $('#prev').click();
    if (e.key === 'ArrowRight') $('#next').click();
  });
}
init();
