// PageReader service worker: the hub between the popup, the page (content.js) and the player (offscreen.js).
// State lives here and in chrome.storage.session, so it survives the worker being put to sleep mid-article.
importScripts('lang.js');                  // splitByScript: one paragraph per language in mixed text
// The server's address. Another instance (another PAGEREADER_PORT) is used by setting `server` in storage, e.g. from
// the service worker's console: chrome.storage.local.set({ server: 'http://127.0.0.1:3611' }). Loopback only.
const DEFAULT_SERVER = 'http://127.0.0.1:3610';
const serverFrom = (v) => (/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(v || '') ? v : DEFAULT_SERVER);
let serverUrl = DEFAULT_SERVER;
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === 'local' && changes.server) serverUrl = serverFrom(changes.server.newValue);
});
const PREFETCH = 2;              // paragraphs fetched ahead of the one playing
const tr = (key, ...subs) => chrome.i18n.getMessage(key, subs.map(String)) || key;
const langName = (l) => tr(`lang_${l}`);

const idle = () => ({
  status: 'idle',               // idle | loading | playing | paused | done | error
  server: 'unknown',            // unknown | ok | loading | down
  mode: 'page',                 // page (Readability article) | selection (selected text)
  lang: 'auto',                 // auto | en | ru: what the user picked (a language not installed counts as auto)
  hint: '',                     // the page's <html lang>, for paragraphs without letters
  tabId: null, session: '', title: '', paragraphs: [], ids: [], langs: [],
  index: 0, offset: 0, t: 0, d: 0, error: '', volume: 1,
  rates: { ru: 1, en: 1 },      // playback speed per language, remembered across sessions; volume is shared
  lastLang: 'en',               // language of the last paragraph played (what the speed slider shows when idle)
  voices: {},                   // chosen voice per language, remembered; missing -> the server's default
  note: null,                   // {key, args}: paragraphs skipped because their language is not installed
});
// settings and server state that survive a new reading
const keep = () => ({
  rates: state.rates, volume: state.volume, lang: state.lang, lastLang: state.lastLang, voices: state.voices,
  server: state.server, serverLangs: state.serverLangs, serverVoices: state.serverVoices,
  defaultVoices: state.defaultVoices,
});

// The language whose speed applies now: the forced one, else the paragraph playing, else the last one heard.
const installed = () => state.serverLangs || ['en'];
const forced = () => (state.lang !== 'auto' && installed().includes(state.lang) ? state.lang : '');
const langOf = (i) => forced() || state.langs[i] || state.lastLang || 'en';
// a paragraph whose language the server does not have is skipped (the server would answer 422)
const playable = (i) => !state.langs[i] || installed().includes(state.langs[i]);
const rateLang = () => (state.ids.length && state.status !== 'idle') ? langOf(state.index) : langOf(-1);
const rateFor = (lang) => state.rates[lang] ?? 1;
let state = idle();
let restored = restore();

async function restore() {
  const { state: stored } = await chrome.storage.session.get('state');
  const saved = await chrome.storage.local.get(['rate', 'rates', 'volume', 'lang', 'lastLang', 'voices', 'server']);
  serverUrl = serverFrom(saved.server);
  const old = saved.rate ?? 1;                    // older versions stored one speed for all languages under `rate`
  const rates = { ru: old, en: old, ...(saved.rates || {}) };
  state = {
    ...idle(), ...(stored || {}), rates, volume: saved.volume ?? 1, lang: saved.lang ?? 'auto',
    lastLang: saved.lastLang ?? 'en', voices: saved.voices ?? {},
  };
}

function publish(save = true) {
  if (save) chrome.storage.session.set({ state });
  chrome.runtime.sendMessage({ to: 'popup', type: 'state', state: view() }).catch(() => {});
}

const view = () => ({
  ...state, paragraphs: undefined, ids: undefined, langs: undefined, count: state.ids.length,
  current: state.paragraphs[state.index] || '', currentLang: state.langs[state.index] || '',
  rateLang: rateLang(), rate: rateFor(rateLang()),
});

// ---- helpers ------------------------------------------------------------------------------------
// Calls a function of content.js in the tab directly (executeScript), never through tabs.sendMessage: a content
// script injected by another version of the extension can still be in the tab and would answer messages with its
// own code. The version check reaches only the copy this version injected.
const VERSION = chrome.runtime.getManifest().version;
async function pageCall(tabId, name, ...args) {
  const [r] = await chrome.scripting.executeScript({
    target: { tabId },
    func: (name, args, v) => (
      window.__pageReader?.version === v ? { value: window.__pageReader[name](...args) } : null
    ),
    args: [name, args, VERSION],
  });
  return r?.result;                              // null: this version's content.js is not in the tab
}
const toTab = ({ type, index }) => pageCall(state.tabId, type, ...(index != null ? [index] : []));
const toPlayer = (msg) => chrome.runtime.sendMessage({ to: 'player', ...msg });

