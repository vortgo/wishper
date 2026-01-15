// DOM elements
const serverStatus = document.getElementById('serverStatus');
const serverStatusText = document.getElementById('serverStatusText');
const tabTitle = document.getElementById('tabTitle');
const timer = document.getElementById('timer');
const startBtn = document.getElementById('startBtn');
const stopBtn = document.getElementById('stopBtn');
const transcriptPreview = document.getElementById('transcriptPreview');
const lastTranscript = document.getElementById('lastTranscript');
const errorMessage = document.getElementById('errorMessage');
const filenameInfo = document.getElementById('filenameInfo');
const filename = document.getElementById('filename');
const includeMicCheckbox = document.getElementById('includeMic');
const platformInfo = document.getElementById('platformInfo');
const platformName = document.getElementById('platformName');
const speakerInfo = document.getElementById('speakerInfo');
const currentSpeaker = document.getElementById('currentSpeaker');

let timerInterval = null;
let speakerUpdateInterval = null;

// Initialize popup
async function init() {
  // Get current tab info
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab) {
    tabTitle.textContent = tab.title || 'Unknown';
  }

  // Load saved mic setting
  const settings = await chrome.storage.local.get(['includeMic']);
  includeMicCheckbox.checked = settings.includeMic || false;

  // Get recording state from background
  const state = await chrome.runtime.sendMessage({ type: 'getState' });
  updateUI(state);

  // Get platform info from content script
  await updatePlatformInfo(tab.id);

  // Listen for state updates
  chrome.runtime.onMessage.addListener((message) => {
    if (message.type === 'stateUpdate') {
      updateUI(message.state);
    } else if (message.type === 'transcript') {
      showTranscript(message.text);
    } else if (message.type === 'error') {
      showError(message.message);
    }
  });
}

function updateUI(state) {
  // Update server status
  serverStatus.className = 'status-dot ' + (state.connected ? 'connected' : 'disconnected');
  serverStatusText.textContent = state.connected ? 'Подключено' : 'Отключено';

  // Update buttons
  if (state.recording) {
    startBtn.classList.add('hidden');
    stopBtn.classList.remove('hidden');
    document.body.classList.add('recording');
    startTimer(state.startTime);
  } else {
    startBtn.classList.remove('hidden');
    stopBtn.classList.add('hidden');
    document.body.classList.remove('recording');
    stopTimer();
  }

  // Update filename
  if (state.filename) {
    filenameInfo.classList.remove('hidden');
    filename.textContent = state.filename;
  } else {
    filenameInfo.classList.add('hidden');
  }

  // Enable/disable start button based on connection
  startBtn.disabled = !state.connected && !state.recording;

  // Clear error if connected
  if (state.connected) {
    hideError();
  }

  // Update speaker monitoring
  if (state.recording) {
    startSpeakerMonitoring();
  } else {
    stopSpeakerMonitoring();
  }
}

async function updatePlatformInfo(tabId) {
  try {
    const response = await chrome.tabs.sendMessage(tabId, { type: 'get-platform' });

    if (response && response.detected) {
      platformName.textContent = response.platform.charAt(0).toUpperCase() + response.platform.slice(1);
      platformInfo.style.display = 'block';
    } else {
      platformName.textContent = '-';
      platformInfo.style.display = 'none';
    }
  } catch (error) {
    console.log('No platform detected:', error);
    platformName.textContent = '-';
    platformInfo.style.display = 'none';
  }
}

async function updateSpeaker() {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab) return;

    const response = await chrome.tabs.sendMessage(tab.id, { type: 'get-current-speaker' });

    if (response && response.speaker) {
      currentSpeaker.textContent = response.speaker.name;
      speakerInfo.style.display = 'block';
    } else {
      currentSpeaker.textContent = '-';
    }
  } catch (error) {
    currentSpeaker.textContent = '-';
  }
}

function startSpeakerMonitoring() {
  if (speakerUpdateInterval) return;

  // Update speaker every second
  speakerUpdateInterval = setInterval(updateSpeaker, 1000);
  updateSpeaker(); // Initial update
  speakerInfo.style.display = 'block';
}

function stopSpeakerMonitoring() {
  if (speakerUpdateInterval) {
    clearInterval(speakerUpdateInterval);
    speakerUpdateInterval = null;
  }
  currentSpeaker.textContent = '-';
  speakerInfo.style.display = 'none';
}

function startTimer(startTime) {
  if (timerInterval) return;

  const start = startTime ? new Date(startTime) : new Date();

  timerInterval = setInterval(() => {
    const elapsed = Math.floor((Date.now() - start.getTime()) / 1000);
    const minutes = Math.floor(elapsed / 60);
    const seconds = elapsed % 60;
    timer.textContent = `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
  }, 1000);
}

function stopTimer() {
  if (timerInterval) {
    clearInterval(timerInterval);
    timerInterval = null;
  }
  timer.textContent = '00:00';
}

function showTranscript(text) {
  transcriptPreview.classList.remove('hidden');
  lastTranscript.textContent = text;
}

function showError(message) {
  errorMessage.textContent = message;
  errorMessage.classList.remove('hidden');
  serverStatus.className = 'status-dot error';
}

function hideError() {
  errorMessage.classList.add('hidden');
}

// Event handlers
includeMicCheckbox.addEventListener('change', async () => {
  if (includeMicCheckbox.checked) {
    // Check if we already have permission
    const settings = await chrome.storage.local.get(['micPermissionGranted']);

    if (!settings.micPermissionGranted) {
      // Open permissions page to request mic access
      chrome.tabs.create({
        url: chrome.runtime.getURL('permissions.html'),
        active: true
      });
      // Reset checkbox - will be updated when permission is granted
      includeMicCheckbox.checked = false;
      return;
    }

    await chrome.storage.local.set({ includeMic: true });
  } else {
    await chrome.storage.local.set({ includeMic: false });
  }
});

startBtn.addEventListener('click', async () => {
  startBtn.disabled = true;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });

  try {
    await chrome.runtime.sendMessage({
      type: 'startRecording',
      tabId: tab.id,
      title: tab.title,
      url: tab.url,
      includeMic: includeMicCheckbox.checked
    });
  } catch (error) {
    showError('Failed to start recording: ' + error.message);
    startBtn.disabled = false;
  }
});

stopBtn.addEventListener('click', async () => {
  stopBtn.disabled = true;

  try {
    await chrome.runtime.sendMessage({ type: 'stopRecording' });
  } catch (error) {
    showError('Failed to stop recording: ' + error.message);
  }

  stopBtn.disabled = false;
});

// Initialize
init();
