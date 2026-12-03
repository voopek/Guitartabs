import { useEffect, useRef, useCallback } from 'react';

const LS_KEY = 'guitar_tabs_draft_v1';

/**
 * Автосохранение табов в localStorage.
 * Загружает черновик при монтировании, если есть.
 */
export function useTabPersistence() {
  const timerRef = useRef(null);

  const saveDraft = useCallback((payload) => {
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => {
      try {
        localStorage.setItem(LS_KEY, JSON.stringify({
          ...payload,
          _savedAt: Date.now(),
        }));
      } catch (e) {
        console.warn('localStorage save failed:', e);
      }
    }, 500); // debounce 500ms
  }, []);

  const loadDraft = useCallback(() => {
    try {
      const raw = localStorage.getItem(LS_KEY);
      if (!raw) return null;
      return JSON.parse(raw);
    } catch {
      return null;
    }
  }, []);

  const clearDraft = useCallback(() => {
    localStorage.removeItem(LS_KEY);
  }, []);

  useEffect(() => () => {
    if (timerRef.current) clearTimeout(timerRef.current);
  }, []);

  return { saveDraft, loadDraft, clearDraft };
}