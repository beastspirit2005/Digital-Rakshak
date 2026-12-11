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
  drawerOpen: boolean;
  activeTab: AssistantDockTab;
  profile: VoiceProfileInfo | null;
  session: VoiceSessionResponse | null;
  language: VoiceLang;
  speakResponses: boolean;
  autoNavigate: boolean;
  turns: VoiceTurnResponse[];
  pendingAction: VoiceActionSummary | null;

  hydrate: () => void;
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

const STORAGE_KEY = "dr_vis_dock_state_v1";

function savePersisted(state: VoiceStoreState) {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({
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

export const useVoiceStore = create<VoiceStoreState>((set, get) => ({
  isHydrated: false,
  drawerOpen: false,
  activeTab: "drvis",
  profile: null,
  session: null,
  language: "en",
  speakResponses: false,
  autoNavigate: true,
  turns: [],
  pendingAction: null,

  hydrate: () => {
    if (typeof window === "undefined" || get().isHydrated) return;
    try {
      const raw = sessionStorage.getItem(STORAGE_KEY);
      if (!raw) {
        set({ isHydrated: true });
        return;
      }
      const parsed = JSON.parse(raw);
      set({
        isHydrated: true,
        session: parsed.session || null,
        turns: Array.isArray(parsed.turns) ? parsed.turns : [],
        language: parsed.language === "hi" || parsed.language === "hi-Latn" ? parsed.language : "en",
        speakResponses: Boolean(parsed.speakResponses),
        autoNavigate: parsed.autoNavigate !== undefined ? Boolean(parsed.autoNavigate) : true,
        pendingAction: parsed.pendingAction || null,
      });
    } catch {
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
