import { createContext, useContext, useEffect, useMemo, useRef } from 'react';

const standaloneRoot = { current: null };
const standalone = { id: null, active: true, rootRef: standaloneRoot, registerGuard: null, openWindow: null, closeWindow: null };
export const WorkWindowContext = createContext(standalone);
export function useWorkWindow() { return useContext(WorkWindowContext); }
export function useWorkWindowActive() { return useWorkWindow().active; }

// Every editor owns its guard; a read-only fetch is not a mutating operation.
// The optional returned marker scopes the fallback input tracker to other forms.
export function useWorkWindowGuard({ dirty = false, busy = false, pending = false, label = '' } = {}) {
  const { id, registerGuard } = useWorkWindow();
  const token = useRef(Symbol('work-window-editor'));
  useEffect(() => {
    if (!id || !registerGuard) return;
    registerGuard(token.current, { dirty: !!dirty, busy: !!busy, pending: !!pending, label });
    return () => registerGuard(token.current, null);
  }, [id, registerGuard, dirty, busy, pending, label]);
  return useMemo(() => id ? { 'data-workspace-managed': 'true' } : {}, [id]);
}
