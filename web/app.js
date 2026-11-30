"use strict";
const $ = (sel) => document.querySelector(sel);
const FONT = "Chirp, -apple-system, 'Helvetica Neue', sans-serif";
const SVG_NS = "http://www.w3.org/2000/svg";
const state = { job: null, quick: false, busy: false, handle: "", temp: 0.85, count: 5, used: 0, avatar: null, name: null, verified: false, serial: 0, timer: null, texts: new Set() };

// X's icons, filled, so the action row reads as a real post.
const ICONS = {
  reply: "M1.751 10c0-4.42 3.584-8 8.005-8h4.366c4.49 0 8.129 3.64 8.129 8.13 0 2.96-1.607 5.68-4.196 7.11l-8.054 4.46v-3.69h-.067c-4.49.1-8.183-3.51-8.183-8.01zm8.005-6c-3.317 0-6.005 2.69-6.005 6 0 3.37 2.77 6.08 6.138 6.01l.351-.01h1.761v2.3l5.087-2.81c1.951-1.08 3.163-3.13 3.163-5.36 0-3.39-2.744-6.13-6.129-6.13H9.756z",
  repost: "M4.5 3.88l4.432 4.14-1.364 1.46L5.5 7.55V16c0 1.1.896 2 2 2H13v2H7.5c-2.209 0-4-1.79-4-4V7.55L1.432 9.48.068 8.02 4.5 3.88zM16.5 6H11V4h5.5c2.209 0 4 1.79 4 4v8.45l2.068-1.93 1.364 1.46-4.432 4.14-4.432-4.14 1.364-1.46 2.068 1.93V8c0-1.1-.896-2-2-2z",
  like: "M16.697 5.5c-1.222-.06-2.679.51-3.89 2.16l-.805 1.09-.806-1.09C9.984 6.01 8.526 5.44 7.304 5.5c-1.243.07-2.349.78-2.91 1.91-.552 1.12-.633 2.78.479 4.82 1.074 1.97 3.257 4.27 7.129 6.61 3.87-2.34 6.052-4.64 7.126-6.61 1.111-2.04 1.03-3.7.477-4.82-.561-1.13-1.666-1.84-2.908-1.91zm4.187 7.69c-1.351 2.48-4.001 5.12-8.379 7.67l-.503.3-.504-.3c-4.379-2.55-7.029-5.19-8.382-7.67-1.36-2.5-1.41-4.86-.514-6.67.887-1.79 2.647-2.91 4.601-3.01 1.651-.09 3.368.56 4.798 2.01 1.429-1.45 3.146-2.1 4.796-2.01 1.954.1 3.714 1.22 4.601 3.01.896 1.81.846 4.17-.514 6.67z",
  views: "M8.75 21V3h2v18h-2zM18 21V8.5h2V21h-2zM4 21l.004-10h2L6 21H4zm9.248 0v-7h2v7h-2z",
  bookmark: "M4 4.5C4 3.12 5.119 2 6.5 2h11C18.881 2 20 3.12 20 4.5v18.44l-8-5.71-8 5.71V4.5zM6.5 4c-.276 0-.5.22-.5.5v14.56l6-4.29 6 4.29V4.5c0-.28-.224-.5-.5-.5h-11z",
  share: "M12 2.59l5.7 5.7-1.41 1.42L13 6.41V16h-2V6.41l-3.3 3.3-1.41-1.42L12 2.59zM21 15l-.02 3.51c0 1.38-1.12 2.49-2.5 2.49H5.5C4.11 21 3 19.88 3 18.5V15h2v3.5c0 .28.22.5.5.5h12.98c.28 0 .5-.22.5-.5L19 15h2z",
  more: "M3 12c0-1.1.9-2 2-2s2 .9 2 2-.9 2-2 2-2-.9-2-2zm7 0c0-1.1.9-2 2-2s2 .9 2 2-.9 2-2 2-2-.9-2-2zm9 0c0-1.1.9-2 2-2s2 .9 2 2-.9 2-2 2-2-.9-2-2z",
  seal: "M22.25 12c0-1.43-.88-2.67-2.19-3.34.46-1.39.2-2.9-.81-3.91s-2.52-1.27-3.91-.81c-.66-1.31-1.91-2.19-3.34-2.19s-2.67.88-3.33 2.19c-1.4-.46-2.91-.2-3.92.81s-1.26 2.52-.8 3.91c-1.31.67-2.2 1.91-2.2 3.34s.89 2.67 2.2 3.34c-.46 1.39-.21 2.9.8 3.91s2.52 1.26 3.91.81c.67 1.31 1.91 2.19 3.34 2.19s2.68-.88 3.34-2.19c1.39.45 2.9.2 3.91-.81s1.27-2.52.81-3.91c1.31-.67 2.19-1.91 2.19-3.34z",
  check: "M10.54 16.2L6.8 12.46l1.41-1.42 2.26 2.26 4.8-5.23 1.47 1.36-6.2 6.77z",
};
const ACTION_CLASS = { reply: "rp", repost: "rt", like: "lk", views: "vw", bookmark: "bm" };
// Plausible relative times, oldest last: appending a batch reads like a feed.
const TIMES = ["3m", "11m", "27m", "48m", "1h", "2h", "4h", "7h", "13h", "1d", "2d", "4d"];

