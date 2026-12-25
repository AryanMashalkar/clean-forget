// Calls to the backend. The token lives in sessionStorage and travels only in the Authorization header.
const KEY = 'cf-token';

export class ApiError extends Error {
  constructor(status, message, detail) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

/** A token goes into a header, so only printable ASCII will do: a pasted smart quote never leaves the page. */
export const validToken = (t) => /^[\x21-\x7e]+$/.test(t);
export const hasToken = () => validToken(sessionStorage.getItem(KEY) ?? '');
/** False, and nothing kept, for something that cannot be a token. */
export const setToken = (t) => {
  if (!validToken(t.trim())) return false;
  sessionStorage.setItem(KEY, t.trim());
  return true;
};

const DOING = [
  [/^\/demo\/hall/, 'reading the room'],
  [/^\/items\/[^/]+\/why/, 'reading why'],
  [/^\/demo\/reset/, 'opening a fresh room'],
  [/^\/demo\/probe/, 'searching for this person'],
  [/^\/demo\/try/, 'searching for your words'],
  [/^\/demo\/pair/, 'opening the link'],
  [/^\/(conversations|memories|knowledge)/, 'writing the notes'],
  [/^\/campaigns/, 'building the campaign'],
  [/^\/erasures\/[^/]+\/review/, 'recording your decision'],
  [/^\/erasures\/[^/]+$/, 'reading the report'],
  [/^\/erasures/, 'erasing'],
  [/^\/reports/, 'checking the report chain'],
];
/** A route, in the words a viewer would use. */
export const doing = (path) => DOING.find(([route]) => route.test(path))?.[1] ?? 'talking to the server';
const sentence = (s) => s[0].toUpperCase() + s.slice(1);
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
    throw new ApiError(0, `${sentence(doing(path))} failed: ${error.name === 'TimeoutError' ? `no answer in ${timeout / 1000} s` : 'the server could not be reached'}.`);
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || data === null) {
    const detail = data?.detail;
    const text = typeof detail === 'string' ? detail : detail ? JSON.stringify(detail) : 'the server sent no usable answer';
    throw new ApiError(response.status, `${sentence(doing(path))} failed (HTTP ${response.status}): ${text}`, text);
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
