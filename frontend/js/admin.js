import {
  apiLogout,
  apiPost,
  connectTelemetry,
  renderActivityLog,
  renderStatusPills,
  setMotionButtonsDisabled,
  syncFieldValidity,
} from '/js/api.js';

const $ = (id) => document.getElementById(id);

let demoMode = false;
let showBoxes = true;
let streamOffline = false;
let lastLiveDetection = null;
let thresholdsInitialized = false;
let cameraSourceInitialized = false;
let demoTimer = null;

const simState = {
  mode: 'idle',
  sim: true,
  driver: 'mock',
  bridgeConnected: true,
  busy: false,
  activeCommand: null,
  clawClosed: false,
  pos: { x: 240, y: 0, z: 145, r: 0 },
  counts: { small: 0, medium: 0, large: 0 },
  thresholds: { smallMax: 95, medMax: 115 },
  camera: { source: 'synthetic', kind: 'synthetic', pxPerMm: 1.35, width: 800, height: 450 },
  detection: {
    label: 'MEDIUM',
    lengthMm: 106,
    widthMm: 78,
    confidence: 97.4,
    pickX: 215,
    pickY: -18,
    box: { x: 0.42, y: 0.34, w: 0.16, h: 0.28 },
  },
  log: ['[Ready] Local Demo Mode initialized.'],
};

function addSimLog(msg) {
  const stamp = new Date().toLocaleTimeString();
  simState.log.unshift(`[${stamp}] ${msg}`);
  simState.log = simState.log.slice(0, 30);
}

function setError(text = '') {
  $('err').textContent = text;
}

