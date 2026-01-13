#!/usr/bin/env python3
"""
Wishper Dashboard - Web UI for monitoring
"""
import os
import asyncio
from pathlib import Path
from datetime import datetime
from typing import Optional
import subprocess

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

# Paths
BASE_DIR = Path(__file__).parent.parent
LOG_DIR = BASE_DIR / "logs"
TRANSCRIPTS_DIR = Path(__file__).parent / "transcripts"

app = FastAPI(title="Wishper Dashboard")


def check_port(port: int) -> bool:
    """Check if a process is listening on port."""
    try:
        result = subprocess.run(
            ["lsof", "-i", f":{port}"],
            capture_output=True,
            timeout=2
        )
        return result.returncode == 0
    except:
        return False


def get_log_tail(log_file: Path, lines: int = 100) -> str:
    """Get last N lines from log file."""
    if not log_file.exists():
        return "Log file not found"

    try:
        result = subprocess.run(
            ["tail", "-n", str(lines), str(log_file)],
            capture_output=True,
            text=True,
            timeout=5
        )
        return result.stdout or "Empty log"
    except Exception as e:
        return f"Error reading log: {e}"


def get_transcripts() -> list:
    """Get list of transcript files."""
    if not TRANSCRIPTS_DIR.exists():
        return []

    transcripts = []
    for f in sorted(TRANSCRIPTS_DIR.glob("*.txt"), key=lambda x: x.stat().st_mtime, reverse=True):
        stat = f.stat()
        transcripts.append({
            "name": f.stem.replace("transcript_", ""),
            "filename": f.name,
            "size": f"{stat.st_size / 1024:.1f} KB",
            "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
        })
    return transcripts[:20]  # Last 20


def get_transcript_content(filename: str) -> Optional[str]:
    """Get transcript file content."""
    filepath = TRANSCRIPTS_DIR / filename
    if not filepath.exists() or not filepath.suffix == ".txt":
        return None
    return filepath.read_text(encoding="utf-8")


