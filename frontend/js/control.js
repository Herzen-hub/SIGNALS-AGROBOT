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

const BOUNDS = {
  x: [100, 320],
  y: [-220, 220],
  z: [-60, 180],
  r: [-90, 90],
};

const WRIST_STEP_DEG = 15;

let jogStepMm = 10;
let demoMode = false;
let keyboardArmed = false;
let inFlight = false;
let serverBusy = false;

let lastPos = { x: 240, y: 0, z: 145, r: 0 };
let savedPoses = {
  home: { x: 240, y: 0, z: 145, r: 0 },
  bins: {
    small: { x: 180, y: -130, z: 55, r: 0 },
    medium: { x: 225, y: -130, z: 55, r: 0 },
    large: { x: 270, y: -130, z: 55, r: 0 },
  },
};

const simState = {
  mode: 'manual',
  sim: true,
  driver: 'mock',
  bridgeConnected: true,
  busy: false,
  activeCommand: null,
  clawClosed: false,
  pos: { x: 240, y: 0, z: 145, r: 0 },
  poses: {
    home: { x: 240, y: 0, z: 145, r: 0 },
    bins: {
      small: { x: 180, y: -130, z: 55, r: 0 },
      medium: { x: 225, y: -130, z: 55, r: 0 },
      large: { x: 270, y: -130, z: 55, r: 0 },
    },
  },
  log: ['[Ready] Manual Dobot control console ready (Demo Mode).'],
};

function clamp(val, min, max) {
  return Math.max(min, Math.min(max, val));
}

function addSimLog(msg) {
  const stamp = new Date().toLocaleTimeString();
  simState.log.unshift(`[${stamp}] ${msg}`);
  simState.log = simState.log.slice(0, 30);
}

function setError(text = '') {
  $('err').textContent = text;
}

function updateMotionLock() {
  setMotionButtonsDisabled(!demoMode && (inFlight || serverBusy));
}

function updateAxisMeter(axis, value) {
  const [min, max] = BOUNDS[axis];
  const pct = clamp(((value - min) / (max - min)) * 100, 0, 100);
  const bar = $('bar-' + axis);
  if (!bar) return;
  bar.style.width = `${pct.toFixed(1)}%`;
  bar.classList.remove('near-limit', 'at-limit');
  if (pct <= 2 || pct >= 98) {
    bar.classList.add('at-limit');
  } else if (pct <= 10 || pct >= 90) {
    bar.classList.add('near-limit');
  }
}

function mapX(x) {
  const [min, max] = BOUNDS.x;
  return 52 + clamp((x - min) / (max - min), 0, 1) * 230;
}

function mapY(y) {
  const [min, max] = BOUNDS.y;
  // +Y (Left) maps to top (16), -Y (Right) maps to bottom (174).
  return 16 + clamp((max - y) / (max - min), 0, 1) * 158;
}

function positionCircleGroup(groupId, pose) {
  const g = $(groupId);
  if (!g || !pose) return;
  const cx = mapX(pose.x);
  const cy = mapY(pose.y);
  const circle = g.querySelector('circle');
  const rect = g.querySelector('rect');
  const text = g.querySelector('text');
  if (circle) {
    circle.setAttribute('cx', cx.toFixed(1));
    circle.setAttribute('cy', cy.toFixed(1));
  }
  if (rect) {
    rect.setAttribute('x', (cx - 4).toFixed(1));
    rect.setAttribute('y', (cy - 4).toFixed(1));
  }
  if (text) {
    text.setAttribute('x', cx.toFixed(1));
    text.setAttribute('y', (rect ? cy - 8 : cy + 3).toFixed(1));
  }
}