function avatarURL() {
  return state.avatar || `https://unavatar.io/x/${state.handle}`;
}

function loadImage(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.referrerPolicy = "no-referrer";
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("avatar failed"));
    img.src = url;
  });
}

// Show the profile picture, fall back to the initial letter if it won't load.
function paintAvatar(el, letter) {
  if (!el) return;
  const img = el.querySelector("img");
  const span = el.querySelector("span");
  if (span) span.textContent = letter;
  if (!img) return;
  img.classList.add("hide");
  img.alt = "";
  img.onload = () => img.classList.remove("hide");
  img.onerror = () => img.classList.add("hide");
  img.src = avatarURL();
}

function icon(name) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const path = document.createElementNS(SVG_NS, "path");
  path.setAttribute("d", ICONS[name]);
  svg.append(path);
  return svg;
}

function verifiedBadge() {
  const svg = icon("seal");
  const check = document.createElementNS(SVG_NS, "path");
  check.setAttribute("d", ICONS.check);
  check.setAttribute("fill", "#fff");
  svg.append(check);
  return svg;
}

function action(name, count) {
  const el = document.createElement("span");
  el.className = "a " + ACTION_CLASS[name];
  el.setAttribute("aria-hidden", "true");
  el.append(icon(name));
  if (count != null) {
    const n = document.createElement("span");
    n.textContent = count;
    el.append(n);
  }
  return el;
}

// Stable invented engagement, so a card does not change its numbers.
function hash(text) {
  let h = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}

function countsFor(text) {
  const h = hash(text);
  return {
    reply: 1 + (h % 37),
    repost: 3 + ((h >>> 6) % 260),
    like: 24 + ((h >>> 11) % 1900),
    views: 900 + ((h >>> 15) % 120000),
  };
}

function fmtCount(n) {
  if (n < 1000) return String(n);
  const scaled = n < 1e6 ? n / 1000 : n / 1e6;
  return scaled.toFixed(1).replace(/\.0$/, "") + (n < 1e6 ? "K" : "M");
}

let toastTimer;
function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("on"), 1800);
}

function fitText(g, text, maxWidth) {
  if (g.measureText(text).width <= maxWidth) return text;
  let lo = 0, hi = text.length;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (g.measureText(text.slice(0, mid) + "…").width <= maxWidth) lo = mid;
    else hi = mid - 1;
  }
  return text.slice(0, lo).trimEnd() + "…";
}

const PATH_CACHE = new Map();
function drawIcon(g, name, x, y, size, color) {
  if (!PATH_CACHE.has(name)) PATH_CACHE.set(name, new Path2D(ICONS[name]));
  g.save();
  g.translate(x, y);
  g.scale(size / 24, size / 24);
  g.fillStyle = color;
  g.fill(PATH_CACHE.get(name));
  g.restore();
}