function drawOverlay(det, drawSyntheticBg) {
  const canvas = $('camOverlay');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const W = canvas.width;
  const H = canvas.height;
  ctx.clearRect(0, 0, W, H);

  if (drawSyntheticBg) {
    ctx.fillStyle = '#14161B';
    ctx.fillRect(0, 0, W, H);

    ctx.fillStyle = '#1E2128';
    ctx.fillRect(0, H * 0.2, W, H * 0.6);
    ctx.strokeStyle = '#2E323D';
    ctx.lineWidth = 2;
    for (let x = 20; x < W; x += 44) {
      ctx.beginPath();
      ctx.moveTo(x, H * 0.2);
      ctx.lineTo(x, H * 0.8);
      ctx.stroke();
    }

    ctx.setLineDash([8, 6]);
    ctx.strokeStyle = 'rgba(245, 139, 36, 0.55)';
    ctx.strokeRect(W * 0.3, H * 0.24, W * 0.4, H * 0.52);
    ctx.setLineDash([]);
    ctx.fillStyle = 'rgba(245, 139, 36, 0.85)';
    ctx.font = '12px monospace';
    ctx.fillText('DOBOT PICKUP ZONE (ROI)', W * 0.31, H * 0.22);

    if (!demoMode) {
      ctx.fillStyle = '#A0A0A8';
      ctx.font = '15px sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('Waiting for camera stream at /api/video_feed — enable Demo Mode to preview', W / 2, H / 2);
      ctx.textAlign = 'left';
      return;
    }

    if (det && det.box) {
      const cx = (det.box.x + det.box.w / 2) * W;
      const cy = (det.box.y + det.box.h / 2) * H;
      const rx = det.box.w * W * 0.42;
      const ry = det.box.h * H * 0.44;
      const grad = ctx.createRadialGradient(cx - rx * 0.25, cy - ry * 0.25, 6, cx, cy, Math.max(rx, ry));
      grad.addColorStop(0, '#FDBA2D');
      grad.addColorStop(1, '#D97706');
      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.ellipse(cx, cy, rx, ry, 0.2, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  if (!showBoxes || !det || !det.box) return;

  const colors = { SMALL: '#F58B24', MEDIUM: '#4CC366', LARGE: '#60A5FA' };
  const color = colors[(det.label || '').toUpperCase()] || '#F58B24';

  const bx = det.box.x * W;
  const by = det.box.y * H;
  const bw = det.box.w * W;
  const bh = det.box.h * H;

  ctx.strokeStyle = color;
  ctx.lineWidth = 3;
  ctx.strokeRect(bx, by, bw, bh);

  const cx = bx + bw / 2;
  const cy = by + bh / 2;
  ctx.beginPath();
  ctx.moveTo(cx - 10, cy);
  ctx.lineTo(cx + 10, cy);
  ctx.moveTo(cx, cy - 10);
  ctx.lineTo(cx, cy + 10);
  ctx.stroke();

  const tag = `${det.label} • ${det.lengthMm}×${det.widthMm}mm (${det.confidence}%)`;
  ctx.font = 'bold 13px monospace';
  const textW = ctx.measureText(tag).width + 14;
  ctx.fillStyle = color;
  ctx.fillRect(bx, Math.max(0, by - 24), textW, 24);
  ctx.fillStyle = '#121216';
  ctx.fillText(tag, bx + 7, Math.max(16, by - 7));
}

function updateThresholdLabels(smallMax, medMax) {
  $('lbl-small').textContent = `Small (<${smallMax}mm)`;
  $('lbl-medium').textContent = `Medium (${smallMax}–${medMax}mm)`;
  $('lbl-large').textContent = `Large (>${medMax}mm)`;
}

function renderState(s) {
  renderStatusPills({
    bridgeEl: $('bridgePill'),
    modeEl: $('mode'),
    simEl: $('sim'),
    state: s,
  });

  setMotionButtonsDisabled(!demoMode && Boolean(s.busy));

  if (s.thresholds) {
    updateThresholdLabels(s.thresholds.smallMax, s.thresholds.medMax);
    if (!thresholdsInitialized) {
      $('th-small').value = s.thresholds.smallMax;
      $('th-med').value = s.thresholds.medMax;
      thresholdsInitialized = true;
    }
  }

  if (s.camera) {
    const kindLabel = String(s.camera.kind || 'synthetic').toUpperCase();
    if (!streamOffline) {
      $('camStatusText').textContent = `CAM • ${kindLabel}`;
    }
    $('camMeta').textContent = `${s.camera.width}×${s.camera.height} • ${s.camera.pxPerMm} px/mm`;
    if (!cameraSourceInitialized && document.activeElement !== $('cameraSourceInput')) {
      $('cameraSourceInput').value = s.camera.source || 'synthetic';
      cameraSourceInitialized = true;
    }
  }

  $('clawState').textContent = s.clawClosed ? 'CLOSED' : 'OPEN';
  for (const axis of ['x', 'y', 'z', 'r']) {
    $('p' + axis).textContent = s.pos ? s.pos[axis] : '–';
  }
  for (const size of ['small', 'medium', 'large']) {
    $('c-' + size).textContent = s.counts ? s.counts[size] : 0;
  }

  if (!demoMode) {
    lastLiveDetection = s.detection || null;
  }

  if (s.detection) {
    const d = s.detection;
    const cls = $('det-class');
    cls.textContent = d.label;
    cls.className =
      'stat-value ' +
      (d.label === 'SMALL' ? 'small' : d.label === 'MEDIUM' ? 'medium' : 'large-size');
    $('det-dims').textContent = `${d.lengthMm}×${d.widthMm}`;
    $('det-conf').textContent = `${d.confidence}%`;
    $('det-target').textContent = `${d.pickX}, ${d.pickY}`;
    drawOverlay(d, streamOffline);
  } else {
    $('det-class').textContent = '–';
    $('det-dims').textContent = '–';
    $('det-conf').textContent = '–';
    $('det-target').textContent = '–';
    drawOverlay(null, streamOffline);
  }

  renderActivityLog($('log'), s.log);
}

function handleSimCommand(path, body) {
  if (path === 'stop') {
    simState.mode = 'idle';
    simState.clawClosed = false;
    addSimLog('EMERGENCY STOP -> Auto sorting stopped, claw OPEN.');
  } else if (path === 'auto') {
    simState.mode = body.on ? 'auto' : 'idle';
    addSimLog(body.on ? 'Autonomous camera-guided sorting started.' : 'Autonomous sorting paused.');
  } else if (path === 'reset-counts') {
    simState.counts = { small: 0, medium: 0, large: 0 };
    addSimLog('Mango size counters reset to 0.');
  } else if (path === 'calibrate-cam') {
    addSimLog('Camera pickup ROI calibrated (demo).');
  } else if (path === 'thresholds') {
    simState.thresholds = { smallMax: body.smallMax, medMax: body.medMax };
    addSimLog(`Updated thresholds: Small < ${body.smallMax}mm, Medium <= ${body.medMax}mm.`);
  } else if (path === 'camera-source') {
    simState.camera.source = body.source;
    addSimLog(`Camera source preview set to '${body.source}' (demo).`);
  }
}

async function sendCommand(path, body = {}) {
  setError('');
  if (demoMode) {
    handleSimCommand(path, body);
    renderState(simState);
    return { ok: true };
  }
  const res = await apiPost(path, body);
  if (!res.ok && res.status !== 401) {
    setError(res.error || 'Command failed.');
  }
  return res;
}

async function navigateToManual(ev) {
  ev.preventDefault();
  if (!demoMode) {
    await apiPost('auto', { on: false });
  }
  window.location.href = '/control.html';
}

// Camera stream events
const camFeed = $('camFeed');
camFeed.addEventListener('load', () => {
  streamOffline = false;
  camFeed.hidden = false;
  $('camDot').classList.remove('offline');
});

camFeed.addEventListener('error', () => {
  streamOffline = true;
  camFeed.hidden = true;
  $('camDot').classList.add('offline');
  $('camStatusText').textContent = demoMode
    ? 'CAM • DEMO SIMULATED FEED'
    : 'CAM • STREAM UNAVAILABLE (/api/video_feed)';
  drawOverlay(demoMode ? simState.detection : null, true);
});

// Controls
$('stopBtn').addEventListener('click', () => sendCommand('stop'));
$('startAutoBtn').addEventListener('click', () => sendCommand('auto', { on: true }));
$('pauseAutoBtn').addEventListener('click', () => sendCommand('auto', { on: false }));
$('calibrateBtn').addEventListener('click', () => sendCommand('calibrate-cam'));
$('logoutBtn').addEventListener('click', apiLogout);
$('manualLink').addEventListener('click', navigateToManual);
$('openManualCardLink').addEventListener('click', navigateToManual);

$('overlayBtn').addEventListener('click', () => {
  showBoxes = !showBoxes;
  $('overlayBtn').textContent = `Boxes: ${showBoxes ? 'On' : 'Off'}`;
  $('overlayBtn').setAttribute('aria-pressed', showBoxes ? 'true' : 'false');
  drawOverlay(demoMode ? simState.detection : lastLiveDetection, streamOffline);
});

// Reset counts confirmation dialog
const resetDialog = $('resetCountsDialog');
$('resetCountsBtn').addEventListener('click', () => {
  if (typeof resetDialog.showModal === 'function') {
    resetDialog.showModal();
  } else {
    sendCommand('reset-counts');
  }
});
$('cancelResetBtn').addEventListener('click', () => resetDialog.close());
$('confirmResetBtn').addEventListener('click', async () => {
  resetDialog.close();
  await sendCommand('reset-counts');
});

// Thresholds form validation & submit
const thSmall = $('th-small');
const thMed = $('th-med');
const thErr = $('thresholdsErr');

function validateThresholds() {
  const s = Number(thSmall.value);
  const m = Number(thMed.value);
  const okSmall = syncFieldValidity(
    thSmall,
    null,
    Number.isFinite(s) && s > 0 ? '' : 'Small Max must be a positive number.'
  );
  const okMed = syncFieldValidity(
    thMed,
    null,
    Number.isFinite(m) && m > s ? '' : 'Medium Max must be greater than Small Max.'
  );
  if (!okSmall) thErr.textContent = thSmall.validationMessage;
  else if (!okMed) thErr.textContent = thMed.validationMessage;
  else thErr.textContent = '';
  return okSmall && okMed;
}

thSmall.addEventListener('blur', validateThresholds);
thMed.addEventListener('blur', validateThresholds);

$('thresholdsForm').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  if (!validateThresholds()) return;
  await sendCommand('thresholds', {
    smallMax: Number(thSmall.value),
    medMax: Number(thMed.value),
  });
});

// Camera source switcher form
$('cameraSourceForm').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const input = $('cameraSourceInput');
  const sourceVal = input.value.trim();
  const valid = syncFieldValidity(input, null, sourceVal ? '' : 'Enter a camera source.');
  if (!valid) {
    setError(input.validationMessage);
    input.focus();
    return;
  }
  const btn = $('cameraApplyBtn');
  btn.disabled = true;
  const res = await sendCommand('camera-source', {
    source: sourceVal,
    persist: $('cameraPersist').checked,
  });
  btn.disabled = false;
  if (res.ok && !demoMode) {
    cameraSourceInitialized = true;
    // Reload MJPEG img cleanly so browsers flush any stalled stream buffer.
    camFeed.src = `/api/video_feed?t=${Date.now()}`;
  }
});

