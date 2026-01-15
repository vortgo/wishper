#!/usr/bin/env python3
"""
WebSocket server for real-time audio transcription
"""
import asyncio
import json
import base64
import logging
import signal
import sys
from datetime import datetime
from typing import Optional

import websockets
from websockets.server import WebSocketServerProtocol

from transcriber import TranscriptionSession, CONFIG, get_vad_model, get_whisper_model, wait_for_pending_transcriptions, get_pending_count


# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('server.log')
    ]
)
logger = logging.getLogger(__name__)


# Server configuration
HOST = "localhost"
PORT = 9847


class ClientHandler:
    """Handles a single WebSocket client connection."""

    def __init__(self, websocket: WebSocketServerProtocol):
        self.websocket = websocket
        self.session: Optional[TranscriptionSession] = None
        self.client_id = id(websocket)
        self.loop = None  # Will be set in handle()

    async def handle(self):
        """Main message handling loop."""
        logger.info(f"Client {self.client_id} connected")
        self.loop = asyncio.get_event_loop()

        try:
            async for message in self.websocket:
                await self._process_message(message)
        except websockets.exceptions.ConnectionClosed as e:
            logger.info(f"Client {self.client_id} disconnected: {e}")
        except Exception as e:
            logger.error(f"Error handling client {self.client_id}: {e}")
        finally:
            # Cleanup session if still active
            if self.session:
                # Wait for pending transcriptions even on unexpected disconnect
                pending = get_pending_count()
                if pending > 0:
                    logger.info(f"Client disconnected with {pending} pending transcriptions, waiting...")
                    await wait_for_pending_transcriptions(timeout=120.0)
                self.session.finalize()
                self.session = None
            logger.info(f"Client {self.client_id} handler finished")

    async def _process_message(self, message: str):
        """Process a single message from client."""
        try:
            data = json.loads(message)
            msg_type = data.get("type")

            if msg_type == "start":
                await self._handle_start(data)
            elif msg_type == "audio":
                await self._handle_audio(data)
            elif msg_type == "stop":
                await self._handle_stop()
            elif msg_type == "ping":
                # Keep-alive ping from service worker - respond with pong
                await self.websocket.send(json.dumps({"type": "pong"}))
            else:
                logger.warning(f"Unknown message type: {msg_type}")

        except json.JSONDecodeError as e:
            logger.error(f"Invalid JSON: {e}")
            await self._send_error("Invalid JSON message")
        except Exception as e:
            logger.error(f"Error processing message: {e}")
            await self._send_error(str(e))

    async def _handle_start(self, data: dict):
        """Handle start recording message."""
        if self.session:
            logger.warning("Session already active, finalizing previous")
            self.session.finalize()

        title = data.get("title", "Unknown")
        url = data.get("url", "")

        logger.info(f"Starting session: {title}")

        try:
            self.session = TranscriptionSession(
                title=title,
                url=url,
                output_dir=CONFIG["output_dir"]
            )

            await self.websocket.send(json.dumps({
                "type": "started",
                "filename": self.session.filename
            }))

        except Exception as e:
            logger.error(f"Failed to start session: {e}")
            await self._send_error(f"Failed to start session: {e}")

    async def _handle_audio(self, data: dict):
        """Handle audio chunk message."""
        if not self.session:
            logger.warning("Received audio but no active session")
            return

        try:
            # Decode base64 audio
            audio_b64 = data.get("data", "")
            audio_bytes = base64.b64decode(audio_b64)

            if len(audio_bytes) == 0:
                return

            # Extract metadata
            speaker = data.get("speaker")
            chunk_timestamp = data.get("timestamp")

            # Process audio with fire-and-forget transcription
            # Callback will be called from thread pool when transcription is ready
            self.session.process_audio_fast(
                audio_bytes,
                self._on_transcription,
                speaker=speaker,
                chunk_timestamp=chunk_timestamp
            )

        except Exception as e:
            logger.error(f"Error processing audio: {e}")

    def _on_transcription(self, text: str, timestamp: str, speaker=None):
        """Callback when transcription is ready (called from thread pool)."""
        if self.loop and self.websocket:
            # Schedule coroutine on the event loop from thread
            asyncio.run_coroutine_threadsafe(
                self._send_transcription(text, timestamp, speaker),
                self.loop
            )

    async def _send_transcription(self, text: str, timestamp: str, speaker=None):
        """Send transcription to client."""
        try:
            message = {
                "type": "transcript",
                "text": text,
                "time": timestamp
            }

            # Add speaker info if available
            if speaker:
                message["speaker"] = speaker

            await self.websocket.send(json.dumps(message))
        except Exception as e:
            logger.error(f"Error sending transcription: {e}")

    async def _handle_stop(self):
        """Handle stop recording message."""
        if not self.session:
            logger.warning("Received stop but no active session")
            return

        logger.info("Stopping session")

        try:
            # Wait for all pending transcriptions to complete (up to 2 minutes)
            pending = get_pending_count()
            if pending > 0:
                logger.info(f"Waiting for {pending} pending transcriptions before finalizing...")
                await wait_for_pending_transcriptions(timeout=120.0)

            # Finalize and get any remaining transcription
            final_text = self.session.finalize()

            if final_text:
                message = {
                    "type": "transcript",
                    "text": final_text,
                    "time": self.session.get_elapsed_time()
                }
                # Include last speaker if available
                if self.session.current_speaker:
                    message["speaker"] = self.session.current_speaker

                await self.websocket.send(json.dumps(message))

            self.session = None

        except Exception as e:
            logger.error(f"Error stopping session: {e}")
            await self._send_error(f"Error stopping session: {e}")

    async def _send_error(self, message: str):
        """Send error message to client."""
        try:
            await self.websocket.send(json.dumps({
                "type": "error",
                "message": message
            }))
        except:
            pass


async def handle_connection(websocket: WebSocketServerProtocol):
    """Handle a new WebSocket connection."""
    handler = ClientHandler(websocket)
    await handler.handle()


async def main():
    """Main server entry point."""
    logger.info("=" * 50)
    logger.info("Call Transcription Server")
    logger.info("=" * 50)

    # Pre-load models
    logger.info("Pre-loading models...")
    try:
        get_vad_model()
        get_whisper_model()
    except Exception as e:
        logger.error(f"Failed to load models: {e}")
        logger.error("Make sure you have enough memory and PyTorch is installed correctly")
        sys.exit(1)

    logger.info("Models loaded successfully")

    # Setup graceful shutdown
    stop_event = asyncio.Event()

    def signal_handler():
        logger.info("Shutdown signal received")
        stop_event.set()

    loop = asyncio.get_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, signal_handler)

    # Start server
    logger.info(f"Starting WebSocket server on ws://{HOST}:{PORT}")

    async with websockets.serve(
        handle_connection,
        HOST,
        PORT,
        ping_interval=None,  # Disable ping - Chrome throttles background tabs
        ping_timeout=None
    ):
        logger.info("Server is running. Press Ctrl+C to stop.")
        await stop_event.wait()

    logger.info("Server stopped")


if __name__ == "__main__":
    asyncio.run(main())