async function call(path, body) {
  const res = await fetch("/api/" + path, body && {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

// On Vercel there is no long-lived server, so one request fetches and generates.
// A 404 means we are running against the local Python server instead.
async function quickCall(handle, n, temp) {
  const res = await fetch("/api/quick", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ handle, n, temp }),
  });
  if (res.status === 404) return null;
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function showBatch(tweets, reset = false) {
  const list = $("#list");
  if (reset) {
    list.replaceChildren();
    state.serial = 0;
    state.texts.clear();
  }
  // The server already filters repeats; this also covers a slow in-flight
  // batch landing after another one, so the feed can never show a clone.
  const fresh = tweets.filter((text) => !state.texts.has(text));
  fresh.forEach((text) => state.texts.add(text));
  list.append(...fresh.map(card));
  $("#cap").textContent = `${list.children.length} tweets · learned from ${state.used} of @${state.handle}’s posts`;
  if (tweets.length < state.count) {
    toast(`Only ${tweets.length} new ${tweets.length === 1 ? "tweet" : "tweets"} left — this account’s posts are very similar.`);
  }
}

// One busy flag for every control that can trigger work, so a double-click or a
// slider change during a request cannot start a second one.
const fetchButton = $("#form button[type=submit]");
const fetchHTML = fetchButton.innerHTML;
const moreButton = $("#more");
const moreHTML = moreButton.innerHTML;

function setBusy(on, label = "working") {
  fetchButton.disabled = on;
  $("#handle").disabled = on;
  $("#temp").disabled = on;
  $("#more").disabled = on;
  for (const option of $("#count").querySelectorAll("button")) option.disabled = on;
  $("#list").setAttribute("aria-busy", String(on));
  document.querySelectorAll(".rng").forEach((row) => row.classList.toggle("busy", on));
  fetchButton.innerHTML = on ? `<span class="spin" aria-hidden="true"></span> ${label}` : fetchHTML;
  moreButton.innerHTML = on ? `<span class="spin" aria-hidden="true"></span> working` : moreHTML;
}

function show(step) {
  document.querySelectorAll("main").forEach((m) => (m.hidden = +m.dataset.step !== step));
  document.querySelectorAll("#stp i").forEach((d, i) => d.classList.toggle("on", i === step - 1));
  $("#stp span").textContent = `0${step} / 03`;
  const main = document.querySelector(`main[data-step="${step}"]`);
  main.classList.remove("in");
  void main.offsetWidth; // restart the entrance animation
  main.classList.add("in");
}

function fail(message) {
  clearTimeout(state.timer);
  state.busy = false;
  setBusy(false);
  $("#err").textContent = message;
  $("#err").hidden = false;
  show(1);
}

// --- step 1: start fetching ------------------------------------------------
$("#form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (state.busy) return;
  state.busy = true;
  setBusy(true, "fetching");
  const handle = $("#handle").value.trim().replace(/^@/, "");
  $("#err").hidden = true;
  $("#warn").hidden = true;
  try {
    const quick = await quickCall(handle, state.count, state.temp);
    if (quick) {
      Object.assign(state, {
        job: null, quick: true, handle,
        avatar: quick.avatar, name: quick.name, verified: !!quick.verified, used: quick.used,
      });
      paintAvatar($("#av2"), handle[0].toUpperCase());
      $("#who").textContent = "@" + handle;
      $("#got").textContent = quick.fetched;
      $("#total").textContent = quick.fetched;
      $("#fill").style.width = "100%";
      if (quick.warning) {
        $("#warn").textContent = quick.warning;
        $("#warn").hidden = false;
      }
      showBatch(quick.tweets, true);
      show(3);
      state.busy = false;
      setBusy(false);
      return;
    }
    const { job } = await call("fetch", { handle });
    Object.assign(state, { job, quick: false, handle, avatar: null, name: null, verified: false });
    paintAvatar($("#av2"), handle[0].toUpperCase());
    $("#who").textContent = "@" + handle;
    $("#got").textContent = "0";
    $("#fill").style.width = "0";
    show(2);
    poll();
  } catch (err) {
    fail(err.message);
  }
});