function updateWorkspaceMap(pos, poses) {
  const sx = mapX(pos.x);
  const sy = mapY(pos.y);

  const link = $('mapArmLink');
  const dot = $('mapArmDot');
  if (link) {
    link.setAttribute('x2', sx.toFixed(1));
    link.setAttribute('y2', sy.toFixed(1));
  }
  if (dot) {
    dot.setAttribute('cx', sx.toFixed(1));
    dot.setAttribute('cy', sy.toFixed(1));
  }

  const [zMin, zMax] = BOUNDS.z;
  const zFrac = clamp((pos.z - zMin) / (zMax - zMin), 0, 1);
  const zHeight = Math.max(4, zFrac * 140);
  const zTop = 164 - zHeight;
  const zBar = $('mapZBar');
  if (zBar) {
    zBar.setAttribute('y', zTop.toFixed(1));
    zBar.setAttribute('height', zHeight.toFixed(1));
  }
  $('mapZText').textContent = `${Math.round(pos.z)}`;
  $('mapCoordBadge').textContent = `X ${pos.x} · Y ${pos.y} · Z ${pos.z}`;

  if (poses) {
    positionCircleGroup('mapPoseHome', poses.home);
    if (poses.bins) {
      positionCircleGroup('mapPoseSmall', poses.bins.small);
      positionCircleGroup('mapPoseMedium', poses.bins.medium);
      positionCircleGroup('mapPoseLarge', poses.bins.large);
    }
  }
}

function formatPoseShort(p) {
  if (!p) return '–';
  return `${p.x}, ${p.y}, ${p.z}, R${p.r}`;
}

function renderSavedPoses(poses) {
  if (!poses) return;
  savedPoses = poses;
  $('pose-home').textContent = formatPoseShort(poses.home);
  if (poses.bins) {
    $('pose-small').textContent = formatPoseShort(poses.bins.small);
    $('pose-medium').textContent = formatPoseShort(poses.bins.medium);
    $('pose-large').textContent = formatPoseShort(poses.bins.large);
  }
}

function renderState(s) {
  serverBusy = Boolean(s.busy);
  updateMotionLock();

  renderStatusPills({
    bridgeEl: $('bridgePill'),
    modeEl: $('mode'),
    simEl: $('sim'),
    state: s,
  });

  const isClosed = Boolean(s.clawClosed);
  $('clawState').textContent = isClosed ? 'CLOSED' : 'OPEN';
  $('closeClawBtn').setAttribute('aria-pressed', isClosed ? 'true' : 'false');
  $('openClawBtn').setAttribute('aria-pressed', isClosed ? 'false' : 'true');

  if (s.pos) {
    lastPos = {
      x: Number(s.pos.x),
      y: Number(s.pos.y),
      z: Number(s.pos.z),
      r: Number(s.pos.r),
    };
    for (const axis of ['x', 'y', 'z', 'r']) {
      $('p' + axis).textContent = lastPos[axis];
      updateAxisMeter(axis, lastPos[axis]);
    }
  }

  if (s.poses) {
    renderSavedPoses(s.poses);
  }

  updateWorkspaceMap(lastPos, savedPoses);
  renderActivityLog($('log'), s.log);
}

function handleSimCommand(path, body) {
  if (path === 'stop') {
    simState.mode = 'idle';
    simState.clawClosed = false;
    addSimLog('EMERGENCY STOP -> Arm motion halted, claw OPEN.');
  } else if (path === 'jog') {
    simState.mode = 'manual';
    simState.pos.x = clamp(simState.pos.x + (body.dx || 0), ...BOUNDS.x);
    simState.pos.y = clamp(simState.pos.y + (body.dy || 0), ...BOUNDS.y);
    simState.pos.z = clamp(simState.pos.z + (body.dz || 0), ...BOUNDS.z);
    addSimLog(`Manual jog dX:${body.dx}, dY:${body.dy}, dZ:${body.dz} mm.`);
  } else if (path === 'home') {
    simState.mode = 'manual';
    simState.pos = { ...simState.poses.home };
    addSimLog(`Dobot moved to Home (${formatPoseShort(simState.pos)}).`);
  } else if (path === 'claw') {
    simState.clawClosed = Boolean(body.closed);
    addSimLog(`Manual claw ${simState.clawClosed ? 'CLOSED' : 'OPEN'}.`);
  } else if (path === 'move') {
    simState.mode = 'manual';
    simState.pos = {
      x: clamp(Number(body.x), ...BOUNDS.x),
      y: clamp(Number(body.y), ...BOUNDS.y),
      z: clamp(Number(body.z), ...BOUNDS.z),
      r: body.r !== undefined && body.r !== null ? clamp(Number(body.r), ...BOUNDS.r) : simState.pos.r,
    };
    addSimLog(`Manual move to (${formatPoseShort(simState.pos)}).`);
  } else if (path === 'config/teach') {
    const pose = { ...simState.pos };
    if (body.target === 'home') simState.poses.home = pose;
    else if (simState.poses.bins[body.target]) simState.poses.bins[body.target] = pose;
    addSimLog(`Taught ${String(body.target).toUpperCase()} pose -> (${formatPoseShort(pose)}) [demo].`);
  }
}

