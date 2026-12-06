import { syncFieldValidity } from '/js/api.js';

const REDIRECT_URL = '/admin.html';

const authForm = document.getElementById('authForm');
const userInput = document.getElementById('user');
const passInput = document.getElementById('password');
const userErr = document.getElementById('userErr');
const passErr = document.getElementById('passErr');
const statusMsg = document.getElementById('statusMsg');
const togglePassword = document.getElementById('togglePassword');
const toggleModeBtn = document.getElementById('toggleModeBtn');
const formTitle = document.getElementById('formTitle');
const formSubtitle = document.getElementById('formSubtitle');
const submitBtn = document.getElementById('submitBtn');
const forgotRow = document.getElementById('forgotRow');
const forgotBtn = document.getElementById('forgotBtn');
const forgotDialog = document.getElementById('forgotDialog');
const closeForgotBtn = document.getElementById('closeForgotBtn');
const switchPrompt = document.getElementById('switchPrompt');
const setupBanner = document.getElementById('setupBanner');

let isRegisterMode = false;

async function checkFirstRunSetup() {
  if (!setupBanner) return;
  try {
    const res = await fetch('/api/health', { credentials: 'same-origin' });
    if (!res.ok) return;
    const data = await res.json();
    setupBanner.hidden = data.authConfigured !== false;
  } catch {
    // Ignore transient connectivity errors on initial banner check.
  }
}
checkFirstRunSetup();

function setStatus(text, type = '') {
  statusMsg.textContent = text;
  statusMsg.className = type ? `status-msg ${type}` : 'status-msg';
}

function validateUser() {
  const val = userInput.value.trim();
  const custom = val ? '' : 'Enter a username.';
  return syncFieldValidity(userInput, userErr, custom);
}

function validatePassword() {
  const val = passInput.value;
  let custom = '';
  if (!val) {
    custom = 'Enter a password.';
  } else if (isRegisterMode && val.length < 8) {
    custom = 'Password must be at least 8 characters.';
  }
  return syncFieldValidity(passInput, passErr, custom);
}

userInput.addEventListener('blur', validateUser);
passInput.addEventListener('blur', validatePassword);
userInput.addEventListener('input', () => {
  if (userInput.getAttribute('aria-invalid') === 'true') validateUser();
});
passInput.addEventListener('input', () => {
  if (passInput.getAttribute('aria-invalid') === 'true') validatePassword();
});

togglePassword.addEventListener('click', () => {
  const show = passInput.type === 'password';
  passInput.type = show ? 'text' : 'password';
  togglePassword.setAttribute('aria-pressed', show ? 'true' : 'false');
  togglePassword.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
  togglePassword.textContent = show ? 'Hide' : 'Show';
});

forgotBtn.addEventListener('click', () => {
  if (typeof forgotDialog.showModal === 'function') {
    forgotDialog.showModal();
  }
});

closeForgotBtn.addEventListener('click', () => {
  forgotDialog.close();
});

toggleModeBtn.addEventListener('click', () => {
  isRegisterMode = !isRegisterMode;
  setStatus('');
  authForm.reset();
  userInput.removeAttribute('aria-invalid');
  passInput.removeAttribute('aria-invalid');
  userErr.textContent = '';
  passErr.textContent = '';

  if (isRegisterMode) {
    formTitle.textContent = 'Create Account';
    formSubtitle.textContent = 'Register a new operator username and password.';
    submitBtn.textContent = 'Register';
    passInput.setAttribute('autocomplete', 'new-password');
    forgotRow.hidden = true;
    switchPrompt.textContent = 'Already have an account?';
    toggleModeBtn.textContent = 'Sign In';
  } else {
    formTitle.textContent = 'Welcome';
    formSubtitle.textContent = 'Enter your operator credentials to sign in.';
    submitBtn.textContent = 'Sign In';
    passInput.setAttribute('autocomplete', 'current-password');
    forgotRow.hidden = false;
    switchPrompt.textContent = "Don't have an account?";
    toggleModeBtn.textContent = 'Register';
  }
});

authForm.addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const okUser = validateUser();
  const okPass = validatePassword();
  if (!okUser || !okPass) {
    if (!okUser) userInput.focus();
    else passInput.focus();
    return;
  }

  const username = userInput.value.trim();
  const password = passInput.value;
  const endpoint = isRegisterMode ? '/api/register' : '/api/login';

  submitBtn.disabled = true;
  setStatus('');

  try {
    const res = await fetch(endpoint, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    });

    let data = {};
    try {
      data = await res.json();
    } catch {
      data = {};
    }

    if (!res.ok) {
      setStatus(
        data.detail || (isRegisterMode ? 'Registration failed.' : 'Invalid user or password.'),
        'error'
      );
      return;
    }

    if (isRegisterMode) {
      setStatus('Account registered. Switching to sign in…', 'success');
      window.setTimeout(() => {
        toggleModeBtn.click();
        userInput.value = username;
        setStatus('Account created. Enter your password to sign in.', 'success');
        passInput.focus();
      }, 800);
    } else {
      window.location.href = REDIRECT_URL;
    }
  } catch {
    setStatus('Cannot reach the AgroBotics server.', 'error');
  } finally {
    submitBtn.disabled = false;
  }
});
