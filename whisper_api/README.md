Offline Whisper Integration (FastAPI)
=====================================

This directory provides a production-quality, fully-offline integration of OpenAI Whisper into a Python backend (FastAPI) with a small frontend demo.

Features
- File upload (mp3/wav/m4a/ogg/flac)
- Asynchronous/background transcription with job id + progress
- Chunked transcription (ffmpeg) for progress updates
- Save transcription to .txt and provide download link
- Example frontend JS (upload + polling + progress bar)

Folder structure
```
whisper_api/
  main.py                # FastAPI backend
  requirements.txt       # Python deps (see notes for torch)
  README.md              # This file
  static/
    upload.html          # demo upload UI
    upload.js            # demo JS (uses /transcribe endpoints)
  uploads/               # incoming audio files (runtime)
  segments/              # temporary audio segments (runtime)
  transcripts/           # saved transcripts (runtime)
```

Installation (Windows / Linux / Mac)
1. Install ffmpeg
   - Windows: download from https://ffmpeg.org or `choco install ffmpeg`
   - Ubuntu: `sudo apt update && sudo apt install ffmpeg`
   - Mac: `brew install ffmpeg`

2. Create virtualenv & install requirements
```bash
python -m venv .venv
# Windows
.\.venv\Scripts\activate
# mac/linux
source .venv/bin/activate

# Install CPU-only PyTorch (recommended if you don't have GPU):
# See https://pytorch.org for the correct command for your system.
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cpu

# Install the other deps
pip install -r requirements.txt
```
Note: If you have an NVIDIA GPU and want GPU acceleration, install a CUDA-enabled PyTorch wheel following https://pytorch.org.

Running the service
```bash
uvicorn main:app --host 0.0.0.0 --port 8000
# Then open http://127.0.0.1:8000/ (demo UI)
```

API endpoints
- POST /transcribe
  - Form-data: file=<audiofile>, optional: language (e.g. `en`, `ur`), optional: wait=true
  - Returns: { job_id, status }
- GET /transcribe/status/{job_id}
  - Returns: { job_id, status, progress, transcript_file }
- GET /transcribe/result/{job_id}
  - Returns transcript file content (text/plain) when job done
- GET /download/{filename} -> download saved transcript

Frontend integration (example)
- Use FormData to submit file to `/transcribe` and poll `/transcribe/status/{job_id}` for progress.
- See `static/upload.html` and `static/upload.js` for a ready example.

Error handling
- The backend validates file extension and returns 400 for unsupported types.
- Jobs record `error` and `status` fields; frontend should show them.

Performance tips
- Model selection:
  - `tiny`: fastest, lowest RAM, suitable for CPU-only low-RAM machines.
  - `base`: balanced speed/accuracy (recommended default).
  - `small`: higher accuracy, requires more RAM/CPU.
- CPU vs GPU:
  - GPU gives large speedups. If you have an NVIDIA GPU and CUDA-installed PyTorch, the model will use it automatically.
  - For CPU, use a modern multi-core CPU and set smaller segment sizes to reduce memory spikes.
- Chunked transcription:
  - The backend splits audio into ~30s segments (configurable). This reduces RAM and allows progress reporting.
- Save intermediate segments to disk (not memory) to avoid OOM on large files.

Notes
- This implementation uses OpenAI Whisper locally (`openai-whisper` package). No external API calls are made.
- Ensure `ffmpeg` is available on PATH for splitting audio.

Optional enhancements
- WebSocket or Server-Sent Events for pushing progress to the browser instead of polling.
- Use a task queue (Redis + RQ/Celery) for robust job processing in production.
- Add language-detection or automatic language selection.

If you want, I can:
- Add microphone recording + upload from browser (real-time capture)
- Add SSE/WebSocket push for live progress
- Add Dockerfile for containerized deployment

