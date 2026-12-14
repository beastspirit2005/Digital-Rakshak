const DEFAULT_API_BASE = "https://rakshak-backend.vercel.app/api/v1";
const CACHE_TTL_MS = 10 * 60 * 1000;

const memoryOriginCache = new Map();

function extractOriginOnly(rawUrl) {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null;
    }
    return `${parsed.protocol}//${parsed.hostname}`;
  } catch {
    return null;
  }
}

async function runPreflightForTab(tabId, rawUrl) {
  const origin = extractOriginOnly(rawUrl);
  if (!origin) return null;

  const { shieldToken, apiBase } = await chrome.storage.local.get([
    "shieldToken",
    "apiBase",
  ]);
  if (!shieldToken) return null;

  const cached = memoryOriginCache.get(origin);
  if (cached && Date.now() - cached.ts < CACHE_TTL_MS) {
    await notifyTabBanner(tabId, cached.data);
    return cached.data;
  }

  try {
    const endpoint = `${(apiBase || DEFAULT_API_BASE).replace(/\/$/, "")}/pro-shield/preflight-check`;
    const res = await fetch(endpoint, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Rakshak-Shield-Token": shieldToken,
      },
      body: JSON.stringify({ url_or_domain: origin }),
    });
    if (!res.ok) return null;

    const data = await res.json();
    memoryOriginCache.set(origin, { ts: Date.now(), data });
    await chrome.storage.local.set({ lastResult: data });
    await notifyTabBanner(tabId, data);
    return data;
  } catch {
    return null;
  }
}

async function notifyTabBanner(tabId, result) {
  if (!tabId || !result) return;
  try {
    await chrome.tabs.sendMessage(tabId, {
      type: "DR_SHIELD_PREFLIGHT",
      payload: result,
    });
  } catch {
    // Tab may not have content script ready yet
  }
}

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.status === "loading" && tab?.url) {
    runPreflightForTab(tabId, tab.url);
  }
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg?.type === "DR_RECHECK_ACTIVE") {
    chrome.tabs.query({ active: true, currentWindow: true }, async (tabs) => {
      const active = tabs?.[0];
      if (!active?.url) {
        sendResponse({ ok: false });
        return;
      }
      const data = await runPreflightForTab(active.id, active.url);
      sendResponse({ ok: Boolean(data), data });
    });
    return true;
  }
});
