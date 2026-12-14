const DEFAULT_API = "https://rakshak-backend.vercel.app/api/v1";

function renderStatus(data) {
  const statusEl = document.getElementById("site-status");
  const metaEl = document.getElementById("site-meta");
  if (!data) {
    statusEl.textContent = "Ready to inspect";
    metaEl.textContent = "Visit any http/https site to receive advance safety & tracker checks.";
    return;
  }

  statusEl.textContent = `${data.domain} — ${data.safety_verdict}`;
  statusEl.style.color = !data.is_safe ? "#f87171" : data.tracker_count > 0 ? "#fbbf24" : "#34d399";
  const trackers = Array.isArray(data.top_trackers) && data.top_trackers.length
    ? `Trackers: ${data.top_trackers.join(", ")}`
    : "No major trackers detected.";
  metaEl.textContent = `Privacy Score: ${data.privacy_score}/100 | ${trackers}`;
}

document.addEventListener("DOMContentLoaded", async () => {
  const stored = await chrome.storage.local.get(["shieldToken", "apiBase", "lastResult"]);
  if (stored.shieldToken) document.getElementById("token-input").value = stored.shieldToken;
  document.getElementById("api-input").value = stored.apiBase || DEFAULT_API;
  renderStatus(stored.lastResult);

  document.getElementById("save-btn").addEventListener("click", async () => {
    const shieldToken = document.getElementById("token-input").value.trim();
    const apiBase = document.getElementById("api-input").value.trim() || DEFAULT_API;
    await chrome.storage.local.set({ shieldToken, apiBase });
    chrome.runtime.sendMessage({ type: "DR_RECHECK_ACTIVE" }, (resp) => {
      if (resp?.data) renderStatus(resp.data);
    });
  });

  document.getElementById("recheck-btn").addEventListener("click", () => {
    chrome.runtime.sendMessage({ type: "DR_RECHECK_ACTIVE" }, (resp) => {
      if (resp?.data) renderStatus(resp.data);
    });
  });
});
