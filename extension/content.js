// PageReader content script: finds the article with Readability, cuts it into paragraphs that map back to
// live elements, and highlights the one being read. Injected on demand by background.js.
(() => {
  // Already here in this version: nothing to do. A copy from another version (the extension was updated with
  // the tab open) is taken down first, so its listener does not answer with old code.
  const VERSION = chrome.runtime.getManifest().version;
  const prev = window.__pageReader;
  if (prev?.alive() && prev.version === VERSION) return;
  try {
    prev?.dispose?.();
  } catch {}
  const BLOCKS = 'p, h1, h2, h3, h4, h5, h6, li, blockquote, figcaption, dt, dd, td, th';
  // Code is not read aloud: a terminal dump of a few thousand characters is minutes of noise and a busy CPU.
  const CODE_BLOCK = 'pre, textarea, .highlight, .codehilite, .code-block, .hljs, [data-language]';
  const INLINE_CODE = 'code, kbd, samp';
  const norm = (s) => s.replace(/\s+/g, ' ').trim();
  const words = (s) => /[\p{L}\p{N}]/u.test(s);
  const key = (s) => norm(s).toLowerCase();
  let els = [];          // live element per paragraph (null when the text was not found on the page)
  let current = -1;

  // text of a block without the code blocks inside it (a <li> holding a <pre> keeps only its words)
  // and with <br> as a space (translators put the translation after a <br>: "skills.Как" otherwise)
  function textOf(el) {
    if (!el.querySelector(CODE_BLOCK + ', br')) return norm(el.textContent);
    const copy = el.cloneNode(true);
    copy.querySelectorAll(CODE_BLOCK).forEach((c) => c.remove());
    copy.querySelectorAll('br').forEach((b) => b.replaceWith(' '));
    return norm(copy.textContent);
  }

  // a line that is all code (a command on its own, `msfconsole -q`) is code too; inline code in prose stays
  function isCode(el) {
    if (el.closest(CODE_BLOCK)) return true;
    const all = textOf(el).length;
    if (!all) return false;
    const code = [...el.querySelectorAll(INLINE_CODE)].filter((c) => !c.parentElement.closest(INLINE_CODE))
      .reduce((n, c) => n + norm(c.textContent).length, 0);
    return code / all >= 0.9;
  }

  // leaf blocks: a <li> that holds <p>s is skipped in favour of its <p>s, so nothing is read twice
  const leafBlocks = (root) => [...root.querySelectorAll(BLOCKS)]
    .filter((el) => !el.querySelector(BLOCKS) && !isCode(el));

  function extract() {
    let article = null;
    try {
      article = new Readability(document.cloneNode(true), { keepClasses: true }).parse();   // classes mark code blocks
    } catch {}
    let title = norm(article?.title || document.title || '');
    let texts;
    if (article?.content) {
      const doc = new DOMParser().parseFromString(article.content, 'text/html');
      texts = leafBlocks(doc.body).map(textOf);
    } else {
      texts = leafBlocks(document.body).map(textOf).filter((t) => t.length >= 40);
    }
    texts = texts.filter((t, i, a) => t.length >= 2 && words(t) && t !== a[i - 1]);
    if (title && key(texts[0] || '') !== key(title)) texts.unshift(title);

    // map each paragraph back to the page: exact text first, then the first 80 characters
    const live = leafBlocks(document.body).filter((el) => el.offsetParent !== null || el.getClientRects().length);
    const byText = new Map();
    const byHead = new Map();
    for (const el of live) {
      const k = key(textOf(el));
      if (!k) continue;
      (byText.get(k) || byText.set(k, []).get(k)).push(el);
      const h = k.slice(0, 80);
      (byHead.get(h) || byHead.set(h, []).get(h)).push(el);
    }
    const take = (m, k) => {
      const a = m.get(k);
      return a && a.length ? a.shift() : null;
    };
    const found = texts.map((t) => take(byText, key(t)) || take(byHead, key(t).slice(0, 80)));

    // one entry per page block; background.js splits mixed-language blocks (lang.js) and highlights by block
    // index, so this script depends on nothing else being injected next to it
    els = found;
    return { title, paragraphs: texts, lang: document.documentElement.lang || article?.lang || '' };
  }

  function highlight(i) {
    clear();
    const el = els[i];
    if (!el) return;
    el.classList.add('pagereader-current');
    current = i;
    const r = el.getBoundingClientRect();
    if (r.top < 0 || r.bottom > window.innerHeight) el.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }

  function clear() {
    if (current >= 0 && els[current]) els[current].classList.remove('pagereader-current');
    current = -1;
  }

  // alt+click on a paragraph: read from there
  const onClick = (e) => {
    if (!e.altKey || !els.length) return;
    const i = els.findIndex((el) => el && el.contains(e.target));
    if (i < 0) return;
    e.preventDefault();
    chrome.runtime.sendMessage({ to: 'bg', type: 'seek', index: i }).catch(() => {});
  };
  document.addEventListener('click', onClick, true);

  // background.js calls extract/highlight/clear directly through window.__pageReader (executeScript), so there
  // is no message listener here that a copy from another version could answer

  function dispose() {
    clear();
    document.removeEventListener('click', onClick, true);
  }

  const alive = () => {
    try {
      return !!chrome.runtime?.id;
    } catch {
      return false;
    }
  };
  window.__pageReader = { version: VERSION, alive, extract, highlight, clear, dispose };
})();
