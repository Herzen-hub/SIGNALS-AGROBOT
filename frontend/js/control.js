import {
  apiLogout,
  apiPost,
  connectTelemetry,
  renderActivityLog,
  renderStatusPills,
  syncFieldValidity,
} from '/js/api.js';

const $ = (id) => document.getElementById(id);

const BOUNDS = {
  x: [100, 320],
  y: [-220, 220],
  z: [-60, 150],
  r: [-90, 90],
  radius: [145, 310],
};

const MAP_BASE_X = 24;
const MAP_BASE_Y = 110;
const MAP_SCALE = 0.45;

const WRIST_STEP_DEG = 15;
const HOLD_KEEPALIVE_MS = 400;

let jogMode = 'hold'; // 'hold' | 'step'
let jogStepMm = 10;
let demoMode = false;
let keyboardArmed = false;
let inFlight = false;
let serverBusy = false;
let serverJogAxis = 'idle';

let activeHoldAxis = null;
let activeHoldBtn = null;
let activeKeyCode = null;
let holdKeepaliveTimer = null;
let demoHoldRaf = null;
let demoLastFrameTs = 0;

let lastPos = { x: 240, y: 0, z: 145, r: 0 };
let displayPos = { x: 240, y: 0, z: 145, r: 0 };
let mapRafId = null;
let lastPosesSig = '';
const prefersReducedMotion =
  typeof window !== 'undefined' &&
  window.matchMedia &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches;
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
  jogAxis: 'idle',
  speedRatio: 100,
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
  const locked = !demoMode && (inFlight || (serverBusy && serverJogAxis === 'idle' && !activeHoldAxis));
  document.querySelectorAll('[data-motion-control]').forEach((el) => {
    // Never disable the currently held button mid-gesture, or pointerup will be swallowed.
    if (activeHoldBtn && el === activeHoldBtn) {
      el.disabled = false;
      return;
    }
    el.disabled = Boolean(locked || (activeHoldAxis !== null && el !== activeHoldBtn));
  });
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
  return clamp(MAP_BASE_X + x * MAP_SCALE, 10, 195);
}

function mapY(y) {
  // +Y (robot left) maps upward, -Y (robot right) maps downward at uniform scale.
  return clamp(MAP_BASE_Y - y * MAP_SCALE, 8, 212);
}

