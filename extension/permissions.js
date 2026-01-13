const statusEl = document.getElementById('status');

async function requestMicPermission() {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    stream.getTracks().forEach(track => track.stop());

    // Save permission granted
    await chrome.storage.local.set({ includeMic: true, micPermissionGranted: true });

    statusEl.textContent = '✓ Разрешение получено! Окно закроется...';
    statusEl.className = 'status success';

    setTimeout(() => window.close(), 1500);
  } catch (error) {
    console.error('Mic permission error:', error);

    await chrome.storage.local.set({ includeMic: false, micPermissionGranted: false });

    statusEl.textContent = '✗ Доступ запрещён. Закройте окно.';
    statusEl.className = 'status error';
  }
}

requestMicPermission();
