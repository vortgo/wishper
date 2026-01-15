// Platform detectors for speaker identification

/**
 * Base detector interface
 */
class PlatformDetector {
  constructor() {
    this.platform = 'unknown';
  }

  /**
   * Check if current page matches this platform
   * @returns {boolean}
   */
  detect() {
    return false;
  }

  /**
   * Get current dominant speaker
   * @returns {{id: string, name: string} | null}
   */
  getCurrentSpeaker() {
    return null;
  }

  /**
   * Start monitoring speaker changes
   * @param {function} callback - Called when speaker changes
   */
  startMonitoring(callback) {
    // Override in subclasses
  }

  /**
   * Stop monitoring
   */
  stopMonitoring() {
    // Override in subclasses
  }
}

/**
 * Jitsi Meet detector (Pachka uses Jitsi)
 */
class JitsiDetector extends PlatformDetector {
  constructor() {
    super();
    this.platform = 'jitsi';
    this.observer = null;
    this.callback = null;
  }

  detect() {
    // Check for Jitsi-specific elements
    return !!(
      document.querySelector('.filmstrip') ||
      document.querySelector('.videocontainer') ||
      document.querySelector('.jitsi-icon')
    );
  }

  getCurrentSpeaker() {
    // Find all participants with audio indicators
    const participants = document.querySelectorAll('.videocontainer');

    let maxOpacity = 0;
    let activeSpeaker = null;

    for (const participant of participants) {
      // Find audio indicator dots
      const audioDots = participant.querySelectorAll('.audiodot-bottom, .audiodot-middle, .audiodot-top');

      if (audioDots.length === 0) continue;

      // Sum up opacity from all dots
      let totalOpacity = 0;
      for (const dot of audioDots) {
        const opacity = parseFloat(dot.style.opacity) || 0;
        totalOpacity += opacity;
      }

      // Track participant with highest audio activity
      if (totalOpacity > maxOpacity && totalOpacity > 0) {
        maxOpacity = totalOpacity;

        // Extract participant info
        const id = participant.id; // e.g., "participant_846e57e3"
        const nameEl = participant.querySelector('.displayname');
        const name = nameEl ? nameEl.textContent.trim() : 'Unknown';

        activeSpeaker = {
          id: id || 'unknown',
          name: name || 'Unknown Speaker',
          platform: 'jitsi',
          audioLevel: totalOpacity
        };
      }
    }

    return activeSpeaker;
  }

  startMonitoring(callback) {
    this.callback = callback;
    
    // Initial call
    const speaker = this.getCurrentSpeaker();
    if (speaker) {
      callback(speaker);
    }

    // Watch for DOM changes to detect speaker switches (style changes for opacity)
    this.observer = new MutationObserver(() => {
      const newSpeaker = this.getCurrentSpeaker();
      if (newSpeaker && this.callback) {
        this.callback(newSpeaker);
      }
    });

    // Observe the filmstrip container for style changes (opacity)
    const filmstrip = document.querySelector('.filmstrip__videos, .filmstrip');
    if (filmstrip) {
      this.observer.observe(filmstrip, {
        attributes: true,
        attributeFilter: ['style', 'class'],  // Watch both style (opacity) and class changes
        subtree: true
      });
    }
  }

  stopMonitoring() {
    if (this.observer) {
      this.observer.disconnect();
      this.observer = null;
    }
    this.callback = null;
  }
}

/**
 * Yandex Telemost detector (placeholder for future)
 */
class TelemostDetector extends PlatformDetector {
  constructor() {
    super();
    this.platform = 'telemost';
  }

  detect() {
    // Check for Telemost-specific elements
    return window.location.hostname.includes('telemost') ||
           window.location.hostname.includes('yandex');
  }

  getCurrentSpeaker() {
    // TODO: Implement Telemost speaker detection
    return null;
  }

  startMonitoring(callback) {
    // TODO: Implement monitoring
  }

  stopMonitoring() {
    // TODO: Implement stop
  }
}

/**
 * Detector manager - auto-detects platform
 */
class DetectorManager {
  constructor() {
    this.detectors = [
      new JitsiDetector(),
      new TelemostDetector()
    ];
    this.activeDetector = null;
    this.speakerHistory = [];
    this.historyInterval = null;
  }

  /**
   * Auto-detect current platform
   * @returns {PlatformDetector | null}
   */
  detectPlatform() {
    for (const detector of this.detectors) {
      if (detector.detect()) {
        console.log('[Detector] Platform detected:', detector.platform);
        this.activeDetector = detector;
        return detector;
      }
    }
    console.log('[Detector] No platform detected');
    return null;
  }

  /**
   * Get current speaker
   */
  getCurrentSpeaker() {
    if (!this.activeDetector) {
      this.detectPlatform();
    }
    return this.activeDetector ? this.activeDetector.getCurrentSpeaker() : null;
  }

  /**
   * Start monitoring and collecting speaker history
   */
  startMonitoring() {
    if (!this.activeDetector) {
      this.detectPlatform();
    }

    if (!this.activeDetector) {
      console.warn('[Detector] No detector available');
      return;
    }

    // Sample speaker every 200ms
    this.historyInterval = setInterval(() => {
      const speaker = this.getCurrentSpeaker();
      if (speaker) {
        this.speakerHistory.push(speaker);
        // Keep last 10 samples (2 seconds)
        if (this.speakerHistory.length > 10) {
          this.speakerHistory.shift();
        }
      }
    }, 200);

    console.log('[Detector] Started monitoring:', this.activeDetector.platform);
  }

  /**
   * Get most frequent speaker from recent history
   */
  getMostFrequentSpeaker() {
    if (this.speakerHistory.length === 0) {
      return this.getCurrentSpeaker();
    }

    // Count frequency
    const frequency = {};
    this.speakerHistory.forEach(speaker => {
      const key = speaker.id;
      frequency[key] = frequency[key] || { count: 0, speaker: speaker };
      frequency[key].count++;
    });

    // Find most frequent
    let maxCount = 0;
    let mostFrequent = null;
    for (const key in frequency) {
      if (frequency[key].count > maxCount) {
        maxCount = frequency[key].count;
        mostFrequent = frequency[key].speaker;
      }
    }

    return mostFrequent;
  }

  /**
   * Clear speaker history (call when sending audio chunk)
   */
  clearHistory() {
    this.speakerHistory = [];
  }

  /**
   * Stop monitoring
   */
  stopMonitoring() {
    if (this.historyInterval) {
      clearInterval(this.historyInterval);
      this.historyInterval = null;
    }
    if (this.activeDetector) {
      this.activeDetector.stopMonitoring();
    }
    this.speakerHistory = [];
    console.log('[Detector] Stopped monitoring');
  }

  /**
   * Get platform info
   */
  getPlatformInfo() {
    if (!this.activeDetector) {
      this.detectPlatform();
    }
    return {
      platform: this.activeDetector ? this.activeDetector.platform : 'unknown',
      detected: !!this.activeDetector
    };
  }
}

// Export for use in content script
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { DetectorManager };
}
