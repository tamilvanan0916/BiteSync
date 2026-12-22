import axios from 'axios';

const rawBaseUrl = (import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000')
  .trim()
  .replace(/\/+$/, '');
// Enforce 127.0.0.1 instead of localhost per BiteSync local backend rules
export const API_BASE_URL = rawBaseUrl.replace('://localhost', '://127.0.0.1');

export const IS_MOCK_MODE = String(import.meta.env.VITE_USE_MOCK ?? 'true').toLowerCase() === 'true';

const DEMO_TOKEN_KEY = 'bitesync_demo_token';
const MEMBER_TOKEN_KEY = 'bitesync_member_token';

export function getDemoToken() {
  return sessionStorage.getItem(DEMO_TOKEN_KEY);
}

export function setDemoToken(token) {
  if (token) {
    sessionStorage.setItem(DEMO_TOKEN_KEY, token);
  } else {
    sessionStorage.removeItem(DEMO_TOKEN_KEY);
  }
}

export function getMemberToken() {
  return sessionStorage.getItem(MEMBER_TOKEN_KEY);
}

export function setMemberToken(token) {
  if (token) {
    sessionStorage.setItem(MEMBER_TOKEN_KEY, token);
  } else {
    sessionStorage.removeItem(MEMBER_TOKEN_KEY);
  }
}

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 12000,
  headers: {
    'Content-Type': 'application/json',
  },
});

apiClient.interceptors.request.use((config) => {
  const memberToken = getMemberToken();
  const demoToken = getDemoToken();
  if (memberToken) {
    config.headers['X-Member-Token'] = memberToken;
  } else if (demoToken) {
    config.headers['X-Demo-Token'] = demoToken;
  }
  return config;
});

/**
 * Normalize backend or network errors into a consistent shape:
 * { code: string, message: string, status?: number }
 */
export function normalizeApiError(err) {
  if (err?.code && err?.message && !err?.response && !err?.isAxiosError) {
    return err;
  }
  if (err?.response) {
    const { status, data } = err.response;
    const apiErr = data?.error;
    if (apiErr?.code || apiErr?.message) {
      return {
        code: apiErr.code || `HTTP_${status}`,
        message: apiErr.message || 'Request failed.',
        status,
      };
    }
    return {
      code: `HTTP_${status}`,
      message: data?.detail || 'Unexpected server error.',
      status,
    };
  }
  if (err?.request) {
    return {
      code: 'NETWORK_ERROR',
      message: `Unable to reach backend at ${API_BASE_URL}. Please check if the FastAPI server is running.`,
      status: 0,
    };
  }
  return {
    code: 'UNKNOWN_ERROR',
    message: err?.message || 'An unexpected error occurred.',
  };
}

/**
 * Ensure a demo token exists in real mode before catalog reads.
 */
export async function ensureDemoSession() {
  if (IS_MOCK_MODE) return 'mock-demo-token';
  if (getDemoToken() || getMemberToken()) {
    return getMemberToken() || getDemoToken();
  }
  try {
    const res = await apiClient.post('/api/demo-session');
    const token = res.data?.demo_token || res.data?.token;
    if (token) {
      setDemoToken(token);
    }
    return token;
  } catch (err) {
    throw normalizeApiError(err);
  }
}
