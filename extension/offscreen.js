// Offscreen document for audio capture
let mediaRecorder = null;
let tabStream = null;
let micStream = null;
let audioContext = null;
let tabSourceNode = null;
let micSourceNode = null;
let destinationNode = null;
let recordingTabId = null;
let currentSpeaker = null;

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message.target !== 'offscreen') return;

  switch (message.type) {
    case 'start-capture':
      recordingTabId = message.tabId;
      startCapture(message.streamId, message.includeMic)
        .then(() => sendResponse({ success: true }))
        .catch(error => sendResponse({ success: false, error: error.message }));
      return true;

    case 'stop-capture':
      stopCapture();
      sendResponse({ success: true });
      break;
  }
});

async function startCapture(streamId, includeMic = false) {
  try {
    // Get tab audio stream
    tabStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        mandatory: {
          chromeMediaSource: 'tab',
          chromeMediaSourceId: streamId
        }
      },
      video: false
    });

    if (!tabStream) {
      throw new Error('Failed to get tab media stream');
    }

    // Create AudioContext for mixing
    audioContext = new AudioContext();

    // Create source node from tab stream
    tabSourceNode = audioContext.createMediaStreamSource(tabStream);

    // Connect tab audio to speakers so user can hear it
    tabSourceNode.connect(audioContext.destination);

    // Create destination for recording (mixed audio)
    destinationNode = audioContext.createMediaStreamDestination();

    // Connect tab audio to recording destination
    tabSourceNode.connect(destinationNode);

    // If mic is enabled, get mic stream and mix it
    if (includeMic) {
      try {
        micStream = await navigator.mediaDevices.getUserMedia({
          audio: {
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true
          },
          video: false
        });

        if (micStream) {
          micSourceNode = audioContext.createMediaStreamSource(micStream);
          // Connect mic to recording destination (mixed with tab audio)
          micSourceNode.connect(destinationNode);
          console.log('Microphone added to recording');
        }
      } catch (micError) {
        console.warn('Could not access microphone:', micError);
        // Continue without mic - tab audio will still be recorded
      }
    }

    // Create MediaRecorder with the mixed stream
    mediaRecorder = new MediaRecorder(destinationNode.stream, {
      mimeType: 'audio/webm;codecs=opus',
      audioBitsPerSecond: 64000
    });

    mediaRecorder.ondataavailable = async (event) => {
      if (event.data.size > 0) {
        // Get speaker info for this chunk
        let speaker = null;
        if (recordingTabId) {
          try {
            const response = await chrome.runtime.sendMessage({
              type: 'get-speaker-for-chunk'
            });
            speaker = response ? response.speaker : null;
          } catch (error) {
            console.warn('[Offscreen] Could not get speaker:', error);
          }
        }

        // Convert blob to base64 and send to background
        const reader = new FileReader();
        reader.onload = () => {
          const base64 = reader.result.split(',')[1];
          chrome.runtime.sendMessage({
            type: 'audio-data',
            data: base64,
            timestamp: Date.now(),
            speaker: speaker
          });
        };
        reader.readAsDataURL(event.data);
      }
    };

    mediaRecorder.onerror = (error) => {
      console.error('MediaRecorder error:', error);
      chrome.runtime.sendMessage({ type: 'capture-error', error: error.message });
    };

    mediaRecorder.onstop = () => {
      console.log('MediaRecorder stopped');
    };

    // Start recording with 1 second chunks
    mediaRecorder.start(1000);
    console.log('Capture started' + (includeMic ? ' with microphone' : ''));

  } catch (error) {
    console.error('Failed to start capture:', error);
    throw error;
  }
}

function stopCapture() {
  if (mediaRecorder && mediaRecorder.state !== 'inactive') {
    mediaRecorder.stop();
  }
  mediaRecorder = null;
  recordingTabId = null;
  currentSpeaker = null;

  if (tabSourceNode) {
    tabSourceNode.disconnect();
    tabSourceNode = null;
  }

  if (micSourceNode) {
    micSourceNode.disconnect();
    micSourceNode = null;
  }

  if (destinationNode) {
    destinationNode = null;
  }

  if (audioContext) {
    audioContext.close();
    audioContext = null;
  }

  if (tabStream) {
    tabStream.getTracks().forEach(track => track.stop());
    tabStream = null;
  }

  if (micStream) {
    micStream.getTracks().forEach(track => track.stop());
    micStream = null;
  }

  console.log('Capture stopped');
}
