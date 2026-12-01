export const views = ['home', 'ledger', 'late', 'collect', 'owner', 'legal-home', 'legal-cases', 'legal', 'legal-review',
  'unknown', 'imports', 'audit', 'aoba-report', 'settings', 'legal-settings'] as const;
export type Tab = typeof views[number];
export type WorkspaceRoute = { tab: Tab; month?: string; filter?: string; id?: number };
export const isLegal = (tab: Tab) => tab.startsWith('legal');
const storageKey = 'rentflow.workspace';

export function readRoute(accountKey: string): WorkspaceRoute {
  const params = new URLSearchParams(location.search);
  const saved = localStorage.getItem(storageKey + '.' + accountKey);
  const value = params.get('view') ?? (saved === 'legal' ? 'legal-home' : 'home');
  const tab = views.find(item => item === value) ?? 'home';
  const month = params.get('month');
  const id = Number(params.get('case'));
  return { tab, month: month && /^\d{4}-\d{2}$/.test(month) ? month : undefined,
    filter: params.get('filter') ?? undefined, id: Number.isSafeInteger(id) && id > 0 ? id : undefined };
}

export const routePosition = () => Number(history.state?.rentflowPosition ?? 0);

export function writeRoute(route: WorkspaceRoute, accountKey: string, replace = false) {
  const params = new URLSearchParams({ view: route.tab });
  if (route.month) params.set('month', route.month);
  if (route.filter) params.set('filter', route.filter);
  if (route.id) params.set('case', String(route.id));
  localStorage.setItem(storageKey + '.' + accountKey, isLegal(route.tab) ? 'legal' : 'rent');
  const url = '?' + params.toString();
  const position = routePosition();
  if (replace) history.replaceState({ rentflowPosition: position }, '', url);
  else if (url !== location.search) history.pushState({ rentflowPosition: position + 1 }, '', url);
}