async function checkServer() {
  try {
    const r = await fetch(`${serverUrl}/health`, { signal: AbortSignal.timeout(1500) });
    const h = await r.json();
    state.server = h.ready ? 'ok' : 'loading';
    state.serverLangs = h.langs?.length ? h.langs : ['en'];
    if (h.voices && Object.keys(h.voices).length) state.serverVoices = h.voices;
    if (h.default_voices) state.defaultVoices = h.default_voices;
  } catch {
    state.server = state.starting ? 'loading' : 'down';         // not listening yet while it starts
  }
  return state.server;
}

let creating = null;
async function ensureOffscreen() {
  const ctx = await chrome.runtime.getContexts({ contextTypes: ['OFFSCREEN_DOCUMENT'] });
  if (ctx.length) return;
  creating ||= chrome.offscreen.createDocument({
    url: 'offscreen.html', reasons: ['AUDIO_PLAYBACK'], justification: 'Plays the speech synthesised for the page',
  }).finally(() => {
    creating = null;
  });
  await creating;
}

async function extract(tabId) {
  let r = await pageCall(tabId, 'extract');
  if (r) return r.value;
  await chrome.scripting.insertCSS({ target: { tabId }, files: ['content.css'] });
  await chrome.scripting.executeScript({ target: { tabId }, files: ['vendor/Readability.js', 'content.js'] });
  r = await pageCall(tabId, 'extract');
  if (!r) throw new Error(tr('errPageScript'));
  return r.value;
}

// a red "!" on the toolbar button when the server is off (menu and hotkeys have no popup to show it)
function badge(down) {
  chrome.action.setBadgeText({ text: down ? '!' : '' });
  if (down) chrome.action.setBadgeBackgroundColor({ color: '#b91c1c' });
}

// The popup's "Start server" button: native/pagereader_host.py launches server.py, then we wait for the models.
const HOST = 'io.github.thewhitewater.pagereader';
async function startServer() {
  let r;
  try {
    r = await chrome.runtime.sendNativeMessage(HOST, { cmd: 'start' });
  } catch (e) {                                 // "Specified native messaging host not found." and the like
    return { ok: false, missingHost: /not found|forbidden/i.test(e.message), message: e.message };
  }
  if (!r?.ok) return { ok: false, message: r?.message || tr('errHostNoReply') };
  state.starting = true;
  state.server = 'loading';
  publish(false);
  for (let i = 0; i < 90 && await checkServer() !== 'ok'; i++) await new Promise((ok) => setTimeout(ok, 1000));
  state.starting = false;
  if (state.server !== 'ok') state.server = 'down';
  badge(state.server === 'down');
  publish(false);
  return state.server === 'ok' ? { ok: true } : { ok: false, message: tr('errServerTimeout') };
}

// ---- actions ------------------------------------------------------------------------------------
// Clean state for a new reading; false when the server is down (the popup then shows how to start it).
async function begin(tabId, mode) {
  await stop(false);
  state = { ...idle(), ...keep(), tabId, mode, status: 'loading' };
  publish();
  const down = await checkServer() === 'down';
  badge(down);
  if (down) {
    state.status = 'idle';
    publish();
    return false;
  }
  return true;
}

async function start(tabId) {
  if (!await begin(tabId, 'page')) return;
  let res;
  try {
    res = await extract(tabId);
  } catch (e) {
    return fail(tr('errCannotRead', e.message || e));
  }
  if (!res || !res.paragraphs.length) return fail(tr('errNoText'));
  // a block holding an English original and its Russian translation is read as two paragraphs, one voice
  // each; blockOf[i] is the page block paragraph i came from (highlight and alt+click go by block).
  // Split here rather than in content.js, so content.js does not depend on lang.js being injected next to it.
  const parts = [];
  const blockOf = [];
  res.paragraphs.forEach((t, b) => splitByScript(t).forEach((p) => {
    parts.push(p);
    blockOf.push(b);
  }));
  state.blockOf = blockOf;
  await speak(res.title, parts, res.lang);
}

