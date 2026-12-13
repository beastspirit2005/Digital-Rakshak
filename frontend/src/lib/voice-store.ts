import { create } from "zustand";
import type {
  VoiceActionSummary,
  VoiceProfileInfo,
  VoiceSessionResponse,
  VoiceTurnResponse,
} from "@/types/voice";

export type VoiceLang = "en" | "hi" | "hi-Latn";
export type AssistantDockTab = "drvis" | "help";

interface VoiceStoreState {
  isHydrated: boolean;
  ownerUserId: string | null;
  drawerOpen: boolean;
  activeTab: AssistantDockTab;
  profile: VoiceProfileInfo | null;
  session: VoiceSessionResponse | null;
  language: VoiceLang;
  speakResponses: boolean;
  autoNavigate: boolean;
  turns: VoiceTurnResponse[];
  pendingAction: VoiceActionSummary | null;

  syncOwner: (userId: string | null) => void;
  hydrate: (userId?: string | null) => void;
  setDrawerOpen: (open: boolean) => void;
  toggleDrawer: () => void;
  setActiveTab: (tab: AssistantDockTab) => void;
  setProfile: (profile: VoiceProfileInfo | null) => void;
  setSession: (session: VoiceSessionResponse | null) => void;
  setLanguage: (lang: VoiceLang) => void;
  setSpeakResponses: (speak: boolean) => void;
  setAutoNavigate: (auto: boolean) => void;
  appendTurn: (turn: VoiceTurnResponse) => void;
  replaceTurns: (session: VoiceSessionResponse | null, turns: VoiceTurnResponse[]) => void;
  setPendingAction: (action: VoiceActionSummary | null) => void;
  resetSession: () => void;
}

const LEGACY_STORAGE_KEY = "dr_vis_dock_state_v1";
const STORAGE_KEY_PREFIX = "dr_vis_dock_state_v2_";

function storageKeyFor(userId: string | null): string | null {
  return userId ? `${STORAGE_KEY_PREFIX}${userId}` : null;
}

function purgeLegacyStorage() {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.removeItem(LEGACY_STORAGE_KEY);
  } catch {
    // Ignore storage access errors
  }
}

export function clearAllVoiceSessionStorage() {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.removeItem(LEGACY_STORAGE_KEY);
    const toRemove: string[] = [];
    for (let i = 0; i < sessionStorage.length; i += 1) {
      const k = sessionStorage.key(i);
      if (k && k.startsWith(STORAGE_KEY_PREFIX)) {
        toRemove.push(k);
      }
    }
    toRemove.forEach((k) => sessionStorage.removeItem(k));
  } catch {
    // Ignore storage access errors
  }
}

function savePersisted(state: VoiceStoreState) {
  if (typeof window === "undefined") return;
  const key = storageKeyFor(state.ownerUserId);
  if (!key) return;
  try {
    sessionStorage.setItem(
      key,
      JSON.stringify({
        ownerUserId: state.ownerUserId,
        session: state.session,
        turns: state.turns.slice(-25),
        language: state.language,
        speakResponses: state.speakResponses,
        autoNavigate: state.autoNavigate,
        pendingAction: state.pendingAction,
      })
    );
  } catch {
    // Ignore storage quota limits
  }
}

function loadPersistedForUser(userId: string) {
  purgeLegacyStorage();
  const key = storageKeyFor(userId);
  if (typeof window === "undefined" || !key) {
    return null;
  }
  try {
    const raw = sessionStorage.getItem(key);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || parsed.ownerUserId !== userId) {
      sessionStorage.removeItem(key);
      return null;
    }
    const storedSess: VoiceSessionResponse | null = parsed.session || null;
    if (storedSess?.user_id && storedSess.user_id !== userId) {
      sessionStorage.removeItem(key);
      return null;
    }
    return {
      session: storedSess,
      turns: Array.isArray(parsed.turns) ? (parsed.turns as VoiceTurnResponse[]) : [],
      language:
        parsed.language === "hi" || parsed.language === "hi-Latn"
          ? (parsed.language as VoiceLang)
          : ("en" as VoiceLang),
      speakResponses: Boolean(parsed.speakResponses),
      autoNavigate: parsed.autoNavigate !== undefined ? Boolean(parsed.autoNavigate) : true,
      pendingAction: (parsed.pendingAction as VoiceActionSummary | null) || null,
    };
  } catch {
    try {
      sessionStorage.removeItem(key);
    } catch {
      // Ignore cleanup errors
    }
    return null;
  }
}

export const useVoiceStore = create<VoiceStoreState>((set, get) => ({
  isHydrated: false,
  ownerUserId: null,
  drawerOpen: false,
  activeTab: "drvis",
  profile: null,
  session: null,
  language: "en",
  speakResponses: false,
  autoNavigate: true,
  turns: [],
  pendingAction: null,

  syncOwner: (userId) => {
    purgeLegacyStorage();
    const cur = get();
    if (!userId) {
      set({
        isHydrated: true,
        ownerUserId: null,
        profile: null,
        session: null,
        turns: [],
        pendingAction: null,
      });
      return;
    }
    if (cur.isHydrated && cur.ownerUserId === userId) {
      return;
    }
    const persisted = loadPersistedForUser(userId);
    set({
      isHydrated: true,
      ownerUserId: userId,
      profile: null,
      session: persisted?.session ?? null,
      turns: persisted?.turns ?? [],
      language: persisted?.language ?? "en",
      speakResponses: persisted?.speakResponses ?? false,
      autoNavigate: persisted?.autoNavigate ?? true,
      pendingAction: persisted?.pendingAction ?? null,
    });
  },

  hydrate: (userId) => {
    if (typeof window === "undefined") return;
    if (userId !== undefined) {
      get().syncOwner(userId);
      return;
    }
    purgeLegacyStorage();
    if (!get().isHydrated) {
      set({ isHydrated: true });
    }
  },

  setDrawerOpen: (drawerOpen) => set({ drawerOpen }),
  toggleDrawer: () => set((s) => ({ drawerOpen: !s.drawerOpen })),
  setActiveTab: (activeTab) => set({ activeTab }),
  setProfile: (profile) => set({ profile }),
  setSession: (session) => {
    set({ session });
    savePersisted(get());
  },
  setLanguage: (language) => {
    set({ language });
    savePersisted(get());
  },
  setSpeakResponses: (speakResponses) => {
    set({ speakResponses });
    savePersisted(get());
  },
  setAutoNavigate: (autoNavigate) => {
    set({ autoNavigate });
    savePersisted(get());
  },
  appendTurn: (turn) => {
    set((s) => ({ turns: [...s.turns, turn] }));
    savePersisted(get());
  },
  replaceTurns: (session, turns) => {
    set({ session, turns, pendingAction: null });
    savePersisted(get());
  },
  setPendingAction: (pendingAction) => {
    set({ pendingAction });
    savePersisted(get());
  },
  resetSession: () => {
    set({ session: null, turns: [], pendingAction: null });
    savePersisted(get());
  },
}));
