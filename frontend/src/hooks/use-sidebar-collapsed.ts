"use client";

import { useCallback, useSyncExternalStore } from "react";

/**
 * Desktop sidebar expanded/collapsed preference, kept in localStorage only (frontend-only).
 * Mobile drawer state is NOT stored here; it is independent local state in the layout.
 */
const STORAGE_KEY = "dr_sidebar_collapsed";
const CHANGE_EVENT = "dr-sidebar-collapsed-change";

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function subscribe(onChange: () => void) {
  const onStorage = (e: StorageEvent) => {
    if (e.key === STORAGE_KEY) onChange();
  };
  window.addEventListener("storage", onStorage); // other tabs
  window.addEventListener(CHANGE_EVENT, onChange); // this tab
  return () => {
    window.removeEventListener("storage", onStorage);
    window.removeEventListener(CHANGE_EVENT, onChange);
  };
}

// Server render and hydration always start expanded (the default).
const getServerSnapshot = () => false;

export function useSidebarCollapsed() {
  const collapsed = useSyncExternalStore(subscribe, readCollapsed, getServerSnapshot);

  const setCollapsed = useCallback((next: boolean) => {
    try {
      window.localStorage.setItem(STORAGE_KEY, next ? "1" : "0");
    } catch {
      // Storage unavailable (e.g. privacy mode): the preference just won't persist.
    }
    window.dispatchEvent(new Event(CHANGE_EVENT));
  }, []);

  const toggle = useCallback(() => setCollapsed(!readCollapsed()), [setCollapsed]);

  return { collapsed, setCollapsed, toggle };
}
