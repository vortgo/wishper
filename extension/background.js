// State
let state = {
  recording: false,
  connected: false,
  startTime: null,
  filename: null,
  tabId: null
};

let websocket = null;
let audioQueue = [];  // Buffer audio while disconnected
const MAX_QUEUE_SIZE = 100;  // Max ~100 seconds of audio
let keepAliveInterval = null;  // Keep service worker alive

const WS_URL = 'ws://localhost:9847';
const RECONNECT_INTERVAL = 1000;  // Quick reconnect
const KEEP_ALIVE_INTERVAL = 20000;  // Send ping every 20 seconds
const OFFSCREEN_DOCUMENT_PATH = 'offscreen.html';

// Check if offscreen document exists
async function hasOffscreenDocument() {
  const contexts = await chrome.runtime.getContexts({
    contextTypes: ['OFFSCREEN_DOCUMENT'],
    documentUrls: [chrome.runtime.getURL(OFFSCREEN_DOCUMENT_PATH)]
  });
  return contexts.length > 0;
}

// Create offscreen document
async function setupOffscreenDocument() {
  if (await hasOffscreenDocument()) {
    return;
  }

  await chrome.offscreen.createDocument({
    url: OFFSCREEN_DOCUMENT_PATH,
    reasons: ['USER_MEDIA'],
    justification: 'Recording audio from tab'
  });
}

// Close offscreen document
async function closeOffscreenDocument() {
  if (await hasOffscreenDocument()) {
    await chrome.offscreen.closeDocument();
  }
}

// Initialize WebSocket connection
function connectWebSocket() {
  if (websocket && websocket.readyState === WebSocket.OPEN) {
    return Promise.resolve();
  }

  return new Promise((resolve, reject) => {
    websocket = new WebSocket(WS_URL);

    websocket.onopen = () => {
      console.log('WebSocket connected');
      state.connected = true;
      broadcastState();

      // Send any queued audio
      if (audioQueue.length > 0) {
        console.log(`Sending ${audioQueue.length} queued audio chunks`);
        audioQueue.forEach(data => {
          websocket.send(JSON.stringify({
            type: 'audio',
            data: data
          }));
        });
        audioQueue = [];
      }

      resolve();
    };

    websocket.onclose = () => {
      console.log('WebSocket disconnected');
      state.connected = false;
      websocket = null;
      broadcastState();

      // Stop keep-alive
      if (keepAliveInterval) {
        clearInterval(keepAliveInterval);
        keepAliveInterval = null;
      }

      // Always try to reconnect
      setTimeout(connectWebSocket, RECONNECT_INTERVAL);
    };

    websocket.onerror = (error) => {
      console.error('WebSocket error:', error);
      state.connected = false;
      broadcastState();
      reject(error);
    };

    websocket.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        handleServerMessage(data);
      } catch (e) {
        console.error('Failed to parse server message:', e);
      }
    };
  });
}

function handleServerMessage(data) {
  switch (data.type) {
    case 'started':
      state.filename = data.filename;
      broadcastState();
      break;

    case 'transcript':
      chrome.runtime.sendMessage({
        type: 'transcript',
        text: data.text,
        time: data.time
      }).catch(() => {});
      break;

    case 'error':
      chrome.runtime.sendMessage({
        type: 'error',
        message: data.message
      }).catch(() => {});
      break;
  }
}

function broadcastState() {
  chrome.runtime.sendMessage({
    type: 'stateUpdate',
    state: state
  }).catch(() => {});
}

async function startRecording(tabId, title, url, includeMic = false) {
  try {
    // Connect to WebSocket
    await connectWebSocket();

    // Start keep-alive to prevent service worker from sleeping
    if (keepAliveInterval) {
      clearInterval(keepAliveInterval);
    }
    keepAliveInterval = setInterval(() => {
      if (websocket && websocket.readyState === WebSocket.OPEN) {
        websocket.send(JSON.stringify({ type: 'ping' }));
      }
    }, KEEP_ALIVE_INTERVAL);

    // Send start message to server
    websocket.send(JSON.stringify({
      type: 'start',
      title: title,
      url: url,
      timestamp: new Date().toISOString()
    }));

    // Get stream ID for the tab
    const streamId = await chrome.tabCapture.getMediaStreamId({
      targetTabId: tabId
    });

    // Setup offscreen document
    await setupOffscreenDocument();

    // Start speaker detection in content script
    try {
      await chrome.tabs.sendMessage(tabId, { type: 'start-speaker-detection' });
      console.log('Speaker detection started');
    } catch (error) {
      console.warn('Could not start speaker detection:', error);
    }

    // Start capture in offscreen document
    const response = await chrome.runtime.sendMessage({
      target: 'offscreen',
      type: 'start-capture',
      streamId: streamId,
      includeMic: includeMic,
      tabId: tabId  // Pass tabId so offscreen can request speaker info
    });

    if (!response.success) {
      throw new Error(response.error || 'Failed to start capture');
    }

    // Update state
    state.recording = true;
    state.startTime = new Date().toISOString();
    state.tabId = tabId;
    broadcastState();

    console.log('Recording started for tab:', tabId);
  } catch (error) {
    console.error('Failed to start recording:', error);
    // Cleanup on error
    await closeOffscreenDocument();
    throw error;
  }
}