# HTML Template
DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Wishper Dashboard</title>
    <style>
        * {
            box-sizing: border-box;
            margin: 0;
            padding: 0;
        }

        :root {
            --bg-primary: #0d1117;
            --bg-secondary: #161b22;
            --bg-tertiary: #21262d;
            --border: #30363d;
            --text-primary: #e6edf3;
            --text-secondary: #8b949e;
            --accent: #58a6ff;
            --success: #3fb950;
            --error: #f85149;
            --warning: #d29922;
        }

        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: var(--bg-primary);
            color: var(--text-primary);
            line-height: 1.5;
            min-height: 100vh;
        }

        .container {
            max-width: 1400px;
            margin: 0 auto;
            padding: 24px;
        }

        header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 32px;
            padding-bottom: 16px;
            border-bottom: 1px solid var(--border);
        }

        .logo {
            display: flex;
            align-items: center;
            gap: 12px;
        }

        .logo h1 {
            font-size: 24px;
            font-weight: 600;
            background: linear-gradient(135deg, var(--accent), #a371f7);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }

        .logo-icon {
            font-size: 28px;
        }

        .status-bar {
            display: flex;
            gap: 24px;
        }

        .status-item {
            display: flex;
            align-items: center;
            gap: 8px;
            font-size: 14px;
        }

        .status-dot {
            width: 10px;
            height: 10px;
            border-radius: 50%;
            animation: pulse 2s infinite;
        }

        .status-dot.online {
            background: var(--success);
            box-shadow: 0 0 8px var(--success);
        }

        .status-dot.offline {
            background: var(--error);
            animation: none;
        }

        @keyframes pulse {
            0%, 100% { opacity: 1; }
            50% { opacity: 0.5; }
        }

        .grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 24px;
        }

        @media (max-width: 1024px) {
            .grid {
                grid-template-columns: 1fr;
            }
        }

        .card {
            background: var(--bg-secondary);
            border: 1px solid var(--border);
            border-radius: 12px;
            overflow: hidden;
        }

        .card-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 16px 20px;
            border-bottom: 1px solid var(--border);
            background: var(--bg-tertiary);
        }

        .card-title {
            font-size: 14px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.5px;
            color: var(--text-secondary);
        }

        .card-body {
            padding: 16px 20px;
        }

        .log-viewer {
            height: 300px;
            overflow-y: auto;
            font-family: 'SF Mono', Monaco, monospace;
            font-size: 12px;
            line-height: 1.6;
            background: var(--bg-primary);
            padding: 12px;
            border-radius: 8px;
            white-space: pre-wrap;
            word-break: break-all;
            color: var(--text-secondary);
        }

        .log-viewer::-webkit-scrollbar {
            width: 8px;
        }

        .log-viewer::-webkit-scrollbar-track {
            background: var(--bg-primary);
        }

        .log-viewer::-webkit-scrollbar-thumb {
            background: var(--border);
            border-radius: 4px;
        }

        .transcripts-card {
            grid-column: 1 / -1;
        }

        .transcript-list {
            display: grid;
            gap: 8px;
            max-height: 400px;
            overflow-y: auto;
        }

        .transcript-item {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 12px 16px;
            background: var(--bg-tertiary);
            border-radius: 8px;
            cursor: pointer;
            transition: all 0.2s;
        }

        .transcript-item:hover {
            background: var(--border);
            transform: translateX(4px);
        }

        .transcript-name {
            font-weight: 500;
            color: var(--text-primary);
        }

        .transcript-meta {
            display: flex;
            gap: 16px;
            font-size: 12px;
            color: var(--text-secondary);
        }

        .btn {
            padding: 8px 16px;
            border: none;
            border-radius: 6px;
            font-size: 12px;
            font-weight: 500;
            cursor: pointer;
            transition: all 0.2s;
        }

        .btn-primary {
            background: var(--accent);
            color: #fff;
        }

        .btn-primary:hover {
            opacity: 0.9;
        }

        .btn-ghost {
            background: transparent;
            color: var(--text-secondary);
            border: 1px solid var(--border);
        }

        .btn-ghost:hover {
            background: var(--bg-tertiary);
            color: var(--text-primary);
        }

        /* Modal */
        .modal {
            display: none;
            position: fixed;
            inset: 0;
            background: rgba(0, 0, 0, 0.8);
            z-index: 1000;
            padding: 40px;
            overflow-y: auto;
        }

        .modal.active {
            display: block;
        }

        .modal-content {
            max-width: 900px;
            margin: 0 auto;
            background: var(--bg-secondary);
            border: 1px solid var(--border);
            border-radius: 12px;
            overflow: hidden;
        }

        .modal-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 16px 24px;
            border-bottom: 1px solid var(--border);
            background: var(--bg-tertiary);
        }

        .modal-title {
            font-size: 16px;
            font-weight: 600;
        }

        .modal-close {
            background: none;
            border: none;
            font-size: 24px;
            color: var(--text-secondary);
            cursor: pointer;
        }

        .modal-close:hover {
            color: var(--text-primary);
        }

        .modal-body {
            padding: 24px;
            max-height: 70vh;
            overflow-y: auto;
            font-size: 14px;
            line-height: 1.8;
            white-space: pre-wrap;
        }

        .empty-state {
            text-align: center;
            padding: 48px;
            color: var(--text-secondary);
        }

        .refresh-btn {
            display: flex;
            align-items: center;
            gap: 6px;
        }

        .spin {
            animation: spin 1s linear infinite;
        }

        @keyframes spin {
            from { transform: rotate(0deg); }
            to { transform: rotate(360deg); }
        }
    </style>