// Selected text: line breaks of the selection become paragraphs. The page is not highlighted (the selection is).
async function readSelection(tabId, frameId, fallback = '') {
  let text = '';
  let hint = '';
  try {
    const target = frameId != null ? { tabId, frameIds: [frameId] } : { tabId, allFrames: true };
    const found = await chrome.scripting.executeScript({
      target,
      func: () => ({ text: getSelection().toString(), lang: document.documentElement.lang || '' }),
    });
    const hit = found.map((r) => r.result).find((r) => r && r.text.trim());
    if (hit) ({ text, lang: hint } = hit);
  } catch {}
  text ||= fallback;                                   // pages where scripts are not allowed: the menu's flat copy
  const paragraphs = text.split(/\n+/)
    .map((p) => p.replace(/\s+/g, ' ').trim())
    .filter((p) => /[\p{L}\p{N}]/u.test(p))
    .flatMap((p) => splitByScript(p));
  if (!await begin(tabId, 'selection')) return;
  if (!paragraphs.length) return fail(tr('errSelectFirst'));
  await speak(tr('selectionTitle'), paragraphs, hint);
}

// Queue the paragraphs on the server (it picks the language of each) and play from `from`.
async function speak(title, paragraphs, hint = '', from = 0, play = true) {
  const tabId = state.tabId;
  state.title = title;
  state.paragraphs = paragraphs;
  state.hint = hint;
  state.session = `${tabId}-${Date.now()}`;
  try {
    const r = await fetch(`${serverUrl}/prefetch`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        paragraphs: state.paragraphs, session: state.session, lang: forced() || 'auto', hint, voices: state.voices,
      }),
    });
    if (!r.ok) throw new Error(tr('errServerStatus', r.status));
    const res = await r.json();
    state.ids = res.ids;
    state.langs = res.langs || [];
    if (res.installed?.length) state.serverLangs = res.installed;
  } catch (e) {
    state.server = 'down';
    return fail(tr('errPrefetch', e.message));
  }
  // paragraphs in a language the server does not have: say so once, and skip them while reading
  const missing = state.langs.filter((l) => l && !installed().includes(l));
  state.note = missing.length ? { key: 'noteSkipped', args: [missing.length, missing[0]] } : null;
  if (missing.length && missing.length === state.langs.length) {
    state.note = null;
    return fail(tr('errLangMissing', langName(missing[0])));
  }
  if (play) await playIndex(from);
  else publish();
}

// The language was switched mid-reading: queue again and restart the current paragraph in the new voice.
async function relang() {
  if (!state.paragraphs.length || ['idle', 'done', 'error'].includes(state.status)) return publish();
  toPlayer({ type: 'stop' }).catch(() => {});
  await speak(state.title, state.paragraphs, state.hint, state.index);
}

function fail(msg) {
  state.status = 'error';
  state.error = msg;
  publish();
}

// dir: which way to step over paragraphs that cannot be played (back for "previous", forward otherwise)
async function playIndex(i, offset = 0, dir = 1) {
  state.stalled = false;
  while (i >= 0 && i < state.ids.length && !playable(i)) {
    i += dir;
    offset = 0;
  }
  if (i < 0) return playIndex(0, 0, 1);
  if (i >= state.ids.length) return finish();
  state.index = i;
  state.offset = offset;
  state.t = 0;
  state.d = 0;
  state.status = 'loading';
  state.error = '';
  publish();
  if (state.mode === 'page') toTab({ type: 'highlight', index: state.blockOf?.[i] ?? i }).catch(() => {});
  await ensureOffscreen();
  const ahead = [];
  for (let k = i + 1; k < state.ids.length && ahead.length < PREFETCH; k++) if (playable(k)) ahead.push(state.ids[k]);
  const urls = [state.ids[i], ...ahead].map((id) => `${serverUrl}/audio/${id}`);
  const lang = langOf(i);
  if (lang !== state.lastLang) {
    state.lastLang = lang;
    chrome.storage.local.set({ lastLang: lang });
  }
  await toPlayer({
    type: 'play', url: urls[0], prefetch: urls.slice(1), rate: rateFor(lang), volume: state.volume, seek: offset,
    index: i,
  });
}

async function finish() {
  state.status = 'done';
  state.offset = 0;
  publish();
  toTab({ type: 'clear' }).catch(() => {});
}

async function pause() {
  if (state.status === 'loading') {                 // still fetching: cancel it, resume restarts the paragraph
    toPlayer({ type: 'stop' }).catch(() => {});
    state.offset = 0;
    state.status = 'paused';
    state.stalled = true;
    return publish();
  }
  if (state.status !== 'playing') return;
  try {
    const r = await toPlayer({ type: 'pause' });
    state.offset = r?.t || 0;
  } catch {}
  state.status = 'paused';
  publish();
}

