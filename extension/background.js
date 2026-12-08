const BRIDGE_URL = "http://127.0.0.1:45777";
const MEDIA_EXT_RE = /\.(m3u8|mp4|mkv|webm)(\?|$)/i;

// Per-tab detected media URLs stored in session/memory map
const tabMedia = new Map();

async function isBridgeAlive() {
  try {
    const res = await fetch(`${BRIDGE_URL}/health`, { method: "GET" });
    return res.ok;
  } catch {
    return false;
  }
}

async function sendToHyperFetch(payload) {
  const res = await fetch(`${BRIDGE_URL}/download`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return res.ok;
}

const recentUrls = new Map();

// Intercept ONLY newly started, in-progress file downloads (ignore browser history/sync items)
chrome.downloads.onCreated.addListener(async (item) => {
  if (item.state !== "in_progress") return;
  const startedMs = item.startTime ? Date.parse(item.startTime) : Date.now();
  if (!Number.isFinite(startedMs) || Date.now() - startedMs > 15000) return;

  const url = item.finalUrl || item.url;
  if (!url || !/^https?:\/\//i.test(url)) return;

  const now = Date.now();
  if (recentUrls.has(url) && now - recentUrls.get(url) < 10000) return;
  recentUrls.set(url, now);

  const { interceptEnabled = true } = await chrome.storage.local.get("interceptEnabled");
  if (!interceptEnabled) return;

  if (!(await isBridgeAlive())) return;

  const ok = await sendToHyperFetch({
    url,
    filename: item.filename ? item.filename.split(/[\\/]/).pop() : "",
    referer: item.referrer || "",
    auto_start: true,
  });

  if (ok) {
    chrome.downloads.cancel(item.id, () => {
      chrome.downloads.erase({ id: item.id });
    });
  }
});

// Sniff .m3u8 / .mp4 / .mkv / .webm streams on active tabs
chrome.webRequest.onCompleted.addListener(
  (details) => {
    if (details.tabId < 0) return;
    if (!MEDIA_EXT_RE.test(details.url)) return;
    const list = tabMedia.get(details.tabId) || [];
    if (!list.some((x) => x.url === details.url)) {
      list.unshift({ url: details.url, type: details.url.includes(".m3u8") ? "HLS" : "MEDIA" });
      if (list.length > 15) list.pop();
      tabMedia.set(details.tabId, list);
    }
  },
  { urls: ["<all_urls>"] }
);

chrome.tabs.onRemoved.addListener((tabId) => tabMedia.delete(tabId));

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.type === "GET_TAB_MEDIA") {
    sendResponse({ items: tabMedia.get(msg.tabId) || [] });
    return true;
  }
  if (msg.type === "SEND_DOWNLOAD") {
    sendToHyperFetch(msg.payload)
      .then((ok) => sendResponse({ ok }))
      .catch(() => sendResponse({ ok: false }));
    return true;
  }
});