function syncMapBounds(bounds) {
  if (!bounds) return;
  BOUNDS.x = [Number(bounds.xMin), Number(bounds.xMax)];
  BOUNDS.y = [Number(bounds.yMin), Number(bounds.yMax)];
  BOUNDS.z = [Number(bounds.zMin), Number(bounds.zMax)];
  BOUNDS.r = [Number(bounds.rMin), Number(bounds.rMax)];
  BOUNDS.radius = [Number(bounds.radiusMin), Number(bounds.radiusMax)];

  const rOut = BOUNDS.radius[1] * MAP_SCALE;
  const rIn = BOUNDS.radius[0] * MAP_SCALE;
  for (const id of ['mapSafeZone', 'mapOuterArc']) {
    const el = $(id);
    if (el) el.setAttribute('r', rOut.toFixed(2));
  }
  for (const id of ['mapInnerMask', 'mapInnerArc']) {
    const el = $(id);
    if (el) el.setAttribute('r', rIn.toFixed(2));
  }
  const clip = $('mapClipRect');
  if (clip) {
    const x1 = MAP_BASE_X + BOUNDS.x[0] * MAP_SCALE;
    const x2 = MAP_BASE_X + BOUNDS.x[1] * MAP_SCALE;
    const y1 = MAP_BASE_Y - BOUNDS.y[1] * MAP_SCALE;
    const y2 = MAP_BASE_Y - BOUNDS.y[0] * MAP_SCALE;
    clip.setAttribute('x', x1.toFixed(2));
    clip.setAttribute('y', y1.toFixed(2));
    clip.setAttribute('width', Math.max(1, x2 - x1).toFixed(2));
    clip.setAttribute('height', Math.max(1, y2 - y1).toFixed(2));
  }
  $('tz').max = String(BOUNDS.z[1]);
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

function drawArmPositionOnMap(pos) {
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
  const zHeight = Math.max(4, zFrac * 164);
  const zTop = 190 - zHeight;
  const zBar = $('mapZBar');
  if (zBar) {
    zBar.setAttribute('y', zTop.toFixed(1));
    zBar.setAttribute('height', zHeight.toFixed(1));
  }
  const reach = Math.hypot(pos.x, pos.y);
  $('mapZText').textContent = `${Math.round(pos.z)}`;
  $('mapCoordBadge').textContent = `Reach ${Math.round(reach)} / ${Math.round(BOUNDS.radius[1])} mm · Z ${Math.round(pos.z)}`;
}

function scheduleMapAnimation() {
  if (prefersReducedMotion) {
    displayPos = { ...lastPos };
    drawArmPositionOnMap(displayPos);
    return;
  }
  if (mapRafId !== null) return;
  const step = () => {
    const alpha = 0.35;
    let moving = false;
    for (const axis of ['x', 'y', 'z', 'r']) {
      const diff = lastPos[axis] - displayPos[axis];
      if (Math.abs(diff) > 0.08) {
        displayPos[axis] += diff * alpha;
        moving = true;
      } else {
        displayPos[axis] = lastPos[axis];
      }
    }
    drawArmPositionOnMap(displayPos);
    if (moving) {
      mapRafId = window.requestAnimationFrame(step);
    } else {
      mapRafId = null;
    }
  };
  mapRafId = window.requestAnimationFrame(step);
}

function updateWorkspaceMap(poses) {
  scheduleMapAnimation();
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
  const sig = JSON.stringify(poses);
  if (sig === lastPosesSig) return;
  lastPosesSig = sig;
  savedPoses = poses;
  $('pose-home').textContent = formatPoseShort(poses.home);
  if (poses.bins) {
    $('pose-small').textContent = formatPoseShort(poses.bins.small);
    $('pose-medium').textContent = formatPoseShort(poses.bins.medium);
    $('pose-large').textContent = formatPoseShort(poses.bins.large);
  }
  updateWorkspaceMap(poses);
}

function renderState(s) {
  serverBusy = Boolean(s.busy);
  serverJogAxis = s.jogAxis || 'idle';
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

  if (s.speedRatio !== undefined && document.activeElement !== $('speedSlider')) {
    $('speedSlider').value = String(s.speedRatio);
    $('speedValue').textContent = `${s.speedRatio}%`;
  }

  if (s.bounds) {
    syncMapBounds(s.bounds);
  }

  if (s.poses) {
    renderSavedPoses(s.poses);
  }

  scheduleMapAnimation();
  renderActivityLog($('log'), s.log);
}

function applyDemoHoldFrame(axis, dtSec) {
  const scale = (simState.speedRatio || 100) / 100;
  const stepLin = 120 * scale * dtSec;
  const stepRot = 90 * scale * dtSec;
  if (axis === 'x+') simState.pos.x = clamp(+(simState.pos.x + stepLin).toFixed(2), ...BOUNDS.x);
  else if (axis === 'x-') simState.pos.x = clamp(+(simState.pos.x - stepLin).toFixed(2), ...BOUNDS.x);
  else if (axis === 'y+') simState.pos.y = clamp(+(simState.pos.y + stepLin).toFixed(2), ...BOUNDS.y);
  else if (axis === 'y-') simState.pos.y = clamp(+(simState.pos.y - stepLin).toFixed(2), ...BOUNDS.y);
  else if (axis === 'z+') simState.pos.z = clamp(+(simState.pos.z + stepLin).toFixed(2), ...BOUNDS.z);
  else if (axis === 'z-') simState.pos.z = clamp(+(simState.pos.z - stepLin).toFixed(2), ...BOUNDS.z);
  else if (axis === 'r+') simState.pos.r = clamp(+(simState.pos.r + stepRot).toFixed(2), ...BOUNDS.r);
  else if (axis === 'r-') simState.pos.r = clamp(+(simState.pos.r - stepRot).toFixed(2), ...BOUNDS.r);
  renderState(simState);
}

function handleSimCommand(path, body) {
  if (path === 'stop') {
    simState.mode = 'idle';
    simState.jogAxis = 'idle';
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
  } else if (path === 'speed') {
    simState.speedRatio = clamp(Number(body.ratio) || 100, 10, 100);
    addSimLog(`Arm speed set to ${simState.speedRatio}% (demo).`);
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

async function startHoldJog(axis, btnEl = null) {
  if (activeHoldAxis === axis) return;
  if (activeHoldAxis !== null) {
    await stopHoldJog();
  }
  setError('');
  activeHoldAxis = axis;
  activeHoldBtn = btnEl;
  if (btnEl) btnEl.classList.add('holding');
  updateMotionLock();

  if (demoMode) {
    simState.mode = 'manual';
    simState.jogAxis = axis;
    addSimLog(`Hold-jog started: ${axis.toUpperCase()} (demo).`);
    demoLastFrameTs = performance.now();
    const loop = (ts) => {
      if (activeHoldAxis !== axis || !demoMode) return;
      const dtSec = Math.min(0.1, Math.max(0.008, (ts - demoLastFrameTs) / 1000));
      demoLastFrameTs = ts;
      applyDemoHoldFrame(axis, dtSec);
      demoHoldRaf = window.requestAnimationFrame(loop);
    };
    demoHoldRaf = window.requestAnimationFrame(loop);
    return;
  }

  const res = await apiPost('jog-hold', { axis, isJoint: false });
  if (!res.ok) {
    if (res.status !== 401) {
      setError(res.error || 'Hold-jog failed.');
    }
    stopHoldJog(false);
    return;
  }

  // Keep server dead-man watchdog alive while held.
  if (activeHoldAxis === axis) {
    holdKeepaliveTimer = window.setInterval(() => {
      if (activeHoldAxis === axis && !demoMode) {
        apiPost('jog-hold', { axis, isJoint: false });
      }
    }, HOLD_KEEPALIVE_MS);
  }
}

async function stopHoldJog(notifyServer = true) {
  if (holdKeepaliveTimer !== null) {
    window.clearInterval(holdKeepaliveTimer);
    holdKeepaliveTimer = null;
  }
  if (demoHoldRaf !== null) {
    window.cancelAnimationFrame(demoHoldRaf);
    demoHoldRaf = null;
  }
  const wasActive = activeHoldAxis !== null;
  if (activeHoldBtn) {
    activeHoldBtn.classList.remove('holding');
  }
  activeHoldAxis = null;
  activeHoldBtn = null;
  activeKeyCode = null;
  updateMotionLock();

  if (!wasActive) return;

  if (demoMode) {
    simState.jogAxis = 'idle';
    renderState(simState);
    return;
  }
  if (notifyServer) {
    await apiPost('jog-hold', { axis: 'idle', isJoint: false });
  }
}

// Mode & Step size pills
document.querySelectorAll('.step-btn').forEach((btn) => {
  btn.addEventListener('click', () => {
    stopHoldJog();
    const val = btn.dataset.step;
    if (val === 'hold') {
      jogMode = 'hold';
      $('stepLabel').textContent = 'Hold to glide';
    } else {
      jogMode = 'step';
      jogStepMm = Number(val) || 10;
      $('stepLabel').textContent = `${jogStepMm} mm steps`;
    }
    document.querySelectorAll('.step-btn').forEach((b) => {
      b.setAttribute('aria-pressed', b === btn ? 'true' : 'false');
    });
  });
});

// Holdable directional buttons (XY, Z, and Wrist R)
document.querySelectorAll('[data-axis]').forEach((btn) => {
  const axis = btn.dataset.axis;

  btn.addEventListener('pointerdown', (ev) => {
    if (ev.button !== 0 || jogMode !== 'hold') return;
    ev.preventDefault();
    try {
      btn.setPointerCapture(ev.pointerId);
    } catch {
      // Fallback if synthetic pointer event has no active capture.
    }
    startHoldJog(axis, btn);
  });

  const endPointerHold = () => {
    if (activeHoldBtn === btn) {
      stopHoldJog();
    }
  };
  btn.addEventListener('pointerup', endPointerHold);
  btn.addEventListener('pointercancel', endPointerHold);
  btn.addEventListener('lostpointercapture', endPointerHold);

  btn.addEventListener('click', () => {
    if (jogMode === 'hold') return;
    if (axis === 'r-') {
      rotateWrist(-WRIST_STEP_DEG);
      return;
    }
    if (axis === 'r+') {
      rotateWrist(WRIST_STEP_DEG);
      return;
    }
    if (btn.dataset.jog) {
      const [sx, sy, sz] = btn.dataset.jog.split(',').map(Number);
      sendCommand('jog', {
        dx: sx * jogStepMm,
        dy: sy * jogStepMm,
        dz: sz * jogStepMm,
      });
    }
  });
});

window.addEventListener('blur', () => stopHoldJog());
document.addEventListener('visibilitychange', () => {
  if (document.hidden) stopHoldJog();
});

$('homeBtn').addEventListener('click', async () => {
  await stopHoldJog();
  sendCommand('home');
});
$('stopBtn').addEventListener('click', async () => {
  await stopHoldJog(false);
  sendCommand('stop', {}, false);
});
$('closeClawBtn').addEventListener('click', () => sendCommand('claw', { closed: true }));
$('openClawBtn').addEventListener('click', () => sendCommand('claw', { closed: false }));

const speedSlider = $('speedSlider');
const speedValue = $('speedValue');
speedSlider.addEventListener('input', () => {
  speedValue.textContent = `${speedSlider.value}%`;
});
speedSlider.addEventListener('change', () => {
  sendCommand('speed', { ratio: Number(speedSlider.value) }, false);
});
$('logoutBtn').addEventListener('click', async () => {
  await stopHoldJog();
  apiLogout();
});

function rotateWrist(deltaDeg) {
  const nextR = clamp(Number(lastPos.r) + deltaDeg, ...BOUNDS.r);
  sendCommand('move', {
    x: lastPos.x,
    y: lastPos.y,
    z: lastPos.z,
    r: nextR,
  });
}

// Saved poses Go & Save Here buttons
document.querySelectorAll('[data-go-pose]').forEach((btn) => {
  btn.addEventListener('click', async () => {
    await stopHoldJog();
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
    await stopHoldJog();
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
  const reach = Math.hypot(Number(tx.value), Number(ty.value));
  const [rMin, rMax] = BOUNDS.radius;
  if (reach < rMin || reach > rMax) {
    moveErr.textContent = `Radial reach ${reach.toFixed(1)}mm must stay within [${rMin}, ${rMax}] mm to avoid joint limits.`;
    return false;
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

$('moveForm').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  if (!validateMoveForm()) return;
  await stopHoldJog();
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

// Opt-in Keyboard Jog toggle (supports continuous hold in Hold mode, single step in Step mode)
const kbdBtn = $('kbdToggleBtn');
kbdBtn.addEventListener('click', () => {
  keyboardArmed = !keyboardArmed;
  if (!keyboardArmed) stopHoldJog();
  kbdBtn.textContent = `Keyboard Jog: ${keyboardArmed ? 'On' : 'Off'}`;
  kbdBtn.setAttribute('aria-pressed', keyboardArmed ? 'true' : 'false');
});

const KEY_AXIS_MAP = {
  w: { axis: 'x+', vec: [1, 0, 0] },
  arrowup: { axis: 'x+', vec: [1, 0, 0] },
  s: { axis: 'x-', vec: [-1, 0, 0] },
  arrowdown: { axis: 'x-', vec: [-1, 0, 0] },
  a: { axis: 'y+', vec: [0, 1, 0] },
  arrowleft: { axis: 'y+', vec: [0, 1, 0] },
  d: { axis: 'y-', vec: [0, -1, 0] },
  arrowright: { axis: 'y-', vec: [0, -1, 0] },
  q: { axis: 'z+', vec: [0, 0, 1] },
  pageup: { axis: 'z+', vec: [0, 0, 1] },
  e: { axis: 'z-', vec: [0, 0, -1] },
  pagedown: { axis: 'z-', vec: [0, 0, -1] },
};

window.addEventListener('keydown', (ev) => {
  if (!keyboardArmed) return;
  const tag = (document.activeElement && document.activeElement.tagName) || '';
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;

  if (ev.code === 'Space') {
    ev.preventDefault();
    stopHoldJog(false);
    sendCommand('stop', {}, false);
    return;
  }
  if (ev.repeat) return;

  const entry = KEY_AXIS_MAP[ev.key.toLowerCase()];
  if (!entry) return;
  ev.preventDefault();

  if (jogMode === 'hold') {
    activeKeyCode = ev.code;
    const matchBtn = document.querySelector(`[data-axis="${entry.axis}"]`);
    startHoldJog(entry.axis, matchBtn);
  } else {
    sendCommand('jog', {
      dx: entry.vec[0] * jogStepMm,
      dy: entry.vec[1] * jogStepMm,
      dz: entry.vec[2] * jogStepMm,
    });
  }
});

window.addEventListener('keyup', (ev) => {
  if (activeKeyCode && ev.code === activeKeyCode) {
    stopHoldJog();
  }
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
  stopHoldJog();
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

window.addEventListener('beforeunload', () => {
  stopHoldJog();
  telemetry.close();
});
