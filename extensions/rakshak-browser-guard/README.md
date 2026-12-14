# Digital Rakshak Browser Guard (Manifest V3)

Lightweight companion extension for Digital Rakshak Pro subscribers providing advance website safety verdicts and third-party data-tracker warnings before interacting with external sites.

## Privacy Design
- Sends **origin/hostname only** (never URL query params, paths, cookies, or form fields) to `/api/v1/pro-shield/preflight-check`.
- Authenticates with a revocable, read-only Companion Token (`X-Rakshak-Shield-Token`) generated inside `/personal`.

## Install Locally (Unpacked)
1. Open Chrome or Edge -> `chrome://extensions` (or `edge://extensions`).
2. Enable **Developer mode**.
3. Click **Load unpacked** and select `extensions/rakshak-browser-guard`.
4. Open Digital Rakshak `/personal` -> **Live Website & Tracker Shield** -> generate a **Browser Guard Token** and paste it in the extension popup.