async function sendCommand(path, body = {}, isMotion = true) {
  setError('');
  if (demoMode) {
    handleSimCommand(path, body);
    renderState(simState);
    return { ok: true };
  }
  if (isMotion) {
    if (inFlight || serverBusy) return { ok: false };
    inFlight = true;
    updateMotionLock();
  }
  try {
    const res = await apiPost(path, body);
    if (!res.ok && res.status !== 401) {
      setError(res.error || 'Command failed.');
    }
    return res;
  } finally {
    if (isMotion) {
      inFlight = false;
      updateMotionLock();
    }
  }
}

// Step size pills
document.querySelectorAll('.step-btn').forEach((btn) => {
  btn.addEventListener('click', () => {
    jogStepMm = Number(btn.dataset.step) || 10;
    $('stepLabel').textContent = String(jogStepMm);
    document.querySelectorAll('.step-btn').forEach((b) => {
      b.setAttribute('aria-pressed', b === btn ? 'true' : 'false');
    });
  });
});

// Split XY & Z jog buttons
document.querySelectorAll('[data-jog]').forEach((btn) => {
  btn.addEventListener('click', () => {
    const [sx, sy, sz] = btn.dataset.jog.split(',').map(Number);
    sendCommand('jog', {
      dx: sx * jogStepMm,
      dy: sy * jogStepMm,
      dz: sz * jogStepMm,
    });
  });
});

$('homeBtn').addEventListener('click', () => sendCommand('home'));
$('stopBtn').addEventListener('click', () => sendCommand('stop', {}, false));
$('closeClawBtn').addEventListener('click', () => sendCommand('claw', { closed: true }));
$('openClawBtn').addEventListener('click', () => sendCommand('claw', { closed: false }));
$('logoutBtn').addEventListener('click', apiLogout);

// Wrist R rotation stepper
function rotateWrist(deltaDeg) {
  const nextR = clamp(Number(lastPos.r) + deltaDeg, ...BOUNDS.r);
  sendCommand('move', {
    x: lastPos.x,
    y: lastPos.y,
    z: lastPos.z,
    r: nextR,
  });
}

$('rotNegBtn').addEventListener('click', () => rotateWrist(-WRIST_STEP_DEG));
$('rotPosBtn').addEventListener('click', () => rotateWrist(WRIST_STEP_DEG));

// Saved poses Go & Save Here buttons
document.querySelectorAll('[data-go-pose]').forEach((btn) => {
  btn.addEventListener('click', () => {
    const key = btn.dataset.goPose;
    if (key === 'home') {
      sendCommand('home');
      return;
    }
    const target = savedPoses.bins && savedPoses.bins[key];
    if (!target) return;
    sendCommand('move', { x: target.x, y: target.y, z: target.z, r: target.r });
  });
});

document.querySelectorAll('[data-teach-pose]').forEach((btn) => {
  btn.addEventListener('click', async () => {
    const target = btn.dataset.teachPose;
    await sendCommand('config/teach', { target }, false);
  });
});

// Move to Position form
const tx = $('tx');
const ty = $('ty');
const tz = $('tz');
const tr = $('tr');
const moveErr = $('moveFormErr');

