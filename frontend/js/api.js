/**
 * Shared AgroBotics API client, SSE telemetry connector, and UI helpers.
 */

export const LOGIN_URL = '/login.html';

export function toLogin() {
  sessionStorage.removeItem('agrobotics_auth');
  localStorage.removeItem('agrobotics_auth');
  window.location.replace(LOGIN_URL);
}

export async function apiRequest(method, path, body = undefined) {
  const init = {
    method,
    credentials: 'same-origin',
    headers: {},
  };
  if (body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }
  try {
    const res = await fetch(`/api/${path}`, init);
    if (res.status === 401) {
      toLogin();
      return { ok: false, status: 401, data: null, error: 'Authentication required.' };
    }
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    if (!res.ok) {
      return {
        ok: false,
        status: res.status,
        data,
        error: (data && data.detail) || `Request failed (${res.status})`,
      };
    }
    return { ok: true, status: res.status, data, error: null };
  } catch {
    return {
      ok: false,
      status: 0,
      data: null,
      error: 'Cannot reach the AgroBotics server. Enable Demo Mode to preview locally.',
    };
  }
}

export function apiPost(path, body = {}) {
  return apiRequest('POST', path, body);
}

export function apiGet(path) {
  return apiRequest('GET', path);
}

export async function apiLogout() {
  try {
    await fetch('/api/logout', { method: 'POST', credentials: 'same-origin' });
  } catch {
    // Redirect even if network fails.
  }
  toLogin();
}

export function renderActivityLog(listEl, entries) {
  if (!listEl) return;
  const items = Array.isArray(entries) ? entries : [];
  const sig = items.length ? `${items.length}|${items[0]}|${items[items.length - 1]}` : '0';
  if (listEl._lastLogSig === sig) return;
  listEl._lastLogSig = sig;
  listEl.replaceChildren();
  for (const line of items) {
    const li = document.createElement('li');
    li.textContent = String(line);
    listEl.appendChild(li);
  }
}

export function renderStatusPills({ bridgeEl, modeEl, simEl, state }) {
  if (simEl) {
    simEl.hidden = !state.sim;
  }

  if (bridgeEl) {
    const driver = state.driver || 'versepy';
    if (driver === 'mock') {
      bridgeEl.textContent = 'Driver: Mock Sim';
      bridgeEl.className = 'pill sim';
    } else if (state.bridgeConnected) {
      bridgeEl.textContent = 'Bridge: Live';
      bridgeEl.className = 'pill ok';
    } else {
      bridgeEl.textContent = 'Bridge: Disconnected';
      bridgeEl.className = 'pill off';
    }
  }

  if (modeEl) {
    const mode = state.mode || 'idle';
    const busy = Boolean(state.busy);
    const active = state.activeCommand ? ` (${state.activeCommand})` : '';
    if (mode === 'auto') {
      modeEl.textContent = busy ? `Auto • Moving${active}` : 'Auto sorting';
      modeEl.className = 'pill auto';
    } else if (mode === 'manual') {
      modeEl.textContent = busy ? `Manual • Moving${active}` : 'Manual • Idle';
      modeEl.className = 'pill manual';
    } else {
      modeEl.textContent = busy ? `Idle • Moving${active}` : 'Idle';
      modeEl.className = 'pill';
    }
  }
}

export function setMotionButtonsDisabled(disabled) {
  document.querySelectorAll('[data-motion-control]').forEach((el) => {
    el.disabled = Boolean(disabled);
  });
}

export function syncFieldValidity(input, errorEl, customMessage = '') {
  input.setCustomValidity(customMessage);
  const valid = input.checkValidity();
  input.setAttribute('aria-invalid', valid ? 'false' : 'true');
  if (errorEl) {
    errorEl.textContent = valid ? '' : input.validationMessage;
  }
  return valid;
}

/**
 * Subscribe to /api/events (SSE) with automatic fallback to /api/status polling.
 */
export function connectTelemetry({ onStatus, onLinkLost, isDemoMode }) {
  let source = null;
  let pollTimer = null;
  let closed = false;

  async function pollOnce() {
    if (closed || isDemoMode()) return;
    const res = await apiGet('status');
    if (res.ok && res.data) {
      onStatus(res.data);
    } else if (res.status !== 401) {
      onLinkLost();
    }
  }

  function startFallbackPolling() {
    if (pollTimer !== null || closed) return;
    pollOnce();
    pollTimer = window.setInterval(pollOnce, 1200);
  }

  function stopFallbackPolling() {
    if (pollTimer !== null) {
      window.clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function openSse() {
    if (closed || isDemoMode() || typeof EventSource === 'undefined') {
      startFallbackPolling();
      return;
    }
    if (source) {
      source.close();
      source = null;
    }
    source = new EventSource('/api/events');
    source.addEventListener('status', (ev) => {
      if (isDemoMode()) return;
      stopFallbackPolling();
      try {
        onStatus(JSON.parse(ev.data));
      } catch {
        // Ignore malformed frame.
      }
    });
    source.onerror = () => {
      if (source) {
        source.close();
        source = null;
      }
      if (!isDemoMode()) {
        startFallbackPolling();
        window.setTimeout(() => {
          if (!closed && !isDemoMode()) openSse();
        }, 4000);
      }
    };
  }

  openSse();

  return {
    refreshNow: pollOnce,
    reconnect() {
      stopFallbackPolling();
      openSse();
    },
    close() {
      closed = true;
      stopFallbackPolling();
      if (source) {
        source.close();
        source = null;
      }
    },
  };
}