// --- step 2: follow progress -----------------------------------------------
function poll() {
  call("status?job=" + state.job)
    .then((s) => {
      $("#got").textContent = s.fetched;
      $("#total").textContent = s.total;
      if (s.warning) {
        $("#warn").textContent = s.warning;
        $("#warn").hidden = false;
      } else {
        $("#warn").hidden = true;
      }
      $("#fill").style.width = Math.round((s.fetched / s.total) * 100) + "%";
      if (s.status === "error") return fail(s.error);
      if (s.status === "done") {
        state.used = s.used;
        state.avatar = s.avatar;
        state.name = s.name;
        state.verified = !!s.verified;
        show(3);
        // The submit handler's busy flag is still set from the fetch; release it
        // so the automatic batch can take over the loading state.
        state.busy = false;
        setBusy(false);
        return generate(true);
      }
      state.timer = setTimeout(poll, 800);
    })
    .catch((err) => fail(err.message));
}

$("#stop").addEventListener("click", () => call("stop", { job: state.job }).catch(() => {}));
$("#home").addEventListener("click", () => {
  clearTimeout(state.timer);
  show(1);
});

// --- step 3: generate and copy ---------------------------------------------
async function generate(reset = false) {
  if (state.busy) return;
  state.busy = true;
  setBusy(true, "generating");
  $("#gerr").hidden = true;
  try {
    if (state.quick) {
      const result = await quickCall(state.handle, state.count, state.temp);
      state.used = result.used;
      if (result.warning) {
        $("#warn").textContent = result.warning;
        $("#warn").hidden = false;
      }
      showBatch(result.tweets, reset);
      return;
    }
    const { tweets } = await call("generate", { job: state.job, n: state.count, temp: state.temp, reset });
    showBatch(tweets, reset);
  } catch (err) {
    if (/unknown job/i.test(err.message)) return fail("That session expired — enter the handle again.");
    $("#gerr").textContent = err.message;
    $("#gerr").hidden = false;
    toast(err.message);
  } finally {
    state.busy = false;
    setBusy(false);
  }
}

const CARD_META = new WeakMap();
const zov = $("#zov");
const zbox = $("#zbox");
let zoomNode = null;
let zoomFrom = null;
let zoomTimer = null;
let zoomReturn = null;

function buildTweet(text, stamp, counts, preview = false) {
  const node = $("#tw").content.firstElementChild.cloneNode(true);
  if (preview) node.classList.add("zw");
  paintAvatar(node.querySelector(".av"), state.handle[0].toUpperCase());

  const name = state.name || state.handle[0].toUpperCase() + state.handle.slice(1);
  node.querySelector(".nm").textContent = name;
  const badge = node.querySelector(".vf");
  if (state.verified) {
    badge.append(verifiedBadge());
    badge.title = "Verified account";
    badge.setAttribute("role", "img");
    badge.setAttribute("aria-label", "Verified account");
  }
  node.querySelector(".hn").textContent = "@" + state.handle;
  node.querySelector(".dt").textContent = "· " + stamp;
  node.querySelector(".mo").append(icon("more"));
  node.querySelector(".tx").textContent = text;

  const stats = node.querySelector(".rf");
  stats.append(
    action("reply", fmtCount(counts.reply)),
    action("repost", fmtCount(counts.repost)),
    action("like", fmtCount(counts.like)),
    action("views", fmtCount(counts.views)),
  );

  const end = node.querySelector(".end");
  end.append(action("bookmark"));

  const button = document.createElement("button");
  button.type = "button";
  button.className = "a cp";
  button.title = "Copy as image";
  button.setAttribute("aria-label", "Copy tweet as image");
  const share = icon("share");
  share.classList.add("ic-share");
  const check = icon("check");
  check.classList.add("ic-check");
  button.append(share, check);
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    copyImage(text, button, { stamp, counts });
  });
  end.append(button);

  return node;
}

