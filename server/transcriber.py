"""
Transcription session with VAD and Whisper.cpp
"""
import re
import os
import subprocess
import tempfile
import numpy as np
import torch
import requests
import logging
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Optional, List
import wave
import io
import threading

from audio_utils import AudioBuffer, get_stream_stats

# Setup logging
logger = logging.getLogger(__name__)

# Thread pool for non-blocking transcription (6 workers to handle concurrent requests)
_transcription_executor = ThreadPoolExecutor(max_workers=6)

# Global counter for pending transcriptions
_pending_count = 0
_pending_lock = threading.Lock()
_pending_event = threading.Event()


def _increment_pending():
    global _pending_count
    with _pending_lock:
        _pending_count += 1


def _decrement_pending():
    global _pending_count
    with _pending_lock:
        _pending_count -= 1
        if _pending_count == 0:
            _pending_event.set()


def get_pending_count() -> int:
    with _pending_lock:
        return _pending_count


async def wait_for_pending_transcriptions(timeout: float = 120.0) -> bool:
    """
    Wait for all pending transcriptions to complete.
    Returns True if all completed, False if timeout.
    """
    import asyncio

    start_time = asyncio.get_event_loop().time()
    check_interval = 0.5

    while True:
        count = get_pending_count()
        if count == 0:
            return True

        elapsed = asyncio.get_event_loop().time() - start_time
        if elapsed >= timeout:
            logger.warning(f"Timeout waiting for {count} pending transcriptions after {elapsed:.1f}s")
            return False

        if count > 0:
            logger.info(f"Waiting for {count} pending transcriptions... ({elapsed:.1f}s)")

        await asyncio.sleep(check_interval)

# Callback type for transcription results
TranscriptionCallback = callable


# Configuration
CONFIG = {
    "whisper_model": "large-v3",
    "whisper_server_url": "http://localhost:8178/inference",
    "whisper_cpp_path": "../whisper.cpp/build/bin/whisper-cli",
    "whisper_model_path": "../whisper.cpp/models/ggml-large-v3.bin",
    "language": "ru",
    "output_dir": "./transcripts",
    "vad_threshold": 0.40,               # Lowered from 0.5 - catch quieter speech
    "silence_duration_ms": 700,
    "min_speech_duration_ms": 2500,
    "max_speech_duration_ms": 10000,
    "sample_rate": 16000,
    "use_whisper_server": True,
}

# Whisper hallucination filter - these phrases are often generated from training data
HALLUCINATION_PATTERNS = [
    # Субтитры/перевод
    "субтитры сделал",
    "субтитры делал",
    "субтитры подготовил",
    "субтитры создал",
    "перевод и субтитры",
    "перевод сделал",
    "перевод выполнил",
    "переводчик",
    "редактор субтитров",

    # Аниме/видео
    "продолжение следует",
    "конец серии",
    "конец эпизода",
    "конец фильма",
    "смотрите в следующей серии",
    "в следующей серии",
    "to be continued",

    # YouTube/стриминг
    "подписывайтесь на канал",
    "ставьте лайки",
    "не забудьте подписаться",
    "спасибо за просмотр",
    "спасибо за внимание",
    "всем пока",
    "до новых встреч",

    # Технические
    "www.",
    "http",
    ".com",
    ".ru",
    ".org",

    # Музыка/звуки (часто галлюцинирует при музыке)
    "музыка",
    "играет музыка",
    "звучит музыка",
    "аплодисменты",
    "смех",
    "♪",
    "♫",

    # Пустые/бессмысленные (НЕ включаем "..." - часто это обрезанный текст)
    "ээээ",
    "эээ",
    "ммм",
    "ааа",
]