function validateMoveForm() {
  const inputs = [
    [tx, 'x'],
    [ty, 'y'],
    [tz, 'z'],
  ];
  for (const [el, axis] of inputs) {
    const val = Number(el.value);
    const [min, max] = BOUNDS[axis];
    const msg =
      el.value === '' || !Number.isFinite(val) || val < min || val > max
        ? `${axis.toUpperCase()} must be between ${min} and ${max} mm.`
        : '';
    if (!syncFieldValidity(el, null, msg)) {
      moveErr.textContent = el.validationMessage;
      return false;
    }
  }
  if (tr.value !== '') {
    const rVal = Number(tr.value);
    const [min, max] = BOUNDS.r;
    const msg =
      !Number.isFinite(rVal) || rVal < min || rVal > max
        ? `R must be between ${min} and ${max} deg.`
        : '';
    if (!syncFieldValidity(tr, null, msg)) {
      moveErr.textContent = tr.validationMessage;
      return false;
    }
  } else {
    syncFieldValidity(tr, null, '');
  }
  moveErr.textContent = '';
  return true;
}

[tx, ty, tz, tr].forEach((el) => el.addEventListener('blur', validateMoveForm));

$('fillCurrentBtn').addEventListener('click', () => {
  tx.value = lastPos.x;
  ty.value = lastPos.y;
  tz.value = lastPos.z;
  tr.value = lastPos.r;
  validateMoveForm();
});

$('moveForm').addEventListener('submit', (ev) => {
  ev.preventDefault();
  if (!validateMoveForm()) return;
  const payload = {
    x: Number(tx.value),
    y: Number(ty.value),
    z: Number(tz.value),
  };
  if (tr.value !== '') {
    payload.r = Number(tr.value);
  }
  sendCommand('move', payload);
});

// Opt-in Keyboard Jog toggle
const kbdBtn = $('kbdToggleBtn');
kbdBtn.addEventListener('click', () => {
  keyboardArmed = !keyboardArmed;
  kbdBtn.textContent = `Keyboard Jog: ${keyboardArmed ? 'On' : 'Off'}`;
  kbdBtn.setAttribute('aria-pressed', keyboardArmed ? 'true' : 'false');
});

window.addEventListener('keydown', (ev) => {
  if (!keyboardArmed) return;
  const tag = (document.activeElement && document.activeElement.tagName) || '';
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;

  if (ev.code === 'Space') {
    ev.preventDefault();
    sendCommand('stop', {}, false);
    return;
  }
  if (ev.repeat) return;

  const key = ev.key.toLowerCase();
  const map = {
    w: [1, 0, 0],
    arrowup: [1, 0, 0],
    s: [-1, 0, 0],
    arrowdown: [-1, 0, 0],
    a: [0, 1, 0],
    arrowleft: [0, 1, 0],
    d: [0, -1, 0],
    arrowright: [0, -1, 0],
    q: [0, 0, 1],
    pageup: [0, 0, 1],
    e: [0, 0, -1],
    pagedown: [0, 0, -1],
  };
  const vec = map[key];
  if (!vec) return;
  ev.preventDefault();
  sendCommand('jog', {
    dx: vec[0] * jogStepMm,
    dy: vec[1] * jogStepMm,
    dz: vec[2] * jogStepMm,
  });
});

// Lazy-load camera feed inside collapsible drawer
const cameraDrawer = $('cameraDrawer');
const manualCamFeed = $('manualCamFeed');
cameraDrawer.addEventListener('toggle', () => {
  if (cameraDrawer.open) {
    manualCamFeed.src = `/api/video_feed?t=${Date.now()}`;
  } else {
    manualCamFeed.removeAttribute('src');
  }
});

// SSE telemetry + fallback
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

$('simToggleBtn').addEventListener('click', () => {
  demoMode = !demoMode;
  $('simToggleBtn').textContent = `Demo Mode: ${demoMode ? 'On' : 'Off'}`;
  $('simToggleBtn').setAttribute('aria-pressed', demoMode ? 'true' : 'false');
  setError('');
  if (demoMode) {
    addSimLog('Demo Mode enabled (local manual control simulation).');
    renderState(simState);
  } else {
    telemetry.reconnect();
  }
});

window.addEventListener('beforeunload', () => telemetry.close());
