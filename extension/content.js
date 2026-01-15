// Content script - runs on call pages to detect speakers

let detectorManager = null;
let isMonitoring = false;

// Initialize detector
function init() {
  console.log('[Content] Initializing detector...');
  detectorManager = new DetectorManager();
  
  // Auto-detect platform
  const platformInfo = detectorManager.getPlatformInfo();
  
  // Send platform info to background
  chrome.runtime.sendMessage({
    type: 'platform-detected',
    platform: platformInfo
  });

  console.log('[Content] Platform:', platformInfo.platform);
}

// Start monitoring speakers
function startMonitoring() {
  if (isMonitoring) return;
  
  console.log('[Content] Starting speaker monitoring');
  detectorManager.startMonitoring();
  isMonitoring = true;

  // Also send current speaker immediately
  const speaker = detectorManager.getCurrentSpeaker();
  if (speaker) {
    chrome.runtime.sendMessage({
      type: 'speaker-update',
      speaker: speaker
    });
  }
}

// Stop monitoring
function stopMonitoring() {
  if (!isMonitoring) return;
  
  console.log('[Content] Stopping speaker monitoring');
  detectorManager.stopMonitoring();
  isMonitoring = false;
}

// Get most frequent speaker (called when audio chunk is ready)
function getSpeakerForChunk() {
  if (!detectorManager) return null;
  
  const speaker = detectorManager.getMostFrequentSpeaker();
  detectorManager.clearHistory();
  return speaker;
}

// Listen for messages from background
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  switch (message.type) {
    case 'start-speaker-detection':
      startMonitoring();
      sendResponse({ success: true });
      break;
      
    case 'stop-speaker-detection':
      stopMonitoring();
      sendResponse({ success: true });
      break;
      
    case 'get-current-speaker':
      const speaker = detectorManager ? detectorManager.getCurrentSpeaker() : null;
      sendResponse({ speaker: speaker });
      break;
      
    case 'get-speaker-for-chunk':
      const chunkSpeaker = getSpeakerForChunk();
      sendResponse({ speaker: chunkSpeaker });
      break;
      
    case 'get-platform':
      const info = detectorManager ? detectorManager.getPlatformInfo() : { platform: 'unknown', detected: false };
      sendResponse(info);
      break;
  }
  return true; // Keep channel open for async response
});

// Initialize on load
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}

// Re-check platform after navigation (for SPAs)
let lastUrl = location.href;
new MutationObserver(() => {
  const url = location.href;
  if (url !== lastUrl) {
    lastUrl = url;
    init();
  }
}).observe(document, { subtree: true, childList: true });
