export interface PageGuideTerm {
  term: string;
  meaning: string;
}

export interface PageGuideEntry {
  title: string;
  summary: string;
  steps: string[];
  terms?: PageGuideTerm[];
  defaultExpanded?: boolean;
}

export const PAGE_GUIDES: Record<string, PageGuideEntry> = {
  "/citizen": {
    title: "My Cyber Reports",
    summary: "Track your submitted cyber fraud complaints, inspect live progress, and view nearby cyber cell help.",
    steps: [
      "Review status badges and investigator updates on each of your submitted complaints.",
      "Click a case to open timeline activity, chat safely with assigned officers, or upload extra proof.",
      "Use 'Report cyber fraud' anytime if you need to register a new incident.",
    ],
  },
  "/report": {
    title: "Report Cyber Fraud",
    summary: "File a new cyber fraud complaint with transaction IDs, URLs, and screenshots—evidence is tamper-hashed automatically.",
    steps: [
      "Choose the scam category and describe what happened (including phone numbers, UPI VPAs, or links).",
      "Attach unedited payment screenshots, bank alerts, or PDFs for SHA-256 verification.",
      "Submit to receive a tracked Case ID and immediate 1930 helpline next steps.",
    ],
    terms: [
      { term: "SHA-256 Hash", meaning: "A unique digital fingerprint locking evidence integrity on upload." },
      { term: "UTR Number", meaning: "12-digit bank/UPI transaction reference needed to trace funds." },
    ],
  },
  "/prevention": {
    title: "Scam Prevention Hub",
    summary: "Scan suspicious links, phone numbers, UPI IDs, and messages for fraud indicators before clicking or paying.",
    steps: [
      "Paste a suspicious URL, SMS text, phone handle, or QR/UPI detail into the scanner.",
      "Wait for the automated threat rating and breakdown of red flags.",
      "If flagged high risk, avoid transacting and file a complaint directly.",
    ],
  },
  "/personal": {
    title: "Personal Pro Shield",
    summary: "Manage personal protection plans, active subscription status, and GST tax invoice downloads.",
    steps: [
      "Review active protection coverage and Pro priority support eligibility.",
      "Upgrade or renew protection via Razorpay checkout if desired.",
      "Download official A4 GST invoices for your billing records.",
    ],
  },
  "/help": {
    title: "Cyber Safety Helpdesk",
    summary: "Ask general cyber safety questions, get instant guidance on urgent 1930 steps, and locate official support.",
    steps: [
      "Ask a question in plain language about cyber scams, freezing accounts, or reporting steps.",
      "Review recommended emergency actions (such as calling 1930 within the golden hour).",
      "Switch to DR-VIS Voice Assistant if you want guided voice commands or route navigation.",
    ],
  },
  "/account": {
    title: "My Account & Privacy",
    summary: "View your verified identity profile, institutional role, duty/branch details, and security preferences.",
    steps: [
      "Verify your registered email, account approval status, and assigned role scope.",
      "Update permitted profile or station/branch metadata if applicable.",
      "Use Sign Out when leaving shared terminals.",
    ],
  },
  "/voice": {
    title: "DR-VIS Voice Intelligence",
    summary: "Speak or type in English, Hindi, or Hinglish to query cases, inspect platform health, or jump cleanly to allowed pages.",
    steps: [
      "Pick your language and click any quick prompt pill—or tap Speak to record voice audio via microphone.",
      "Review the AI assistant's PII-masked response and click any permitted route navigation button shown.",
      "Sensitive actions (like complaint drafts or bank freezes) always wait for your explicit Confirm button click.",
    ],
    terms: [
      { term: "Spoken PII Masking", meaning: "Sensitive IDs/account numbers are hidden before voice playback." },
      { term: "Explicit Confirm", meaning: "Voice commands never auto-execute critical actions without UI approval." },
    ],
  },
  "/copilot": {
    title: "AI Investigation Co-Pilot",
    summary: "Record or paste witness interviews and dictate complaints—the AI transcribes speech, extracts scam entities, and stages a draft.",
    steps: [
      "Tap the microphone button to record an interview, or type directly into the Transcript box.",
      "Click Analyze so the AI pulls out phones, bank accounts, and scam classification.",
      "Review and edit the draft before submitting, or use the Voice Assistant panel at the bottom.",
    ],
  },
  "/police": {
    title: "Police Command Overview",
    summary: "Quick law-enforcement overview showing incoming cases, urgent victim alerts, and investigator shortcuts.",
    steps: [
      "Check priority case queues requiring immediate investigator assignment.",
      "Open Victims Proximity Radar to spot active local fraud clusters.",
      "Jump to Investigation Workbench to inspect full digital evidence vaults.",
    ],
  },
  "/police/victims-map": {
    title: "Victims Proximity Radar",
    summary: "Map active fraud reports near your station jurisdiction to coordinate rapid local response and pattern triage.",
    steps: [
      "Sync your radar viewport to inspect recent case pins by urgency and loss amount.",
      "Click a cluster or case marker to preview scam type and victim assistance needs.",
      "Open linked cases inside Investigation Workbench for follow-up action.",
    ],
  },
  "/workbench": {
    title: "Investigation Workbench",
    summary: "Primary investigator workspace to triage assigned cybercrime dockets, SLA nudges, and active AI case runs.",
    steps: [
      "Check urgent Admin SLA banners or high-priority dockets at the top.",
      "Click any case to open its full Case Workspace with evidence vault and audit trail.",
      "Launch DR-IO Orchestrator to run automated multi-swarm case analysis.",
    ],
  },
  "/workbench/orchestrator": {
    title: "DR-IO Multi-Swarm Orchestrator",
    summary: "Automatically pick the best AI teams for a cybercrime case, run policy-checked investigations, and separate facts from leads.",
    steps: [
      "Select an authorized case docket and cost ceiling, then click 'Run DR-IO Investigation'.",
      "Inspect dispatched tasks and compare Verified Evidence vs Analytical Inference vs Unverified Leads.",
      "Record your Human Investigator Review decision (Approve, Needs Info, or Reject) at the bottom.",
    ],
    terms: [
      { term: "Policy Validation", meaning: "Deterministic rules ensure no AI agent accesses restricted data." },
      { term: "Epistemic Split", meaning: "Separates proven evidence from AI guesses and unverified tips." },
    ],
    defaultExpanded: true,
  },
  "/workbench/reports": {
    title: "Case Register & Dockets",
    summary: "Browse, filter, and search cybercrime dockets assigned to you or eligible for police intake.",
    steps: [
      "Filter by case status, priority level, or search by case number/entity.",
      "Trigger OSINT indicator checks or open individual Case Workspaces.",
      "Export or prepare court-ready investigation notes.",
    ],
  },
  "/workbench/map": {
    title: "Spatial Crime Map",
    summary: "Visualize geographic scam hotspots, regional clusters, and syndicate concentration across jurisdictions.",
    steps: [
      "Explore city and district heat clusters to spot coordinated fraud hubs.",
      "Click hotspots to compare incident counts and dominant scam categories.",
      "Coordinate inter-station intelligence via Investigator Connect.",
    ],
  },
  "/workbench/graph": {
    title: "Suspect Graph Explorer",
    summary: "Trace shared phone numbers, UPI handles, bank accounts, and mule links across multiple cybercrime cases.",
    steps: [
      "Search or select a case/entity node to visualize connected accounts and indicators.",
      "Inspect multi-hop relationships to uncover repeat fraud rings.",
      "Treat graph connections as investigative leads—confirm via verified financial evidence.",
    ],
  },
  "/workbench/counterfeit": {
    title: "Counterfeit & APK Hub",
    summary: "Run multi-spectral AI vision scans on fake screenshots, malicious Android APKs, and brand-impersonation assets.",
    steps: [
      "Upload a suspicious app screenshot, QR template, or counterfeit document.",
      "Review OCR text matches, logo spoofing scores, and phishing template matches.",
      "Attach validated forensic outputs directly to linked cases.",
    ],
  },
  "/workbench/workspace": {
    title: "Case Investigation Workspace",
    summary: "Deep case dossier with SHA-256 evidence chain-of-custody, syndicate graphs, bank freeze escalation, and audit history.",
    steps: [
      "Switch across tabs (Evidence Vault, Syndicate Graph, RAIC Consensus, Bank Escalation, Audit Ledger).",
      "Verify integrity hashes on uploaded digital evidence before taking action.",
      "Click 'Run DR-IO Orchestrator' at top-right to dispatch automated specialist swarms on this case.",
    ],
  },
  "/banker": {
    title: "Bank Nodal Operations Desk",
    summary: "Review statutory lien/freeze directives from law enforcement and act quickly to hold suspected fraudulent funds.",
    steps: [
      "Inspect incoming takedown or lien requests with supporting case references.",
      "Verify UTR/account identifiers against core banking transaction records.",
      "Approve or document institutional lien actions under RBI/BNSS audit controls.",
    ],
  },
  "/banker/transactions": {
    title: "Transaction Fraud Intelligence",
    summary: "Monitor flagged UPI/IMPS/NEFT flows in real time, score velocity anomalies, and inspect webhook integration.",
    steps: [
      "Monitor suspicious payment rails and adaptive risk scores as alerts arrive.",
      "Click any transaction row to inspect sender/beneficiary account hops and lien status.",
      "Use the Bank & UPI Switch integration guide to verify webhook signatures.",
    ],
  },
  "/banker/transactions/": {
    title: "Transaction Forensic Detail",
    summary: "Inspect full payment hop metadata, lien amounts, verification flags, and linked cybercrime directives for one transaction.",
    steps: [
      "Check remitter and beneficiary masked account details alongside risk rationale.",
      "Review amount under lien vs amount frozen before applying further action.",
      "Record compliant institutional decisions cleanly into the audit trail.",
    ],
  },
  "/business": {
    title: "Enterprise B2B Portal",
    summary: "Provision machine API keys and monitor institutional webhook traffic for bank switches, fintechs, and enterprise partners.",
    steps: [
      "Generate or rotate scoped API keys cleanly for partner backend services.",
      "Review API request metrics and configure risk alert thresholds.",
      "Keep secret keys stored securely in environment variables—never expose them in browsers.",
    ],
  },
  "/admin": {
    title: "User Administration",
    summary: "Search platform accounts, check active status, approve verified official users, and review account registrations.",
    steps: [
      "Filter users by email, name, or institutional role.",
      "Verify credentials before clicking Approve on pending official registrations.",
      "Visit Official KYC Approvals for full badge and jurisdiction document checks.",
    ],
  },
  "/admin/command-center": {
    title: "Tactical Command Center",
    summary: "National overview of active cybercrime campaigns, regional syndicate pressure, and live AI pipeline latency.",
    steps: [
      "Inspect KPI counters for active cases, executed takedowns, and tracked syndicates.",
      "Select regional city markers to drill down into active fraud hubs.",
      "Use the live RAIC execution monitor to watch active agent decisions.",
    ],
  },
  "/admin/approvals": {
    title: "Official KYC Approvals",
    summary: "Review ID cards, station codes, and branch credentials submitted by Police and Bank officers awaiting platform access.",
    steps: [
      "Inspect each applicant's official badge, email domain, and jurisdiction details.",
      "Approve genuine officers or reject incomplete/unverified submissions with clear reason notes.",
      "All approval decisions are recorded permanently in the security audit trail.",
    ],
  },
  "/admin/users": {
    title: "User Directory",
    summary: "Manage active user accounts, role assignments, suspension states, and institutional access controls.",
    steps: [
      "Search accounts across Citizens, Investigators, Bankers, and Admins.",
      "Review account lockouts or role flags before making administrative updates.",
      "Confirm changes carefully—you cannot delete your own active admin session.",
    ],
  },
  "/admin/reports": {
    title: "Registered Reports",
    summary: "Global register of all citizen and institutional fraud reports filed across the platform.",
    steps: [
      "Search by case number, scam category, city, or reporting status.",
      "Identify stalled or unassigned reports needing attention.",
      "Nudge investigators via Universal Case Tracker if an SLA threshold is nearing.",
    ],
  },
  "/admin/tracker": {
    title: "Universal Case Tracker",
    summary: "Monitor investigation turnaround times, spot overdue SLA dockets, and send priority nudges to assigned officers.",
    steps: [
      "Watch cases sorted by priority and elapsed turnaround time.",
      "Filter unassigned or overdue incidents requiring administrative intervention.",
      "Trigger a priority inquiry nudge to alert the assigned officer immediately.",
    ],
  },
  "/admin/disputes": {
    title: "Misconduct & Disputes",
    summary: "Investigate escalated user complaints, officer conduct flags, or contested case actions cleanly with immutable audit logs.",
    steps: [
      "Filter disputes by status (Open, Reviewing, Resolved) to prioritize active reviews.",
      "Click a dispute to inspect reporter statements, linked case context, and officer replies.",
      "Record binding resolution notes to close the case transparently.",
    ],
  },
  "/admin/intelligence": {
    title: "National Analytics",
    summary: "Explore platform-wide fraud trends, category distribution, recovery exposure, and multi-state operational metrics.",
    steps: [
      "Review trend charts to identify surging fraud vectors (UPI, phishing, mule rings).",
      "Compare regional resolution rates across stations and nodal banks.",
      "Use insights to adjust swarm priorities or public awareness advisories.",
    ],
  },
  "/admin/ai-health": {
    title: "AI Pipeline Health",
    summary: "Inspect active LLM and vision runtime latency, GPU/cloud inference status, drift indicators, and governance audit entries.",
    steps: [
      "Confirm inference providers (Groq cloud / local engines) show ONLINE health.",
      "Watch response latency and drift metrics for early signs of model degradation.",
      "Visit AI Upgrades (Evolution) to safely test and promote newer model generations.",
    ],
  },
  "/admin/investigator-connect": {
    title: "Investigator Connect & Triage",
    summary: "Route urgent ongoing-fraud intake alerts directly to available cyber-cell stations and officers.",
    steps: [
      "Filter by urgency and ongoing-fraud flag to catch active scams immediately.",
      "Inspect victim location, estimated loss, and submission metadata.",
      "Assign or escalate the triage case to the matching station officer.",
    ],
  },
  "/admin/victims-map": {
    title: "Nationwide Surveillance Map",
    summary: "Real-time geographic view of cybercrime incidents nationwide to spot cross-state campaigns early.",
    steps: [
      "Zoom into high-density hotspots to inspect regional scam clusters.",
      "Check cross-border mule hubs connecting reports across different states.",
      "Coordinate inter-jurisdiction actions through Command Center.",
    ],
  },
  "/admin/settings": {
    title: "Platform Settings",
    summary: "Configure global platform preferences, AI routing defaults, and operational feature toggles.",
    steps: [
      "Review current platform configuration flags and active defaults.",
      "Adjust settings carefully and save changes cleanly.",
      "Verify health status after toggling any operational flags.",
    ],
  },
  "/admin/support": {
    title: "Support Desk",
    summary: "Respond to live citizen and officer helpdesk tickets and review session diagnostic logs.",
    steps: [
      "Pick an open ticket from the left queue to inspect user messages and metadata.",
      "Draft and send clear support replies or escalate urgent technical findings.",
      "Mark tickets resolved once the user confirms their issue is closed.",
    ],
  },
  "/admin/guardian": {
    title: "Rakshak Guardian Control Plane",
    summary: "Independent safety supervisor monitoring platform health, incidents, pending human approvals, and L0 safety locks.",
    steps: [
      "Check the Platform Pulse banner and each Subsystem card for HEALTHY vs DEGRADED probes.",
      "Review pending human recovery approvals or open tamper-evident incidents.",
      "Open Swarm Supervision or Engines & Autonomy for detailed controls.",
    ],
    terms: [
      { term: "L0 Observe", meaning: "Safe read-only lock: Guardian monitors & alerts, never self-modifies live systems." },
      { term: "Hash-Chained", meaning: "Incident logs are cryptographically linked so edits cannot be hidden." },
    ],
  },
  "/admin/guardian/engines": {
    title: "Guardian Engines & Autonomy",
    summary: "Inspect all 10 Guardian supervisory engines and verify server-side L0–L3 autonomy restrictions.",
    steps: [
      "Check heartbeat timestamps and health reports across all supervisory engines.",
      "Review each engine's current autonomy policy (locked at L0 until certified).",
      "Inspect live probe configurations before requesting certification upgrades.",
    ],
  },
  "/admin/guardian/incidents": {
    title: "Guardian Incident Registry",
    summary: "Browse safety incidents raised by Guardian probes, sorted by P0–P4 severity and lifecycle status.",
    steps: [
      "Filter by severity (P0 Critical to P4 Low) or status to focus on active issues.",
      "Click any incident row to inspect its full SHA-256 event timeline.",
      "Resolving an incident requires a passing verification probe.",
    ],
  },
  "/admin/guardian/incidents/": {
    title: "Guardian Incident Detail",
    summary: "Inspect root-cause hypotheses, initial telemetry, and the tamper-evident hash chain for one Guardian incident.",
    steps: [
      "Review affected subsystems and telemetry captured when the alert fired.",
      "Walk the chronological HashChain timeline to confirm integrity.",
      "Transition incident status cleanly once verified healthy.",
    ],
  },
  "/admin/guardian/recovery": {
    title: "Recovery Governance Queue",
    summary: "Approve or reject proposed platform recovery plans—critical actions wait here for explicit human admin sign-off.",
    steps: [
      "Inspect each proposed recovery action, risk level, and target subsystem.",
      "Approve safe remediations (with audit notes) or reject unnecessary plans.",
      "Note: actions remain blocked whenever L0 Observe-Only certification lock is active.",
    ],
  },
  "/admin/guardian/swarms": {
    title: "Guardian Swarm Supervision",
    summary: "Watch multi-swarm health & circuit breakers, isolate faulty swarms, or manage failover & rollback under Guardian safety gates.",
    steps: [
      "Check each swarm's execution mode (ACTIVE, STANDBY, ISOLATED) and circuit breaker failure counter.",
      "Use Isolate to immediately stop work going to a misbehaving swarm without crashing the site.",
      "Note: automated Failover/Rollback remain gated while Guardian is in L0 Observe mode.",
    ],
    terms: [
      { term: "Circuit Breaker", meaning: "Auto-stops traffic to a failing team after repeated errors." },
      { term: "Isolated Mode", meaning: "Temporarily pauses a swarm during maintenance or security review." },
    ],
    defaultExpanded: true,
  },
  "/admin/swarms": {
    title: "Agent & Swarm Registry",
    summary: "View all 6 specialist AI investigation swarms and 12 reusable agents—synchronize defaults or toggle swarm modes.",
    steps: [
      "Click 'Bootstrap Canonical Catalog' if the database has no swarms listed yet.",
      "Review which specialist agents serve inside each domain swarm (UPI, Phishing, Mule, Forensics, Threat, Cross-Case).",
      "Switch a swarm between ACTIVE (taking work), STANDBY (backup ready), or ISOLATED (paused).",
    ],
    terms: [
      { term: "Canonical Catalog", meaning: "The standard built-in set of 6 teams and 12 reusable specialists." },
      { term: "Standby Mode", meaning: "Healthy backup version ready to take over if primary fails." },
    ],
    defaultExpanded: true,
  },
  "/admin/deception": {
    title: "DR-DAE Defensive Deception",
    summary: "Monitor fake decoy traps and canary tripwires that catch attackers probing restricted endpoints—safely isolated from real user data.",
    steps: [
      "Check Deception Incidents to review attackers who touched synthetic decoys or leaked canary tokens.",
      "Open Environments & Canaries to mint new canary traps, verify suspect tokens, or reset decoys.",
      "Treat Threat Indicators without canary confirmation as unverified leads until confirmed.",
    ],
    terms: [
      { term: "Canary Token", meaning: "A fake decoy credential or link that alerts admins if anyone tries to use it." },
      { term: "Deny-All Outbound", meaning: "Decoys cannot make outgoing network connections to real systems." },
    ],
    defaultExpanded: true,
  },
  "/admin/evolution": {
    title: "AI Agent Upgrades & Safety Testing",
    summary: "Test new AI agent versions safely on practice cases before going live—run accuracy tests, silent dry-runs, 10% trials, or undo anytime.",
    steps: [
      "Pick an AI specialist and a practice test pack, then create a new Draft version (it never affects live users yet).",
      "Click Run Accuracy Test, Silent Dry-Run, and Try on 10% Cases in order—each step checks safety & quality scores.",
      "Once checks pass and Guardian review is confirmed, click Make Live (100%)—or click Undo anytime to revert.",
    ],
    terms: [
      { term: "Silent Dry-Run (Shadow)", meaning: "Tests the new AI silently in the background without users seeing it." },
      { term: "10% Trial (Canary)", meaning: "Lets only 10% of cases use the new version to prove stability." },
      { term: "Proof-Backed (Grounding)", meaning: "Measures how well AI conclusions link back to verified evidence." },
      { term: "Undo (Rollback)", meaning: "Instantly restores the last known-good live AI version." },
    ],
    defaultExpanded: true,
  },
};

export function resolvePageGuide(pathname: string | null | undefined): PageGuideEntry | null {
  if (!pathname) return null;
  const clean = pathname.length > 1 ? pathname.replace(/\/+$/, "") : pathname;

  if (PAGE_GUIDES[clean]) {
    return PAGE_GUIDES[clean];
  }
  if (clean.startsWith("/workbench/workspace/")) {
    return PAGE_GUIDES["/workbench/workspace"];
  }
  if (clean.startsWith("/admin/guardian/incidents/")) {
    return PAGE_GUIDES["/admin/guardian/incidents/"];
  }
  if (clean.startsWith("/banker/transactions/")) {
    return PAGE_GUIDES["/banker/transactions/"];
  }
  return null;
}
