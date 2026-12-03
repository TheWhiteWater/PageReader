// PageReader player: the one <audio> element of the extension. Lives in an offscreen document so the sound
// keeps going when the popup closes and the service worker sleeps. Fetches each paragraph's WAV from the
// local server (long-poll: the server answers when the paragraph is synthesised) and keeps a few ahead.
const audio = new Audio();
audio.preservesPitch = true;
const blobs = new Map();          // url -> Promise<blob URL>
const order = [];                 // urls in fetch order, oldest first, for eviction
let token = 0;                    // which 'play' command is current
let lastProgress = 0;

const tell = (msg) => chrome.runtime.sendMessage({ to: 'bg', ...msg }).catch(() => {});

function fetchBlob(url) {
  if (!blobs.has(url)) {
    const p = fetch(url).then(async (r) => {
      if (!r.ok) {
        const e = new Error(`${r.status} ${(await r.text()).slice(0, 200)}`);
        e.status = r.status;
        throw e;
      }
      return URL.createObjectURL(await r.blob());
    }).catch((e) => {
      blobs.delete(url);
      throw e;
    });
    blobs.set(url, p);
    order.push(url);
    while (order.length > 8) {
      const old = order.shift();
      blobs.get(old)?.then(URL.revokeObjectURL).catch(() => {});
      blobs.delete(old);
    }
  }
  return blobs.get(url);
}

async function play({ url, prefetch = [], rate = 1, volume = 1, seek = 0 }) {
  const my = ++token;
  try {
    const src = await fetchBlob(url);
    if (my !== token) return;
    audio.src = src;
    audio.playbackRate = rate;
    audio.volume = volume;
    if (seek) audio.currentTime = seek;
    await audio.play();
    tell({ type: 'player-playing' });
    for (const u of prefetch) {                   // in order, so the server keeps the queue order
      try {
        await fetchBlob(u);
      } catch {}
    }
  } catch (e) {
    if (my === token) tell({ type: 'player-error', message: e.message || String(e), status: e.status || 0 });
  }
}

audio.addEventListener('ended', () => tell({ type: 'player-ended' }));
audio.addEventListener('timeupdate', () => {
  const now = Date.now();
  if (now - lastProgress < 400) return;
  lastProgress = now;
  tell({ type: 'player-progress', t: audio.currentTime, d: audio.duration || 0 });
});
audio.addEventListener('error', () => tell({ type: 'player-error', message: 'audio element error', status: 0 }));

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg.to !== 'player') return false;
  switch (msg.type) {
    case 'play':
      play(msg);
      reply(true);
      break;
    case 'pause':
      audio.pause();
      reply({ t: audio.currentTime });
      break;
    case 'resume':
      audio.play().then(() => reply(true), (e) => reply({ error: e.message }));
      return true;
    case 'set':
      if (msg.rate != null) audio.playbackRate = msg.rate;
      if (msg.volume != null) audio.volume = msg.volume;
      reply(true);
      break;
    case 'stop':
      token++;
      audio.pause();
      audio.removeAttribute('src');
      audio.load();
      reply(true);
      break;
    default:
      reply(false);
  }
  return false;
});