// Demo mode toggle
const telemetry = connectTelemetry({
  onStatus: renderState,
  onLinkLost: () => {
    $('mode').textContent = 'Link lost';
    $('mode').className = 'pill off';
    $('bridgePill').textContent = 'Bridge: Offline';
    $('bridgePill').className = 'pill off';
  },
  isDemoMode: () => demoMode,
});

function startDemoTicker() {
  if (demoTimer !== null) return;
  demoTimer = window.setInterval(() => {
    if (!demoMode || simState.mode !== 'auto') return;
    const lengths = [84, 105, 126];
    const len = lengths[Math.floor(Math.random() * lengths.length)];
    const width = Math.round(len * 0.72);
    const label =
      len < simState.thresholds.smallMax
        ? 'SMALL'
        : len <= simState.thresholds.medMax
          ? 'MEDIUM'
          : 'LARGE';
    const key = label.toLowerCase();
    simState.counts[key] += 1;
    simState.detection = {
      label,
      lengthMm: len,
      widthMm: width,
      confidence: 96.8,
      pickX: 225,
      pickY: 0,
      box: { x: 0.42, y: 0.34, w: 0.16, h: 0.28 },
    };
    addSimLog(`Demo Vision: ${label} (${len}mm) sorted.`);
    renderState(simState);
  }, 2600);
}

$('simToggleBtn').addEventListener('click', () => {
  demoMode = !demoMode;
  $('simToggleBtn').textContent = `Demo Mode: ${demoMode ? 'On' : 'Off'}`;
  $('simToggleBtn').setAttribute('aria-pressed', demoMode ? 'true' : 'false');
  setError('');
  if (demoMode) {
    addSimLog('Demo Mode enabled (local browser simulation).');
    renderState(simState);
    startDemoTicker();
  } else {
    if (demoTimer !== null) {
      window.clearInterval(demoTimer);
      demoTimer = null;
    }
    telemetry.reconnect();
  }
});

window.addEventListener('beforeunload', () => telemetry.close());