def is_hallucination(text: str) -> tuple[bool, str]:
    """Check if text is likely a Whisper hallucination. Returns (is_hallucination, reason)."""
    if not text:
        return True, "empty"

    text_lower = text.lower().strip()

    # Too short
    if len(text_lower) < 3:
        return True, "too_short"

    # Only punctuation/dots (but allow real text ending with ...)
    text_clean = text_lower.replace('.', '').replace(',', '').replace('!', '').replace('?', '').replace(' ', '')
    if len(text_clean) < 2:
        return True, "only_punctuation"

    # Check against patterns
    for pattern in HALLUCINATION_PATTERNS:
        if pattern in text_lower:
            return True, f"pattern:{pattern}"

    # Repeated characters/words (common hallucination)
    words = text_lower.split()
    if len(words) >= 5:
        # Check if same word repeated 5+ times (was 3 - too aggressive)
        for word in set(words):
            if words.count(word) >= 5 and len(word) > 2:
                return True, f"repeated:{word}x{words.count(word)}"

    return False, ""


# Global VAD model (loaded once)
_vad_model = None


def get_vad_model():
    """Load Silero VAD model (lazy loading)."""
    global _vad_model
    if _vad_model is None:
        logger.info("Loading Silero VAD model...")
        model, utils = torch.hub.load(
            repo_or_dir='snakers4/silero-vad',
            model='silero_vad',
            force_reload=False,
            onnx=False,
            trust_repo=True
        )
        _vad_model = model
        logger.info("VAD model loaded")
    return _vad_model


def get_whisper_model():
    """Check whisper.cpp is available."""
    whisper_cli = os.path.abspath(CONFIG["whisper_cpp_path"])
    model_path = os.path.abspath(CONFIG["whisper_model_path"])

    if not os.path.exists(whisper_cli):
        raise FileNotFoundError(f"whisper-cli not found at {whisper_cli}")
    if not os.path.exists(model_path):
        raise FileNotFoundError(f"Whisper model not found at {model_path}")

    logger.info(f"Using whisper.cpp: {whisper_cli}")
    logger.info(f"Using model: {model_path}")
    return True


def audio_to_wav_bytes(audio: np.ndarray, sample_rate: int = 16000) -> bytes:
    """Convert numpy audio to WAV bytes."""
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)  # 16-bit
        wav.setframerate(sample_rate)
        audio_int16 = (audio * 32767).astype(np.int16)
        wav.writeframes(audio_int16.tobytes())
    return buffer.getvalue()


def transcribe_with_whisper_server(audio: np.ndarray, sample_rate: int = 16000) -> Optional[str]:
    """Transcribe audio using whisper.cpp HTTP server (faster, model stays loaded)."""
    try:
        wav_bytes = audio_to_wav_bytes(audio, sample_rate)

        response = requests.post(
            CONFIG["whisper_server_url"],
            files={"file": ("audio.wav", wav_bytes, "audio/wav")},
            data={
                "response_format": "json",
                "language": CONFIG["language"],
            },
            timeout=30
        )

        if response.status_code == 200:
            result = response.json()
            text = result.get("text", "").strip()
            return text if text else None
        else:
            logger.error(f"Whisper server error: {response.status_code} {response.text}")
            return None

    except requests.exceptions.ConnectionError:
        logger.warning("Whisper server not running, falling back to CLI")
        return transcribe_with_whisper_cli(audio, sample_rate)
    except Exception as e:
        logger.error(f"Transcription error: {e}")
        return None