async function stopRecording() {
  try {
    // Stop keep-alive
    if (keepAliveInterval) {
      clearInterval(keepAliveInterval);
      keepAliveInterval = null;
      console.log('Keep-alive stopped');
    }

    // Stop speaker detection in content script
    if (state.tabId) {
      try {
        await chrome.tabs.sendMessage(state.tabId, { type: 'stop-speaker-detection' });
        console.log('Speaker detection stopped');
      } catch (error) {
        console.warn('Could not stop speaker detection:', error);
      }
    }

    // Stop capture in offscreen document
    await chrome.runtime.sendMessage({
      target: 'offscreen',
      type: 'stop-capture'
    }).catch(() => {});

    // Close offscreen document
    await closeOffscreenDocument();

    // Send any remaining queued audio before stop
    if (websocket && websocket.readyState === WebSocket.OPEN) {
      if (audioQueue.length > 0) {
        console.log(`Sending ${audioQueue.length} remaining queued chunks`);
        audioQueue.forEach(data => {
          websocket.send(JSON.stringify({
            type: 'audio',
            data: data
          }));
        });
      }
      websocket.send(JSON.stringify({ type: 'stop' }));
    }

    // Clear queue
    audioQueue = [];

    // Update state
    state.recording = false;
    state.startTime = null;
    state.tabId = null;
    state.filename = null;
    broadcastState();

    console.log('Recording stopped');
  } catch (error) {
    console.error('Failed to stop recording:', error);
  }
}

// Message handler
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  // Handle request for speaker info from offscreen
  if (message.type === 'get-speaker-for-chunk') {
    if (state.tabId) {
      chrome.tabs.sendMessage(state.tabId, { type: 'get-speaker-for-chunk' })
        .then(response => sendResponse(response))
        .catch(error => {
          console.warn('Failed to get speaker:', error);
          sendResponse({ speaker: null });
        });
      return true; // Keep channel open for async response
    } else {
      sendResponse({ speaker: null });
    }
    return true;
  }

  // Handle audio data from offscreen document
  if (message.type === 'audio-data') {
    const audioMessage = {
      type: 'audio',
      data: message.data,
      timestamp: message.timestamp || Date.now(),
      speaker: message.speaker || null
    };

    if (websocket && websocket.readyState === WebSocket.OPEN) {
      websocket.send(JSON.stringify(audioMessage));
    } else if (state.recording) {
      // Buffer audio while disconnected (during active recording)
      audioQueue.push(audioMessage);
      if (audioQueue.length > MAX_QUEUE_SIZE) {
        audioQueue.shift();  // Remove oldest
        console.warn('Audio queue overflow, dropping oldest chunk');
      }
      console.log(`Queued audio chunk (${audioQueue.length} in queue)`);
    }
    return;
  }

  if (message.type === 'capture-error') {
    console.error('Capture error:', message.error);
    stopRecording();
    return;
  }

  switch (message.type) {
    case 'getState':
      sendResponse(state);
      break;

    case 'startRecording':
      startRecording(message.tabId, message.title, message.url, message.includeMic)
        .then(() => sendResponse({ success: true }))
        .catch(error => sendResponse({ success: false, error: error.message }));
      return true;

    case 'stopRecording':
      stopRecording()
        .then(() => sendResponse({ success: true }))
        .catch(error => sendResponse({ success: false, error: error.message }));
      return true;
  }
});

// Handle tab close
chrome.tabs.onRemoved.addListener((tabId) => {
  if (state.recording && state.tabId === tabId) {
    console.log('Recording tab closed, stopping recording');
    stopRecording();
  }
});

// Initial connection
connectWebSocket().catch(() => {
  console.log('Initial connection failed, will retry...');
});
