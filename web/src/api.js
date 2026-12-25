// Calls to the backend. The token lives in sessionStorage and travels only in the Authorization header.
const KEY = 'cf-token';

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

export const hasToken = () => !!sessionStorage.getItem(KEY);
export const setToken = (t) => sessionStorage.setItem(KEY, t.trim());
export const clearToken = () => sessionStorage.removeItem(KEY);

export async function call(path, body, { timeout = 120000, auth = true } = {}) {
  const headers = {};
  if (auth) headers.Authorization = `Bearer ${sessionStorage.getItem(KEY) ?? ''}`;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  let response;
  try {
    response = await fetch(path, {
      method: body === undefined ? 'GET' : 'POST',
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(timeout),
    });
  } catch (error) {
    throw new ApiError(0, error.name === 'TimeoutError' ? `${path} did not answer in ${timeout / 1000}s` : `the server could not be reached (${path})`);
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || data === null) {
    const detail = data?.detail;
    const text = typeof detail === 'string' ? detail : detail ? JSON.stringify(detail) : 'the server sent no usable answer';
    throw new ApiError(response.status, `${path} failed (HTTP ${response.status}): ${text}`);
  }
  return data;
}

// A link printed by `make web` carries a one-time code in its fragment; trade it for the token.
export async function pairFromLink() {
  const code = new URLSearchParams(location.hash.slice(1)).get('pair');
  if (!code) return;
  history.replaceState(null, '', location.pathname);
  try {
    setToken((await call('/demo/pair', { code }, { auth: false })).token);
  } catch (error) {
    if (!hasToken()) throw error;
  }
}
