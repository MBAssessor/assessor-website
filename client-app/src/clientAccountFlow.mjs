export function accountPath(clientId) {
  if (!Number.isSafeInteger(clientId) || clientId < 1) throw new Error('CLIENT_ID_REQUIRED');
  return `/api/admin/clients/${clientId}/users`;
}

export function accountPermission(me) {
  return Boolean(me && me.role_name === 'admin');
}

export async function listClientAccounts(api, me, clientId) {
  if (!accountPermission(me)) throw new Error('ACCOUNT_PERMISSION_REQUIRED');
  const rows = await api(accountPath(clientId));
  if (!Array.isArray(rows) || rows.some(u => !Number.isSafeInteger(u.id) || u.id < 1 ||
    u.client_id !== clientId || typeof u.email !== 'string' || typeof u.role_name !== 'string' ||
    typeof u.is_active !== 'boolean')) throw new Error('ACCOUNT_RESPONSE_INVALID');
  return rows.map(({ id, client_id, email, role_name, is_active }) =>
    ({ id, client_id, email, role_name, is_active }));
}

// One explicit user submission, one fresh list, at most one POST. No retry.
export async function createClientAccount(api, me, clientId, emailInput, password) {
  const email = emailInput.trim().toLowerCase();
  if (email.length < 3 || email.length > 255 || !/^[^\s@]+@[^\s@]+$/.test(email) ||
    typeof password !== 'string' || password.length < 1 || password.length > 128) {
    return { kind: 'invalid' };
  }
  let rows;
  try { rows = await listClientAccounts(api, me, clientId); }
  catch { return { kind: 'list_failed' }; }
  const matches = rows.filter(u => u.email.trim().toLowerCase() === email);
  if (matches.length > 1) return { kind: 'conflict', rows };
  if (matches.length === 1) return { kind: 'existing', rows, user: matches[0] };
  try {
    const u = await api(accountPath(clientId), {
      method: 'POST', body: JSON.stringify({ email, password, is_active: true }),
    });
    if (!u || !Number.isSafeInteger(u.id) || u.id < 1 || u.client_id !== clientId ||
      u.email !== email || u.role_name !== 'client' || u.is_active !== true) {
      return { kind: 'unknown', rows };
    }
    return { kind: 'created', rows: [...rows, u], user: u };
  } catch (error) {
    // Never render error.message/detail: validation responses may echo password input.
    return { kind: error?.status === 409 ? 'conflict' : 'unknown', rows };
  }
}