function card(text) {
  const stamp = TIMES[state.serial++ % TIMES.length];
  const counts = countsFor(text);
  const node = buildTweet(text, stamp, counts);
  CARD_META.set(node, { text, stamp, counts });
  node.tabIndex = 0;
  node.setAttribute("aria-label", "Open full tweet: " + text);
  node.addEventListener("click", (event) => {
    if (event.target.closest(".a")) return;
    if (String(window.getSelection())) return;
    openPreview(node);
  });
  node.addEventListener("keydown", (event) => {
    if (event.target !== node) return;
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      openPreview(node);
    }
  });
  return node;
}

// Grow a larger copy of the tweet out of its card, then dim and blur the feed.
function openPreview(source) {
  if (zoomNode) return;
  const meta = CARD_META.get(source);
  if (!meta) return;
  clearTimeout(zoomTimer);

  zoomReturn = source;
  zoomFrom = source.getBoundingClientRect();
  const node = buildTweet(meta.text, meta.stamp, meta.counts, true);
  zoomNode = node;
  zbox.replaceChildren(node);

  zov.hidden = false;
  document.documentElement.classList.add("zoom-lock");

  const to = node.getBoundingClientRect();
  const scale = Math.min(1, zoomFrom.width / to.width);
  const dx = zoomFrom.left + zoomFrom.width / 2 - (to.left + to.width / 2);
  const dy = zoomFrom.top + zoomFrom.height / 2 - (to.top + to.height / 2);

  node.style.transition = "none";
  node.style.transformOrigin = "center center";
  node.style.transform = `translate(${dx}px, ${dy}px) scale(${scale})`;
  void node.offsetWidth;

  // Commit the start frame, then set the open state in the same task. A forced
  // reflow is enough for the transition and does not depend on rAF running.
  node.style.transition = "";
  node.style.transform = "translate(0, 0) scale(1)";
  zov.style.pointerEvents = "";
  zov.classList.add("on");
  $("#zclose").focus({ preventScroll: true });
}

function closePreview() {
  if (!zoomNode) return;
  const node = zoomNode;
  const from = zoomFrom;
  zoomNode = null;

  if (from) {
    const to = node.getBoundingClientRect();
    const scale = Math.min(1, from.width / to.width);
    const dx = from.left + from.width / 2 - (to.left + to.width / 2);
    const dy = from.top + from.height / 2 - (to.top + to.height / 2);
    node.style.transform = `translate(${dx}px, ${dy}px) scale(${scale})`;
  }
  zov.classList.remove("on");
  zov.style.pointerEvents = "none";
  document.documentElement.classList.remove("zoom-lock");
  clearTimeout(zoomTimer);
  zoomTimer = setTimeout(() => {
    zov.hidden = true;
    zbox.replaceChildren();
    if (zoomReturn && document.contains(zoomReturn)) zoomReturn.focus({ preventScroll: true });
    zoomReturn = null;
    zoomFrom = null;
  }, 360);
}

zov.addEventListener("click", (event) => {
  if (event.target === zov) closePreview();
});
$("#zclose").addEventListener("click", closePreview);

