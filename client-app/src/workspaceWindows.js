export const MAX_WORK_WINDOWS = 8;

export function workLocation(to, basename = '/') {
  const source = typeof to === 'string' ? to : `${to?.pathname || '/'}${to?.search || ''}${to?.hash || ''}`;
  if (!source.startsWith('/') || source.startsWith('//') || /[\u0000-\u001f\\]/.test(source)) throw Error('Netinkama darbo lango nuoroda.');
  const url = new URL(source, 'https://workspace.invalid');
  let pathname = url.pathname;
  const base = basename.replace(/\/$/, '');
  if (base && (pathname === base || pathname.startsWith(base + '/'))) pathname = pathname.slice(base.length) || '/';
  return { pathname, search: url.search, hash: url.hash, state: typeof to === 'object' ? to.state ?? null : null };
}

export function workIdentity(location) {
  if (/^\/(?:drafts|records|orders|projects)\/\d+\/?$/.test(location.pathname)) return location.pathname.replace(/\/$/, '');
  const search = new URLSearchParams(location.search); search.delete('review'); search.sort();
  return location.pathname + (search.size ? '?' + search.toString() : '');
}
export const workHref = location => location.pathname + location.search + location.hash;
export const emptyWorkWindows = () => ({ windows: [], activeId: null, sequence: 0, recent: [], error: '' });

export function openWorkWindow(state, location, { sourceId = null, replace = false, activate = true } = {}) {
  if (location.pathname === '/' || location.pathname === '/login') return { ...state, activeId: activate ? null : state.activeId, error: '' };
  const identity = workIdentity(location);
  const same = state.windows.find(window => window.identity === identity);
  const source = state.windows.find(window => window.id === sourceId);
  // A filter/search change belongs to its existing view, preserving its key.
  const update = !same && source && (replace || source.location.pathname === location.pathname) ? source : null;
  if (same || update) {
    const current = same || update;
    const windows = state.windows.map(window => window.id === current.id
      ? { ...window, ...(update || replace ? { location, identity } : {}) } : window);
    return { ...state, windows, activeId: activate ? current.id : state.activeId, recent: activate ? [...state.recent.filter(id => id !== current.id), current.id] : state.recent, error: '' };
  }
  if (state.windows.length >= MAX_WORK_WINDOWS) return { ...state, error: 'Atverti 8 darbo langai. Uždarykite pasirinktą langą prieš atverdami kitą; dabartinis darbas išsaugotas lange.' };
  const id = 'work-' + (state.sequence + 1);
  return { windows: [...state.windows, { id, identity, location: { ...location, key: id } }], activeId: activate ? id : state.activeId,
    sequence: state.sequence + 1, recent: activate ? [...state.recent, id] : [id, ...state.recent], error: '' };
}

export function closeWorkWindow(state, id) {
  if (!state.windows.some(window => window.id === id)) return state;
  const windows = state.windows.filter(window => window.id !== id), recent = state.recent.filter(item => item !== id);
  return { ...state, windows, recent, activeId: state.activeId === id ? recent.at(-1) || null : state.activeId, error: '' };
}

export function workOwner(me) {
  return `${me?.id ?? ''}:${me?.client_id ?? ''}:${me?.role_name ?? ''}`;
}