def transcribe_with_whisper_cli(audio: np.ndarray, sample_rate: int = 16000) -> Optional[str]:
    """Transcribe audio using whisper.cpp CLI (slower, loads model each time)."""
    whisper_cli = os.path.abspath(CONFIG["whisper_cpp_path"])
    model_path = os.path.abspath(CONFIG["whisper_model_path"])

    # Save audio to temp WAV file
    with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as f:
        temp_path = f.name

    try:
        # Write WAV file
        with wave.open(temp_path, 'wb') as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)  # 16-bit
            wav.setframerate(sample_rate)
            audio_int16 = (audio * 32767).astype(np.int16)
            wav.writeframes(audio_int16.tobytes())

        # Run whisper.cpp
        result = subprocess.run(
            [
                whisper_cli,
                '-m', model_path,
                '-f', temp_path,
                '-l', CONFIG["language"],
                '--no-timestamps',
                '-nt',  # no prints
            ],
            capture_output=True,
            text=True,
            timeout=60
        )

        if result.returncode == 0:
            text = result.stdout.strip()
            lines = [l.strip() for l in text.split('\n') if l.strip()]
            return ' '.join(lines) if lines else None
        else:
            logger.error(f"whisper.cpp error: {result.stderr}")
            return None

    except subprocess.TimeoutExpired:
        logger.error("whisper.cpp timeout")
        return None
    except Exception as e:
        logger.error(f"Transcription error: {e}")
        return None
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def transcribe_with_whisper_cpp(audio: np.ndarray, sample_rate: int = 16000) -> Optional[str]:
    """Transcribe audio - uses server if enabled, otherwise CLI."""
    if CONFIG.get("use_whisper_server", False):
        return transcribe_with_whisper_server(audio, sample_rate)
    else:
        return transcribe_with_whisper_cli(audio, sample_rate)