document.addEventListener("keydown", (event) => {
  if (!zoomNode) return;
  if (event.key === "Escape") {
    event.preventDefault();
    return closePreview();
  }
  if (event.key !== "Tab") return;
  const focusables = [...zov.querySelectorAll("button, [tabindex]:not([tabindex='-1'])")];
  const first = focusables[0];
  const last = focusables[focusables.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
});

function wrap(g, text, maxWidth) {
  const lines = [];
  let line = "";
  for (const word of text.split(" ")) {
    const next = line ? `${line} ${word}` : word;
    if (line && g.measureText(next).width > maxWidth) {
      lines.push(line);
      line = word;
    } else line = next;
  }
  return [...lines, line];
}

async function copyImage(text, button, meta) {
  await document.fonts.ready;
  const W = 640, pad = 28, av = 20, gap = 12, lineHeight = 30;
  const cx = pad + av * 2 + gap;
  const cw = W - pad - cx;
  const name = state.name || state.handle[0].toUpperCase() + state.handle.slice(1);
  let pfp = null;
  try {
    pfp = await loadImage(avatarURL());
  } catch {
    pfp = null; // no CORS or no picture: the letter avatar still works
  }

  const canvas = document.createElement("canvas");
  const g = canvas.getContext("2d");
  g.font = `400 20px ${FONT}`;
  const lines = wrap(g, text, cw);
  const textTop = pad + av * 2 + 10;
  const actionTop = textTop + lines.length * lineHeight + 8;
  const H = actionTop + 30 + pad;
  canvas.width = W * 2;
  canvas.height = H * 2;
  g.scale(2, 2);
  g.fillStyle = "#000";
  g.fillRect(0, 0, W, H);

  const ax = pad + av, ay = pad + av;
  g.save();
  g.beginPath();
  g.arc(ax, ay, av, 0, Math.PI * 2);
  g.clip();
  if (pfp) g.drawImage(pfp, ax - av, ay - av, av * 2, av * 2);
  else {
    g.fillStyle = "#2c2c2e";
    g.fillRect(ax - av, ay - av, av * 2, av * 2);
  }
  g.restore();
  g.strokeStyle = "rgba(255,255,255,.18)";
  g.lineWidth = 1;
  g.beginPath();
  g.arc(ax, ay, av, 0, Math.PI * 2);
  g.stroke();
  if (!pfp) {
    g.fillStyle = "#e7e9ea";
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.font = `600 20px ${FONT}`;
    g.fillText(state.handle[0].toUpperCase(), ax, ay + 1);
  }

  g.textAlign = "left";
  g.textBaseline = "middle";
  g.fillStyle = "#e7e9ea";
  g.font = `700 20px ${FONT}`;
  const shownName = fitText(g, name, cw - 150);
  g.fillText(shownName, cx, ay);
  let hx = cx + g.measureText(shownName).width + 6;
  if (state.verified) {
    drawIcon(g, "seal", hx, ay - 9, 18, "#1d9bf0");
    drawIcon(g, "check", hx, ay - 9, 18, "#fff");
    hx += 22;
  }
  g.fillStyle = "#71767b";
  g.font = `400 18px ${FONT}`;
  g.fillText(`@${state.handle} · ${meta.stamp}`, hx + 4, ay + 1);
  drawIcon(g, "more", W - pad - 18, ay - 9, 18, "#71767b");

  g.fillStyle = "#e7e9ea";
  g.font = `400 20px ${FONT}`;
  lines.forEach((line, i) => g.fillText(line, cx, textTop + lineHeight / 2 + i * lineHeight));

  g.font = `400 14px ${FONT}`;
  let x = cx;
  const items = [
    ["reply", fmtCount(meta.counts.reply)],
    ["repost", fmtCount(meta.counts.repost)],
    ["like", fmtCount(meta.counts.like)],
    ["views", fmtCount(meta.counts.views)],
  ];
  for (const [key, label] of items) {
    drawIcon(g, key, x, actionTop + 5, 18, "#71767b");
    g.fillStyle = "#71767b";
    g.fillText(label, x + 24, actionTop + 14);
    x += 24 + g.measureText(label).width + 28;
  }
  drawIcon(g, "bookmark", W - pad - 54, actionTop + 5, 18, "#71767b");
  drawIcon(g, "share", W - pad - 18, actionTop + 5, 18, "#71767b");

  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
  if (!blob) {
    toast("Could not create the image");
    return;
  }
  try {
    await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
    toast("Image copied to clipboard");
  } catch {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `tweet-${state.handle}.png`;
    link.style.display = "none";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 4000);
    toast("Image downloaded");
  }
  button.classList.add("ok");
  setTimeout(() => button.classList.remove("ok"), 1600);
}

$("#more").addEventListener("click", () => generate());
const temp = $("#temp");
temp.addEventListener("input", () => {
  state.temp = +temp.value;
  $("#tempv").textContent = state.temp.toFixed(2);
});
temp.addEventListener("change", () => {
  if ((state.job || state.quick) && $("#list").children.length) generate(true);
});

$("#count").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-n]");
  if (!button) return;
  state.count = +button.dataset.n;
  for (const option of $("#count").querySelectorAll("button")) {
    const on = option === button;
    option.classList.toggle("on", on);
    option.setAttribute("aria-pressed", String(on));
  }
  if ((state.job || state.quick) && $("#list").children.length) generate(true);
});

show(1);