</head>
<body>
    <div class="container">
        <header>
            <div class="logo">
                <span class="logo-icon">🎙️</span>
                <h1>Wishper Dashboard</h1>
            </div>
            <div class="status-bar">
                <div class="status-item">
                    <span class="status-dot" id="whisperStatus"></span>
                    <span>Whisper Server</span>
                </div>
                <div class="status-item">
                    <span class="status-dot" id="pythonStatus"></span>
                    <span>Python Server</span>
                </div>
            </div>
        </header>

        <div class="grid">
            <div class="card">
                <div class="card-header">
                    <span class="card-title">📝 Whisper Server Log</span>
                    <button class="btn btn-ghost refresh-btn" onclick="refreshLogs()">
                        <span id="refreshIcon">↻</span> Refresh
                    </button>
                </div>
                <div class="card-body">
                    <div class="log-viewer" id="whisperLog">Loading...</div>
                </div>
            </div>

            <div class="card">
                <div class="card-header">
                    <span class="card-title">🐍 Python Server Log</span>
                </div>
                <div class="card-body">
                    <div class="log-viewer" id="pythonLog">Loading...</div>
                </div>
            </div>

            <div class="card transcripts-card">
                <div class="card-header">
                    <span class="card-title">📄 Транскрипции</span>
                    <span id="transcriptCount" style="color: var(--text-secondary); font-size: 12px;"></span>
                </div>
                <div class="card-body">
                    <div class="transcript-list" id="transcriptList">
                        <div class="empty-state">Loading...</div>
                    </div>
                </div>
            </div>
        </div>
    </div>

    <!-- Modal for viewing transcript -->
    <div class="modal" id="transcriptModal">
        <div class="modal-content">
            <div class="modal-header">
                <span class="modal-title" id="modalTitle">Transcript</span>
                <button class="modal-close" onclick="closeModal()">&times;</button>
            </div>
            <div class="modal-body" id="modalBody"></div>
        </div>
    </div>

    <script>
        async function fetchStatus() {
            try {
                const res = await fetch('/api/status');
                const data = await res.json();

                document.getElementById('whisperStatus').className =
                    'status-dot ' + (data.whisper ? 'online' : 'offline');
                document.getElementById('pythonStatus').className =
                    'status-dot ' + (data.python ? 'online' : 'offline');
            } catch (e) {
                console.error('Status fetch error:', e);
            }
        }

        async function fetchLogs() {
            try {
                const res = await fetch('/api/logs');
                const data = await res.json();

                document.getElementById('whisperLog').textContent = data.whisper;
                document.getElementById('pythonLog').textContent = data.python;

                // Auto-scroll to bottom
                document.querySelectorAll('.log-viewer').forEach(el => {
                    el.scrollTop = el.scrollHeight;
                });
            } catch (e) {
                console.error('Logs fetch error:', e);
            }
        }

        async function fetchTranscripts() {
            try {
                const res = await fetch('/api/transcripts');
                const data = await res.json();

                const container = document.getElementById('transcriptList');
                document.getElementById('transcriptCount').textContent = `${data.length} файлов`;

                if (data.length === 0) {
                    container.innerHTML = '<div class="empty-state">Нет транскрипций</div>';
                    return;
                }

                container.innerHTML = data.map(t => `
                    <div class="transcript-item" onclick="openTranscript('${t.filename}', '${t.name}')">
                        <span class="transcript-name">${t.name}</span>
                        <div class="transcript-meta">
                            <span>${t.size}</span>
                            <span>${t.modified}</span>
                        </div>
                    </div>
                `).join('');
            } catch (e) {
                console.error('Transcripts fetch error:', e);
            }
        }

        async function openTranscript(filename, name) {
            try {
                const res = await fetch(`/api/transcript/${filename}`);
                const data = await res.json();

                document.getElementById('modalTitle').textContent = name;
                document.getElementById('modalBody').textContent = data.content;
                document.getElementById('transcriptModal').classList.add('active');
            } catch (e) {
                console.error('Transcript fetch error:', e);
            }
        }

        function closeModal() {
            document.getElementById('transcriptModal').classList.remove('active');
        }

        async function refreshLogs() {
            const icon = document.getElementById('refreshIcon');
            icon.classList.add('spin');
            await fetchLogs();
            await fetchStatus();
            setTimeout(() => icon.classList.remove('spin'), 500);
        }

        // Close modal on escape
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') closeModal();
        });

        // Close modal on backdrop click
        document.getElementById('transcriptModal').addEventListener('click', (e) => {
            if (e.target.classList.contains('modal')) closeModal();
        });

        // Initial load
        fetchStatus();
        fetchLogs();
        fetchTranscripts();

        // Auto-refresh every 5 seconds
        setInterval(() => {
            fetchStatus();
            fetchLogs();
        }, 5000);

        // Refresh transcripts every 30 seconds
        setInterval(fetchTranscripts, 30000);
    </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
async def dashboard():
    """Serve dashboard HTML."""
    return DASHBOARD_HTML


@app.get("/api/status")
async def status():
    """Get services status."""
    return {
        "whisper": check_port(8178),
        "python": check_port(9847)
    }


@app.get("/api/logs")
async def logs():
    """Get log tails."""
    return {
        "whisper": get_log_tail(LOG_DIR / "whisper-server.log"),
        "python": get_log_tail(LOG_DIR / "python-server.log")
    }


@app.get("/api/transcripts")
async def transcripts():
    """Get list of transcripts."""
    return get_transcripts()


@app.get("/api/transcript/{filename}")
async def transcript(filename: str):
    """Get transcript content."""
    content = get_transcript_content(filename)
    if content is None:
        return JSONResponse({"error": "Not found"}, status_code=404)
    return {"content": content}


if __name__ == "__main__":
    print("🎙️ Wishper Dashboard")
    print("   http://localhost:9849")
    print()
    uvicorn.run(app, host="127.0.0.1", port=9849, log_level="warning")
