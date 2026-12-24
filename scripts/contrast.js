// SPDX-License-Identifier: AGPL-3.0-or-later
//
// contrast.js: measure the contrast of every piece of visible text on a loaded page.
//
// Usage: evaluate the whole file in the page (it is one arrow function that takes an
// options object), for example with Playwright `page.evaluate(source, {})` or
// chrome-devtools evaluate_script. scripts/contrast_check.py does this for every page.
//
// It walks every text node under <body>, and the value or placeholder of every text
// field, takes the parent's computed text colour, composites the translucent
// backgrounds up the ancestor chain onto the first opaque one (the page canvas last),
// and computes the WCAG 2 contrast ratio. A ratio below 4.5 fails, or below 3 for large
// text (24 px, or 18.66 px at weight 700 or more).
//
// Skipped, because a reader cannot see them or WCAG exempts them: aria-hidden
// subtrees, text with no painted box, text clipped away by an ancestor (screen-reader-
// only text), disabled controls, and MapLibre's canvas. Text over a background image
// or gradient (or clipped to one) cannot be measured here: it is returned as
// "unmeasured", never as a pass.
//
// Returns {checked, failures: [{selector, text, ratio, min, fg, bg}], unmeasured: [...]}.
// Opacity on the text or an ancestor is folded into the text colour's alpha.
(opts) => {
  opts = opts || {};
  const swatch = document.createElement('canvas');
  swatch.width = swatch.height = 1;
  const sctx = swatch.getContext('2d', { willReadFrequently: true });
  const cache = new Map();

  // Any CSS colour Chrome understands (rgb, oklch, color-mix results) to sRGB bytes.
  function parse(css) {
    if (cache.has(css)) return cache.get(css);
    sctx.clearRect(0, 0, 1, 1);
    sctx.fillStyle = '#000';
    sctx.fillStyle = css;
    sctx.fillRect(0, 0, 1, 1);
    const d = sctx.getImageData(0, 0, 1, 1).data;
    // Un-premultiply: getImageData returns straight alpha for 8-bit, so d is already straight.
    const out = { r: d[0], g: d[1], b: d[2], a: d[3] / 255 };
    cache.set(css, out);
    return out;
  }
  function over(top, base) {
    const a = top.a + base.a * (1 - top.a);
    if (a === 0) return { r: 0, g: 0, b: 0, a: 0 };
    return {
      r: (top.r * top.a + base.r * base.a * (1 - top.a)) / a,
      g: (top.g * top.a + base.g * base.a * (1 - top.a)) / a,
      b: (top.b * top.a + base.b * base.a * (1 - top.a)) / a,
      a,
    };
  }
  function lum(c) {
    const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
  }
  function ratio(a, b) {
    const x = lum(a), y = lum(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
  }
  const hex = (c) => '#' + [c.r, c.g, c.b].map((v) => Math.round(v).toString(16).padStart(2, '0')).join('');

  function selectorOf(el) {
    const parts = [];
    for (let n = el, i = 0; n && n.nodeType === 1 && n !== document.body && i < 3; n = n.parentElement, i++) {
      let s = n.tagName.toLowerCase();
      if (n.id) s += '#' + n.id;
      else if (n.classList.length) s += '.' + [...n.classList].slice(0, 2).join('.');
      parts.unshift(s);
    }
    return parts.join(' > ');
  }

  // Is the box visible: has a size, is not clipped away by an overflow ancestor.
  function visibleRect(rect, el) {
    if (rect.width <= 1 || rect.height <= 1) return false;
    let box = { l: rect.left, t: rect.top, r: rect.right, b: rect.bottom };
    for (let n = el; n && n !== document.documentElement; n = n.parentElement) {
      const cs = getComputedStyle(n);
      if (cs.display === 'none' || cs.visibility === 'hidden' || cs.visibility === 'collapse') return false;
      if (cs.display === 'contents') continue;
      if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
        const r = n.getBoundingClientRect();
        if (cs.overflowX !== 'visible') { box.l = Math.max(box.l, r.left); box.r = Math.min(box.r, r.right); }
        if (cs.overflowY !== 'visible') { box.t = Math.max(box.t, r.top); box.b = Math.min(box.b, r.bottom); }
        if (box.r - box.l <= 1 || box.b - box.t <= 1) return false;
      }
      if (cs.clip && cs.clip !== 'auto' && /rect\(\s*0(px)?[ ,]+0(px)?[ ,]+0(px)?[ ,]+0(px)?\s*\)/.test(cs.clip)) return false;
      if (cs.clipPath && /inset\(\s*50%|inset\(\s*100%/.test(cs.clipPath)) return false;
    }
    // Off the page on the left or top (the usual hidden-by-position trick).
    const sx = window.scrollX, sy = window.scrollY;
    if (rect.right + sx < 0 || rect.bottom + sy < 0) return false;
    return true;
  }

  // Effective opacity of the element and every ancestor.
  function opacityOf(el) {
    let o = 1;
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) o *= parseFloat(getComputedStyle(n).opacity);
    return o;
  }

  // The composited background behind an element, or {unmeasured: reason}.
  function backgroundOf(el, fromPoint) {
    const layers = [];
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
      const cs = getComputedStyle(n);
      // A gradient, or an image that repeats behind the text, cannot be measured. A single
      // icon drawn at one spot (a select's arrow, a search field's glass) is not behind the
      // text: the element's own background colour is what the text sits on.
      if (cs.backgroundImage && cs.backgroundImage !== 'none') {
        const icon = !/gradient/.test(cs.backgroundImage) && /^no-repeat/.test(cs.backgroundRepeat);
        if (!icon) return { unmeasured: 'background image or gradient on ' + selectorOf(n) };
      }
      const c = parse(cs.backgroundColor);
      if (c.a > 0) layers.push(c);
      if (c.a === 1) break;
    }
    let base = layers.length && layers[layers.length - 1].a === 1 ? layers.pop() : null;
    if (!base) {
      const scheme = getComputedStyle(document.documentElement).colorScheme || '';
      base = /dark/.test(scheme) && !/light/.test(scheme) ? { r: 18, g: 18, b: 18, a: 1 } : { r: 255, g: 255, b: 255, a: 1 };
    }
    let out = base;
    for (let i = layers.length - 1; i >= 0; i--) out = over(layers[i], out);
    return out;
  }

  function judge(el, label, fgCss, rect, sizeEl) {
    if (el.closest('[aria-hidden="true"], canvas, .maplibregl-canvas-container')) return;
    if (el.closest('[aria-disabled="true"]')) return;
    const ctl = el.closest('button, input, select, textarea, fieldset');
    if (ctl && ctl.matches(':disabled')) return;
    if (!visibleRect(rect, el)) return;
    const cs = getComputedStyle(sizeEl || el);
    if (cs.webkitBackgroundClip === 'text' || cs.backgroundClip === 'text') {
      unmeasured.push({ selector: selectorOf(el), text: label, reason: 'text clipped to a background' });
      return;
    }
    const bg = backgroundOf(sizeEl || el);
    if (bg.unmeasured) { unmeasured.push({ selector: selectorOf(el), text: label, reason: bg.unmeasured }); return; }
    let fg = parse(fgCss);
    fg = { r: fg.r, g: fg.g, b: fg.b, a: fg.a * opacityOf(el) };
    if (fg.a === 0) return;
    const eff = over(fg, bg);
    const r = ratio(eff, bg);
    const px = parseFloat(cs.fontSize);
    const large = px >= 24 || (px >= 18.66 && parseInt(cs.fontWeight, 10) >= 700);
    const min = large ? 3 : 4.5;
    checked++;
    if (r < min) failures.push({ selector: selectorOf(el), text: label, ratio: Math.round(r * 100) / 100, min, fg: hex(eff), bg: hex(bg) });
  }

  const failures = [], unmeasured = [];
  let checked = 0;

  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = node.nodeValue.replace(/\s+/g, ' ').trim();
    if (!text) continue;
    const el = node.parentElement;
    if (!el || /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|OPTION|TEXTAREA)$/.test(el.tagName)) continue;
    range.selectNodeContents(node);
    const rects = [...range.getClientRects()].filter((r) => r.width > 1 && r.height > 1);
    if (!rects.length) continue;
    const cs = getComputedStyle(el);
    judge(el, text.slice(0, 40), cs.webkitTextFillColor || cs.color, rects[0]);
  }

  // Text fields: the typed value, and the placeholder of an empty one.
  document.querySelectorAll('input, textarea, select').forEach((el) => {
    const type = (el.getAttribute('type') || 'text').toLowerCase();
    if (/^(hidden|checkbox|radio|file|range|color|image|button|submit|reset)$/.test(type)) return;
    const rect = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    if (el.tagName === 'SELECT') {
      const label = (el.selectedOptions[0] && el.selectedOptions[0].textContent || '').trim().slice(0, 40);
      if (label) judge(el, label, cs.color, rect);
      return;
    }
    if (el.value) judge(el, el.value.slice(0, 40), cs.webkitTextFillColor || cs.color, rect);
    else if (el.placeholder) judge(el, el.placeholder.slice(0, 40), getComputedStyle(el, '::placeholder').color, rect);
  });

  return { checked, failures, unmeasured };
}
