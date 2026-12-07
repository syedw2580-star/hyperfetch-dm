const BRIDGE_URL = "http://127.0.0.1:45777";

async function init() {
  const badge = document.getElementById("statusBadge");
  const chk = document.getElementById("interceptChk");
  const mediaList = document.getElementById("mediaList");

  try {
    const res = await fetch(`${BRIDGE_URL}/health`);
    if (res.ok) {
      badge.textContent = "Connected";
      badge.className = "badge ok";
    } else {
      badge.textContent = "Offline";
      badge.className = "badge off";
    }
  } catch {
    badge.textContent = "Offline";
    badge.className = "badge off";
  }

  const { interceptEnabled = true } = await chrome.storage.local.get("interceptEnabled");
  chk.checked = interceptEnabled;
  chk.addEventListener("change", () => {
    chrome.storage.local.set({ interceptEnabled: chk.checked });
  });

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab) return;

  chrome.runtime.sendMessage({ type: "GET_TAB_MEDIA", tabId: tab.id }, (resp) => {
    const items = (resp && resp.items) || [];
    if (!items.length) return;
    mediaList.innerHTML = "";
    items.forEach((item) => {
      const row = document.createElement("div");
      row.className = "media-item";
      const label = document.createElement("div");
      label.className = "url";
      label.title = item.url;
      label.textContent = `[${item.type}] ${item.url}`;

      const btn = document.createElement("button");
      btn.textContent = "Download";
      btn.addEventListener("click", () => {
        chrome.runtime.sendMessage({
          type: "SEND_DOWNLOAD",
          payload: { url: item.url, referer: tab.url || "", auto_start: true },
        });
        btn.textContent = "Sent";
        btn.disabled = true;
      });
      row.appendChild(label);
      row.appendChild(btn);
      mediaList.appendChild(row);
    });
  });
}

init();
