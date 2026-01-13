"""
Audio utilities for converting webm/opus to PCM
"""
import subprocess
import numpy as np
import tempfile
import os
import time
import logging
import threading
from typing import Optional
from collections import deque

logger = logging.getLogger(__name__)

# FFmpeg path - use full path for reliability when running from scripts
FFMPEG_PATH = "/opt/homebrew/bin/ffmpeg"


class StreamStats:
    """Track streaming statistics for diagnostics."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.start_time = time.time()
        self.chunks_received = 0
        self.bytes_received = 0
        self.decodes_attempted = 0
        self.decodes_successful = 0
        self.audio_seconds_decoded = 0.0
        self.last_chunk_time = None
        self.max_chunk_gap_ms = 0
        self.chunk_gaps = []

    def record_chunk(self, size: int):
        now = time.time()
        self.chunks_received += 1
        self.bytes_received += size

        if self.last_chunk_time:
            gap_ms = (now - self.last_chunk_time) * 1000
            self.chunk_gaps.append(gap_ms)
            if gap_ms > self.max_chunk_gap_ms:
                self.max_chunk_gap_ms = gap_ms
            # Warn about large gaps (>2 seconds)
            if gap_ms > 2000:
                logger.warning(f"[STREAM] Gap of {gap_ms:.0f}ms between chunks!")

        self.last_chunk_time = now

    def record_decode(self, success: bool, audio_seconds: float = 0):
        self.decodes_attempted += 1
        if success:
            self.decodes_successful += 1
            self.audio_seconds_decoded += audio_seconds

    def get_summary(self) -> str:
        elapsed = time.time() - self.start_time
        avg_gap = sum(self.chunk_gaps) / len(self.chunk_gaps) if self.chunk_gaps else 0

        return (
            f"[STREAM STATS] "
            f"Duration: {elapsed:.1f}s | "
            f"Chunks: {self.chunks_received} ({self.bytes_received/1024:.1f}KB) | "
            f"Decodes: {self.decodes_successful}/{self.decodes_attempted} | "
            f"Audio: {self.audio_seconds_decoded:.1f}s | "
            f"Avg gap: {avg_gap:.0f}ms | "
            f"Max gap: {self.max_chunk_gap_ms:.0f}ms"
        )


# Global stats instance
_stream_stats = StreamStats()


def get_stream_stats() -> StreamStats:
    return _stream_stats


class StreamingDecoder:
    """
    Streaming webm to PCM decoder using ffmpeg pipe.
    Single ffmpeg process for entire session - no re-decoding overhead.
    """

    def __init__(self, sample_rate: int = 16000):
        self.sample_rate = sample_rate
        self.process = None
        self.reader_thread = None
        self.pcm_buffer = bytearray()
        self.buffer_lock = threading.Lock()
        self.running = False
        self.error = None

    def start(self):
        """Start the ffmpeg process."""
        if self.running:
            return

        try:
            self.process = subprocess.Popen(
                [
                    FFMPEG_PATH,
                    '-hide_banner',
                    '-loglevel', 'error',
                    '-fflags', 'nobuffer',
                    '-flags', 'low_delay',
                    '-f', 'webm',
                    '-i', 'pipe:0',
                    '-f', 'f32le',
                    '-acodec', 'pcm_f32le',
                    '-ac', '1',
                    '-ar', str(self.sample_rate),
                    '-fflags', 'nobuffer',
                    'pipe:1'
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0  # Unbuffered
            )

            self.running = True
            self.reader_thread = threading.Thread(target=self._read_output, daemon=True)
            self.reader_thread.start()

            logger.info("[StreamingDecoder] Started ffmpeg pipe")

        except Exception as e:
            logger.error(f"[StreamingDecoder] Failed to start: {e}")
            self.error = str(e)
            raise

    def write(self, data: bytes) -> bool:
        """Write webm chunk to ffmpeg stdin."""
        if not self.running or not self.process:
            return False

        try:
            self.process.stdin.write(data)
            self.process.stdin.flush()
            return True
        except (BrokenPipeError, OSError) as e:
            logger.error(f"[StreamingDecoder] Write error: {e}")
            self.error = str(e)
            self.running = False
            return False

    def read(self) -> Optional[np.ndarray]:
        """Read all available PCM data from buffer."""
        with self.buffer_lock:
            if len(self.pcm_buffer) == 0:
                return None

            # Convert to numpy array
            data = bytes(self.pcm_buffer)
            self.pcm_buffer.clear()

        if len(data) < 4:  # Need at least one float32 sample
            return None

        # Ensure we have complete float32 samples
        num_samples = len(data) // 4
        data = data[:num_samples * 4]

        return np.frombuffer(data, dtype=np.float32)

    def _read_output(self):
        """Background thread to read ffmpeg stdout."""
        logger.info("[StreamingDecoder] Reader thread started")
        bytes_read = 0
        try:
            while self.running and self.process:
                # Read in small chunks for low latency
                data = self.process.stdout.read(1024)
                if not data:
                    logger.info("[StreamingDecoder] EOF from ffmpeg")
                    break

                bytes_read += len(data)
                with self.buffer_lock:
                    self.pcm_buffer.extend(data)

        except Exception as e:
            logger.error(f"[StreamingDecoder] Reader error: {e}")
            self.error = str(e)
        finally:
            self.running = False
            logger.info(f"[StreamingDecoder] Reader thread finished, total bytes: {bytes_read}")

    def stop(self) -> Optional[np.ndarray]:
        """Stop ffmpeg and return any remaining audio."""
        if not self.process:
            return None

        logger.info("[StreamingDecoder] Stopping...")

        try:
            # Close stdin to signal EOF to ffmpeg
            if self.process.stdin:
                self.process.stdin.close()

            # Wait for ffmpeg to finish processing
            self.process.wait(timeout=5)

            # Wait for reader thread to finish
            if self.reader_thread and self.reader_thread.is_alive():
                self.reader_thread.join(timeout=2)

        except subprocess.TimeoutExpired:
            logger.warning("[StreamingDecoder] Timeout, killing ffmpeg")
            self.process.kill()
        except Exception as e:
            logger.error(f"[StreamingDecoder] Stop error: {e}")

        self.running = False

        # Return any remaining audio
        return self.read()

    def is_running(self) -> bool:
        return self.running


def decode_webm_file(filepath: str, sample_rate: int = 16000) -> Optional[np.ndarray]:
    """
    Convert a webm file to PCM float32 numpy array.
    """
    try:
        process = subprocess.Popen(
            [
                FFMPEG_PATH,
                '-hide_banner',
                '-loglevel', 'error',
                '-i', filepath,
                '-f', 'f32le',
                '-acodec', 'pcm_f32le',
                '-ac', '1',
                '-ar', str(sample_rate),
                'pipe:1'
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )

        out, err = process.communicate(timeout=30)

        if process.returncode != 0:
            if err:
                logger.error(f"FFmpeg error: {err.decode()}")
            return None

        if len(out) == 0:
            return None

        return np.frombuffer(out, dtype=np.float32)

    except Exception as e:
        logger.error(f"File decode error: {e}")
        return None


class AudioBuffer:
    """
    Buffer for accumulating webm/opus audio chunks.
    Uses streaming ffmpeg pipe for efficient decoding.
    """

    def __init__(self, sample_rate: int = 16000, min_duration_ms: int = 500):
        self.sample_rate = sample_rate
        self.min_duration_ms = min_duration_ms
        self.decoder = None
        self.chunks_written = 0

    def add_chunk(self, chunk: bytes) -> Optional[np.ndarray]:
        """
        Add a chunk to the buffer.
        Returns decoded audio when we have enough new data.
        """
        if not chunk or len(chunk) == 0:
            return None

        # Track stats
        _stream_stats.record_chunk(len(chunk))

        # Start decoder on first chunk
        if self.decoder is None:
            self.decoder = StreamingDecoder(self.sample_rate)
            self.decoder.start()

        # Write chunk to ffmpeg
        if not self.decoder.write(chunk):
            logger.error("[AudioBuffer] Failed to write chunk to decoder")
            return None

        self.chunks_written += 1

        # Read available PCM every 3 chunks
        if self.chunks_written >= 3:
            audio = self.decoder.read()

            if audio is not None and len(audio) > 0:
                duration_ms = len(audio) / self.sample_rate * 1000
                _stream_stats.record_decode(True, len(audio) / self.sample_rate)

                if duration_ms >= self.min_duration_ms:
                    self.chunks_written = 0
                    return audio

        return None

    def flush(self) -> Optional[np.ndarray]:
        """
        Stop decoder and return any remaining audio.
        """
        if self.decoder is None:
            return None

        # Stop decoder and get remaining audio
        audio = self.decoder.stop()
        self.decoder = None
        self.chunks_written = 0

        return audio

    def clear(self):
        """Clear the buffer and stop decoder."""
        if self.decoder:
            self.decoder.stop()
            self.decoder = None
        self.chunks_written = 0
