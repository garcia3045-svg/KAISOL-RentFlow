export type Account = {
  username: string;
  organization: string;
  role: 'admin' | 'accountant' | 'approver' | 'viewer' | 'support';
};

export const roles: Record<Account['role'], string> = {
  admin: '管理者', accountant: '経理担当', approver: '承認担当', viewer: '閲覧専用', support: 'CS担当',
};

export async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const headers = new Headers(options?.headers);
  if (options?.method === 'POST') headers.set('X-RentFlow-Request', '1');
  const response = await fetch(url, { ...options, headers });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === 'string' ? body.detail : '入力内容または通信状態を確認してください。');
  }
  return response.json();
}

export function post<T>(url: string, body: object = {}) {
  return request<T>(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
}