class TranscriptionSession:
    """
    Handles a single transcription session with VAD and Whisper.cpp.
    """

    def __init__(self, title: str, url: str = "", output_dir: str = None):
        self.start_time = datetime.now()
        self.title = title
        self.url = url
        self.output_dir = output_dir or CONFIG["output_dir"]

        # Generate filename
        self.filename = self._generate_filename(title)
        self.filepath = os.path.join(self.output_dir, self.filename)

        # Ensure output directory exists
        os.makedirs(self.output_dir, exist_ok=True)

        # Open output file
        self.file = open(self.filepath, "w", encoding="utf-8")
        self._write_header()

        # Audio processing
        self.audio_buffer = AudioBuffer(
            sample_rate=CONFIG["sample_rate"],
            min_duration_ms=500
        )

        # VAD state
        self.speech_buffer: List[np.ndarray] = []
        self.silence_frames = 0
        self.frame_duration_ms = 32  # Silero VAD needs exactly 512 samples (32ms at 16kHz)

        # Speaker tracking
        self.current_speaker = None
        self.last_speaker = None
        self.session_start_time = datetime.now()  # For accurate timestamps

        # Timestamp tracking - for accurate audio capture time
        self.last_chunk_timestamp_ms = None  # Timestamp when audio was captured
        self.speech_start_timestamp_ms = None  # When current speech segment started

        # Load VAD model
        self.vad_model = get_vad_model()

        logger.info(f"Session started: {self.filename}")

    def _generate_filename(self, title: str) -> str:
        """Generate safe filename from title."""
        safe_title = re.sub(r'[^\w\s-]', '', title)
        safe_title = re.sub(r'\s+', '_', safe_title)[:50]
        date_str = self.start_time.strftime("%Y-%m-%d_%H-%M")
        return f"transcript_{safe_title}_{date_str}.txt"

    def _write_header(self):
        """Write session header to file."""
        self.file.write(f"# Transcription: {self.title}\n")
        self.file.write(f"# Date: {self.start_time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        if self.url:
            self.file.write(f"# URL: {self.url}\n")
        self.file.write("\n")
        self.file.flush()

    def get_elapsed_time(self) -> str:
        """Get elapsed time as MM:SS string."""
        elapsed = datetime.now() - self.start_time
        minutes = int(elapsed.total_seconds() // 60)
        seconds = int(elapsed.total_seconds() % 60)
        return f"{minutes:02d}:{seconds:02d}"

    def get_timestamp_from_ms(self, timestamp_ms: int) -> str:
        """Convert absolute timestamp (ms) to session-relative MM:SS format."""
        if timestamp_ms is None:
            return self.get_elapsed_time()

        # Convert to session-relative time
        session_start_ms = int(self.start_time.timestamp() * 1000)
        elapsed_ms = timestamp_ms - session_start_ms

        # Convert to MM:SS
        elapsed_seconds = elapsed_ms / 1000
        minutes = int(elapsed_seconds // 60)
        seconds = int(elapsed_seconds % 60)
        return f"{minutes:02d}:{seconds:02d}"

    def process_audio_fast(self, chunk: bytes, on_transcription: TranscriptionCallback = None,
                          speaker=None, chunk_timestamp=None):
        """
        Process audio chunk without blocking.
        Transcription runs in background and calls on_transcription callback when done.
        Returns immediately.

        Args:
            chunk: Audio chunk bytes
            on_transcription: Callback when transcription is ready
            speaker: Current speaker metadata dict {id, name, platform}
            chunk_timestamp: Timestamp when audio was captured (ms since epoch)
        """
        # Update current speaker if provided
        if speaker:
            self.current_speaker = speaker

        # Update timestamp - convert to session-relative time
        if chunk_timestamp:
            self.last_chunk_timestamp_ms = chunk_timestamp

        audio = self.audio_buffer.add_chunk(chunk)

        if audio is None or len(audio) == 0:
            return

        self._process_vad_fast(audio, on_transcription)

    def _process_vad_fast(self, audio: np.ndarray, on_transcription: TranscriptionCallback = None):
        """Process audio through VAD. Transcription is fire-and-forget."""
        frame_size = 512  # Silero VAD requires exactly 512 samples at 16kHz

        for i in range(0, len(audio) - frame_size + 1, frame_size):
            frame = audio[i:i + frame_size]

            # Skip if not exactly 512 samples
            if len(frame) != frame_size:
                continue

            speech_prob = self._get_speech_prob(frame)

            if speech_prob > CONFIG["vad_threshold"]:
                # Mark start of speech segment if buffer was empty
                if len(self.speech_buffer) == 0:
                    self.speech_start_timestamp_ms = self.last_chunk_timestamp_ms

                self.speech_buffer.append(frame)
                self.silence_frames = 0

                # Check if speech buffer exceeded max duration - force transcribe
                if len(self.speech_buffer) > 0:
                    current_duration_ms = len(self.speech_buffer) * frame_size / CONFIG["sample_rate"] * 1000
                    if current_duration_ms >= CONFIG["max_speech_duration_ms"]:
                        speech_audio = np.concatenate(self.speech_buffer)
                        speech_timestamp = self.speech_start_timestamp_ms
                        self.speech_buffer = []
                        logger.info(f"[VAD] Force transcribe: {current_duration_ms:.0f}ms of continuous speech")
                        # Fire-and-forget transcription
                        self._transcribe_async(speech_audio, on_transcription, speech_timestamp)
            else:
                self.silence_frames += 1
                silence_ms = self.silence_frames * self.frame_duration_ms

                if silence_ms >= CONFIG["silence_duration_ms"] and len(self.speech_buffer) > 0:
                    speech_audio = np.concatenate(self.speech_buffer)
                    speech_timestamp = self.speech_start_timestamp_ms
                    self.speech_buffer = []

                    duration_ms = len(speech_audio) / CONFIG["sample_rate"] * 1000

                    if duration_ms >= CONFIG["min_speech_duration_ms"]:
                        # Fire-and-forget transcription
                        self._transcribe_async(speech_audio, on_transcription, speech_timestamp)

    def _transcribe_async(self, audio: np.ndarray, callback: TranscriptionCallback = None,
                          speech_timestamp_ms=None):
        """Submit transcription to thread pool (fire-and-forget)."""
        _increment_pending()

        # Capture current speaker and timestamp before submitting to thread pool
        current_speaker = self.current_speaker
        capture_timestamp_ms = speech_timestamp_ms

        def do_transcribe():
            try:
                text = self._transcribe(audio, current_speaker, capture_timestamp_ms)
                if text and callback:
                    # Use captured timestamp for callback
                    timestamp_str = self.get_timestamp_from_ms(capture_timestamp_ms) if capture_timestamp_ms else self.get_elapsed_time()
                    callback(text, timestamp_str, current_speaker)
            finally:
                _decrement_pending()

        _transcription_executor.submit(do_transcribe)

    def _get_speech_prob(self, frame: np.ndarray) -> float:
        """Get speech probability for a frame using VAD."""
        try:
            # Silero VAD requires exactly 512 samples at 16kHz
            if len(frame) != 512:
                return 0.0

            # Make a copy to avoid numpy non-writable warning
            frame_copy = frame.copy()
            tensor = torch.from_numpy(frame_copy).float()
            with torch.no_grad():
                prob = self.vad_model(tensor, CONFIG["sample_rate"]).item()
            return prob
        except Exception as e:
            logger.error(f"VAD error: {e}")
            return 0.0

    def _transcribe(self, audio: np.ndarray, speaker=None, capture_timestamp_ms=None) -> Optional[str]:
        """Transcribe audio using whisper.cpp."""
        duration_ms = len(audio) / CONFIG["sample_rate"] * 1000
        logger.debug(f"[WHISPER] Starting transcription of {duration_ms:.0f}ms audio")

        text = transcribe_with_whisper_cpp(audio, CONFIG["sample_rate"])

        if text:
            # Filter out hallucinations
            is_hall, reason = is_hallucination(text)
            if is_hall:
                logger.warning(f"[FILTERED:{reason}] {text[:100]}...")
                return None

            # Use capture timestamp if available, otherwise fall back to current time
            if capture_timestamp_ms:
                timestamp = self.get_timestamp_from_ms(capture_timestamp_ms)
            else:
                timestamp = self.get_elapsed_time()

            # Format output with speaker info
            if speaker and speaker.get('name'):
                speaker_name = speaker['name']
                # Always write speaker name on every line for better readability
                self.file.write(f"[{timestamp}] {speaker_name}: {text}\n")
                self.last_speaker = speaker
            else:
                # No speaker info - fallback to simple format
                self.file.write(f"[{timestamp}] {text}\n")

            self.file.flush()
            logger.info(f"[{timestamp}] {speaker.get('name', 'Unknown') if speaker else 'NoSpeaker'}: {text}")
            return text
        else:
            logger.warning(f"[WHISPER] Empty result for {duration_ms:.0f}ms audio")
            return None

    def _process_remaining_vad(self, audio: np.ndarray):
        """Process remaining audio through VAD (sync, for finalize)."""
        frame_size = 512

        for i in range(0, len(audio) - frame_size + 1, frame_size):
            frame = audio[i:i + frame_size]
            if len(frame) != frame_size:
                continue

            speech_prob = self._get_speech_prob(frame)
            if speech_prob > CONFIG["vad_threshold"]:
                self.speech_buffer.append(frame)
            # Don't transcribe here, just accumulate to speech_buffer

    def finalize(self) -> Optional[str]:
        """Finalize session - process remaining audio buffer."""
        result = None

        remaining_audio = self.audio_buffer.flush()
        if remaining_audio is not None:
            self._process_remaining_vad(remaining_audio)

        if len(self.speech_buffer) > 0:
            speech_audio = np.concatenate(self.speech_buffer)
            duration_ms = len(speech_audio) / CONFIG["sample_rate"] * 1000

            # At finalize, transcribe even short phrases (min 500ms)
            if duration_ms >= 500:
                result = self._transcribe(speech_audio, self.current_speaker, self.speech_start_timestamp_ms)

            self.speech_buffer = []

        self.file.write(f"\n# End of transcription\n")
        self.file.write(f"# Duration: {self.get_elapsed_time()}\n")
        self.file.close()

        # Print streaming stats
        stats = get_stream_stats()
        logger.info(stats.get_summary())
        stats.reset()

        logger.info(f"Session finalized: {self.filename}")
        return result
