# Wishper

Real-time audio transcription from browser tabs using Whisper.

![Dashboard](https://img.shields.io/badge/Dashboard-Web_UI-blue)
![Platform](https://img.shields.io/badge/Platform-macOS-lightgrey)
![License](https://img.shields.io/badge/License-MIT-green)

## Features

- **Real-time transcription** — transcribe audio from any browser tab
- **Chrome extension** — simple UI to start/stop recording
- **Microphone support** — optionally record your voice too
- **Web dashboard** — monitor services, view logs and transcripts
- **Metal acceleration** — fast inference on Apple Silicon (M1/M2/M3)
- **Spotlight integration** — start/stop via macOS Spotlight

## Architecture

```
┌─────────────────┐     WebSocket      ┌─────────────────┐
│ Chrome Extension│ ◄──────────────────► Python Server   │
│ (Audio Capture) │     ws://9847      │ (VAD + Buffer)  │
└─────────────────┘                    └────────┬────────┘
                                                │ HTTP
                                                ▼
                                       ┌─────────────────┐
                                       │ Whisper.cpp     │
                                       │ (Transcription) │
                                       │ :8178           │
                                       └─────────────────┘
```

## Requirements

- macOS (tested on Apple Silicon M3)
- Python 3.11+
- FFmpeg (`brew install ffmpeg`)
- Chrome/Chromium browser

## Installation

### 1. Clone repository

```bash
git clone https://github.com/vortgo/wishper.git
cd wishper
```

### 2. Clone and build whisper.cpp

```bash
git clone https://github.com/ggerganov/whisper.cpp.git
cd whisper.cpp
cmake -B build -DWHISPER_METAL=ON
cmake --build build --config Release
cd ..
```

### 3. Download Whisper model

```bash
cd whisper.cpp
bash ./models/download-ggml-model.sh large-v3
cd ..
```

### 4. Setup Python environment

```bash
cd server
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 5. Install Chrome extension

1. Open `chrome://extensions/`
2. Enable "Developer mode"
3. Click "Load unpacked"
4. Select the `extension/` folder

## Usage

### Start services

```bash
./start.sh
```

Or use Spotlight: type "Wishper Start"

This will:
- Start Whisper server (port 8178)
- Start Python WebSocket server (port 9847)
- Start Dashboard (port 9849)
- Open Dashboard in browser

### Stop services

```bash
./stop.sh
```

Or use Spotlight: type "Wishper Stop"

### Record audio

1. Open any tab with audio (YouTube, Meet, etc.)
2. Click the Wishper extension icon
3. Toggle "Record microphone" if needed
4. Click "Start recording"
5. Transcription appears in real-time
6. Click "Stop" when done

### View transcripts

- Open Dashboard: http://localhost:9849
- Or find files in `server/transcripts/`

## Configuration

Edit `server/transcriber.py` to adjust:

```python
CONFIG = {
    "sample_rate": 16000,
    "whisper_server_url": "http://localhost:8178/inference",
    "whisper_model_path": "../whisper.cpp/models/ggml-large-v3.bin",
    # VAD settings
    "min_speech_duration_ms": 2500,
    "max_speech_duration_ms": 15000,
    "silence_duration_ms": 1500,
    ...
}
```

## Project Structure

```
wishper/
├── extension/           # Chrome extension
│   ├── manifest.json
│   ├── popup.html/js    # Extension UI
│   ├── background.js    # WebSocket client
│   ├── offscreen.js     # Audio capture
│   └── permissions.html # Mic permission page
├── server/
│   ├── server.py        # WebSocket server
│   ├── transcriber.py   # VAD + Whisper integration
│   ├── audio_utils.py   # FFmpeg streaming decoder
│   ├── dashboard.py     # Web UI
│   └── requirements.txt
├── whisper.cpp/         # Whisper.cpp (clone separately)
├── start.sh             # Start all services
├── stop.sh              # Stop all services
└── README.md
```

## Ports

| Service | Port |
|---------|------|
| Whisper server | 8178 |
| WebSocket server | 9847 |
| Dashboard | 9849 |

## Troubleshooting

### FFmpeg not found

Make sure FFmpeg is installed and path is correct in `audio_utils.py`:
```python
FFMPEG_PATH = "/opt/homebrew/bin/ffmpeg"  # Adjust for your system
```

### Extension not connecting

Check that Python server is running:
```bash
lsof -i :9847
```

### Slow transcription

- Ensure Metal is enabled in whisper.cpp build
- Check `whisper-server.log` for performance stats

## License

MIT License — see [LICENSE](LICENSE)

## Acknowledgments

- [whisper.cpp](https://github.com/ggerganov/whisper.cpp) — Fast Whisper inference
- [Silero VAD](https://github.com/snakers4/silero-vad) — Voice activity detection
