(() => {
  const BANNER_ID = "dr-rakshak-guard-banner";

  function removeBanner() {
    const existing = document.getElementById(BANNER_ID);
    if (existing) existing.remove();
  }

  function renderWarningBanner(data) {
    if (!data || !data.should_warn_in_advance) {
      removeBanner();
      return;
    }

    removeBanner();
    const banner = document.createElement("div");
    banner.id = BANNER_ID;
    const isCritical = !data.is_safe || data.safety_verdict === "DANGEROUS_PHISHING";

    Object.assign(banner.style, {
      position: "fixed",
      top: "12px",
      right: "12px",
      zIndex: "2147483647",
      maxWidth: "380px",
      padding: "14px 16px",
      borderRadius: "12px",
      fontFamily: "system-ui, -apple-system, sans-serif",
      fontSize: "13px",
      lineHeight: "1.45",
      color: "#f8fafc",
      background: isCritical ? "#7f1d1d" : "#78350f",
      border: isCritical ? "1px solid #f87171" : "1px solid #fbbf24",
      boxShadow: "0 12px 30px rgba(0,0,0,0.45)",
    });

    const title = document.createElement("div");
    title.style.fontWeight = "700";
    title.style.marginBottom = "4px";
    title.textContent = isCritical
      ? `Digital Rakshak Security Warning (${data.safety_verdict})`
      : `Digital Rakshak Data Tracking Warning (${data.tracker_count} tracker(s))`;

    const details = document.createElement("div");
    details.style.fontSize = "12px";
    details.style.opacity = "0.95";
    const warningLine =
      Array.isArray(data.advance_warnings) && data.advance_warnings[0]
        ? data.advance_warnings[0]
        : `Privacy Score: ${data.privacy_score}/100`;
    details.textContent = `${data.domain}: ${warningLine}`;

    const actions = document.createElement("div");
    actions.style.marginTop = "8px";
    actions.style.display = "flex";
    actions.style.justifyContent = "space-between";
    actions.style.alignItems = "center";

    const scoreBadge = document.createElement("span");
    scoreBadge.style.fontSize = "11px";
    scoreBadge.style.fontWeight = "600";
    scoreBadge.textContent = `Privacy Score: ${data.privacy_score}/100`;

    const dismissBtn = document.createElement("button");
    dismissBtn.textContent = "Dismiss";
    Object.assign(dismissBtn.style, {
      background: "rgba(255,255,255,0.16)",
      color: "#fff",
      border: "none",
      borderRadius: "6px",
      padding: "4px 10px",
      fontSize: "11px",
      cursor: "pointer",
      fontWeight: "600",
    });
    dismissBtn.onclick = removeBanner;

    actions.appendChild(scoreBadge);
    actions.appendChild(dismissBtn);
    banner.appendChild(title);
    banner.appendChild(details);
    banner.appendChild(actions);

    if (document.body) {
      document.body.appendChild(banner);
    }
  }

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg?.type === "DR_SHIELD_PREFLIGHT") {
      renderWarningBanner(msg.payload);
    }
  });
})();