async function resume() {
  if (!state.stalled) {
    try {
      const r = await toPlayer({ type: 'resume' });
      if (r === true) {
        state.status = 'playing';
        return publish();
      }
    } catch {}
  }
  state.stalled = false;
  await playIndex(state.index, state.offset);   // nothing loaded, or the player was closed while paused
}

async function stop(save = true) {
  toPlayer({ type: 'stop' }).catch(() => {});
  if (state.tabId) toTab({ type: 'clear' }).catch(() => {});
  state = { ...idle(), ...keep() };
  if (save) publish();
}

async function toggle(tabId) {
  if (state.status === 'playing' || state.status === 'loading') return pause();
  if (state.status === 'paused') return resume();
  return start(tabId);
}

// ---- messages -----------------------------------------------------------------------------------
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (msg.to === 'player' || msg.to === 'popup') return false;
  (async () => {
    await restored;
    switch (msg.type) {
      case 'get-state':
        checkServer().then(() => publish(false));
        return reply(view());
      case 'check-server':
        await checkServer();
        badge(state.server === 'down');
        publish(false);
        return reply(state.server);
      case 'start-server':
        return reply(await startServer());
      case 'start':
        await start(msg.tabId);
        break;
      case 'toggle':
        await toggle(msg.tabId);
        break;
      case 'stop':
        await stop();
        break;
      case 'prev':
        if (state.ids.length) await playIndex(Math.max(0, state.index - 1), 0, -1);
        break;
      case 'next':
        if (state.ids.length) await playIndex(state.index + 1);
        break;
      case 'seek':
        if (sender.tab && sender.tab.id !== state.tabId) break;     // alt+click on a page we are not reading
        if (state.ids.length) {                       // the page sends a block index: start at its first paragraph
          const i = state.blockOf?.length ? state.blockOf.indexOf(msg.index) : msg.index;
          if (i >= 0) await playIndex(i);
        }
        break;
      case 'set-rate': {                          // the speed of the language heard now (see rateLang)
        const lang = rateLang();
        state.rates = { ...state.rates, [lang]: msg.rate };
        chrome.storage.local.set({ rates: state.rates });
        toPlayer({ type: 'set', rate: msg.rate }).catch(() => {});
        publish();
        break;
      }
      case 'set-lang':
        state.lang = msg.lang;
        chrome.storage.local.set({ lang: state.lang });
        await relang();
        break;
      case 'set-voice': {                         // {lang, voice}: heard at once if that language is playing
        state.voices = { ...state.voices, [msg.lang]: msg.voice };
        chrome.storage.local.set({ voices: state.voices });
        const reading = state.paragraphs.length && !['idle', 'done', 'error'].includes(state.status);
        if (reading && langOf(state.index) === msg.lang) await relang();
        else if (reading) await speak(state.title, state.paragraphs, state.hint, state.index, false); // later ones only
        else publish();
        break;
      }
      case 'set-volume':
        state.volume = msg.volume;
        chrome.storage.local.set({ volume: state.volume });
        toPlayer({ type: 'set', volume: state.volume }).catch(() => {});
        publish();
        break;
      // from the player
      case 'player-playing':
        state.status = 'playing';
        state.server = 'ok';
        publish();
        break;
      case 'player-progress':
        state.t = msg.t;
        state.d = msg.d;
        publish(false);
        break;
      case 'player-ended':
        await playIndex(state.index + 1);
        break;
      case 'player-error':
        if (msg.status >= 400) {
          state.error = tr('errParagraphSkipped', state.index + 1, msg.message);
          await playIndex(state.index + 1);
        } else {
          state.server = 'down';
          fail(tr('errNoAudio', msg.message));
        }
        break;
    }
    reply(view());
  })();
  return true;
});

chrome.commands.onCommand.addListener(async (cmd, tab) => {
  await restored;
  if (!tab) return;
  if (cmd === 'toggle') toggle(tab.id);
  if (cmd === 'read-selection') readSelection(tab.id);
});

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: 'read-selection', title: tr('menuSelection'), contexts: ['selection'] });
    chrome.contextMenus.create({ id: 'read-page', title: tr('menuPage'), contexts: ['page'] });
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  await restored;
  if (!tab) return;
  if (info.menuItemId === 'read-selection') readSelection(tab.id, info.frameId, info.selectionText);
  if (info.menuItemId === 'read-page') start(tab.id);
});

chrome.tabs.onRemoved.addListener(async (tabId) => {
  await restored;
  if (tabId === state.tabId) stop();
});
