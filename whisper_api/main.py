"""
FastAPI Whisper (local) transcription service
- POST /transcribe -> accept audio file, returns job_id
- GET  /transcribe/status/{job_id} -> returns job progress/status
- GET  /transcribe/result/{job_id} -> returns transcription text or download
- GET  /download/{filename} -> serve saved transcript files

Design notes:
- Uses ffmpeg for splitting long audio into segments for progress updates.
- Uses a background thread for asynchronous transcription jobs.
- Model is loaded once at startup and reused.

Run: uvicorn main:app --host 0.0.0.0 --port 8000
"""

from fastapi import FastAPI, UploadFile, File, HTTPException, BackgroundTasks
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from uuid import uuid4
from pathlib import Path
from typing import Dict, Any, Optional
import subprocess
import shutil
import os
import time
import math
import threading
import json

# whisper import - ensure openai-whisper is installed
import whisper
import torch

# ------------------ Configuration ------------------
BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
TRANSCRIPT_DIR = BASE_DIR / "transcripts"
SEGMENT_DIR = BASE_DIR / "segments"

for d in (UPLOAD_DIR, TRANSCRIPT_DIR, SEGMENT_DIR):
    d.mkdir(exist_ok=True)

# Default model size (tiny, base, small)
DEFAULT_MODEL = os.environ.get("WHISPER_MODEL", "base")
# Segment length in seconds for chunked transcription (progress updates).
SEGMENT_LENGTH = int(os.environ.get("WHISPER_SEGMENT_SEC", "30"))

# jobs dict: job_id -> {status, progress, filename, text_path, error}
jobs: Dict[str, Dict[str, Any]] = {}

# ------------------ App Setup ------------------
app = FastAPI(title="Offline Whisper Transcription API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve a tiny demo UI
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

# ------------------ Model Loading ------------------
# Decide device
TORCH_DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
print(f"Loading Whisper model '{DEFAULT_MODEL}' on {TORCH_DEVICE} (this can take time)...")
MODEL = whisper.load_model(DEFAULT_MODEL, device=TORCH_DEVICE)
FP16 = TORCH_DEVICE == "cuda"
print("Model loaded.")

# ------------------ Helpers ------------------

def save_upload_file_tmp(upload_file: UploadFile, dst_path: Path) -> None:
    """Save UploadFile to dst_path without loading whole file in memory."""
    with dst_path.open("wb") as buffer:
        while True:
            chunk = upload_file.file.read(1024 * 1024)
            if not chunk:
                break
            buffer.write(chunk)
    upload_file.file.close()


def get_audio_duration(path: Path) -> Optional[float]:
    """Return audio duration in seconds using ffprobe (ffmpeg package).
    Returns None if ffprobe not available or parsing fails.
    """
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True,
            text=True,
            check=True,
        )
        s = proc.stdout.strip()
        return float(s)
    except Exception:
        return None


def split_audio_to_segments(input_path: Path, out_dir: Path, segment_length: int = SEGMENT_LENGTH):
    """Split audio into segments using ffmpeg and return list of segment paths.
    Requires ffmpeg on PATH.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    duration = get_audio_duration(input_path)
    if duration is None:
        # fallback: single segment (whole file)
        return [input_path]

    n = math.ceil(duration / float(segment_length))
    segments = []

    for i in range(n):
        start = i * segment_length
        seg_path = out_dir / f"{input_path.stem}_seg_{i:04d}.wav"
        # ffmpeg: accurate seek (ss after -i), re-encode to 16k mono for Whisper
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(input_path),
            "-ss",
            str(start),
            "-t",
            str(segment_length),
            "-ar",
            "16000",
            "-ac",
            "1",
            str(seg_path),
        ]
        try:
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            segments.append(seg_path)
        except subprocess.CalledProcessError:
            # if splitting fails, break and return what we have
            break

    if not segments:
        return [input_path]
    return segments


def transcribe_segments(job_id: str, file_path: Path, language: Optional[str] = None):
    """Transcribe using chunking so we can update progress.
    Updates jobs[job_id] in-place.
    """
    try:
        jobs[job_id]["status"] = "running"
        jobs[job_id]["progress"] = 0
        # create a dedicated segment dir per job
        seg_dir = SEGMENT_DIR / job_id
        if seg_dir.exists():
            shutil.rmtree(seg_dir)
        seg_dir.mkdir(parents=True, exist_ok=True)

        segments = split_audio_to_segments(file_path, seg_dir, segment_length=SEGMENT_LENGTH)
        texts = []
        total = len(segments)
        # If only one segment and it's the original file, try whole-file faster transcribe
        if total == 1 and segments[0] == file_path:
            # Single-shot transcription
            args = {"fp16": FP16}
            if language:
                args["language"] = language
            res = MODEL.transcribe(str(file_path), **args)
            text = res.get("text", "").strip()
            jobs[job_id]["text"] = text
            jobs[job_id]["progress"] = 100
            jobs[job_id]["status"] = "done"
            # save transcript
            out_path = TRANSCRIPT_DIR / f"{job_id}.txt"
            out_path.write_text(text, encoding="utf-8")
            jobs[job_id]["transcript_path"] = str(out_path.name)
            # cleanup segments dir if created
            try:
                if seg_dir.exists():
                    shutil.rmtree(seg_dir)
            except Exception:
                pass
            return

        # Otherwise transcribe per segment
        for idx, seg in enumerate(segments):
            args = {"fp16": FP16}
            if language:
                args["language"] = language
            try:
                res = MODEL.transcribe(str(seg), **args)
                seg_text = res.get("text", "").strip()
            except Exception as e:
                seg_text = ""
            texts.append(seg_text)
            jobs[job_id]["progress"] = int(((idx + 1) / total) * 100)
            # Optionally remove segment to save disk
            try:
                seg.unlink(missing_ok=True)
            except Exception:
                pass

        final_text = "\n".join([t for t in texts if t])
        jobs[job_id]["text"] = final_text
        jobs[job_id]["status"] = "done"
        jobs[job_id]["progress"] = 100
        out_path = TRANSCRIPT_DIR / f"{job_id}.txt"
        out_path.write_text(final_text, encoding="utf-8")
        jobs[job_id]["transcript_path"] = str(out_path.name)
    except Exception as e:
        jobs[job_id]["status"] = "error"
        jobs[job_id]["error"] = str(e)


# ------------------ API Endpoints ------------------

@app.post("/transcribe")
async def create_transcription(background: BackgroundTasks, file: UploadFile = File(...), wait: bool = False, language: Optional[str] = None):
    """Upload file and start transcription job.
    - If wait==true, waits for transcription and returns the text in response.
    - Otherwise returns job_id and you can poll /transcribe/status/{job_id}
    """
    # Basic validation
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing file name")

    suffix = Path(file.filename).suffix.lower()
    if suffix not in (".mp3", ".wav", ".m4a", ".ogg", ".flac"):
        raise HTTPException(status_code=400, detail="Unsupported file type")

    job_id = str(uuid4())
    saved_name = f"{job_id}{suffix}"
    dst_path = UPLOAD_DIR / saved_name

    # Save uploaded file
    try:
        # run in threadpool to avoid blocking event loop
        await run_in_threadpool(save_upload_file_tmp, file, dst_path)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to save upload: {e}")

    # initialize job
    jobs[job_id] = {"status": "pending", "progress": 0, "filename": saved_name}

    # start background job
    if wait:
        # run synchronously in threadpool and return result
        await run_in_threadpool(transcribe_segments, job_id, dst_path, language)
        if jobs[job_id].get("status") == "done":
            return JSONResponse({"job_id": job_id, "status": "done", "text": jobs[job_id].get("text", ""), "transcript_file": jobs[job_id].get("transcript_path")})
        else:
            return JSONResponse({"job_id": job_id, "status": jobs[job_id].get("status"), "error": jobs[job_id].get("error")}, status_code=500)
    else:
        thread = threading.Thread(target=transcribe_segments, args=(job_id, dst_path, language), daemon=True)
        thread.start()
        return JSONResponse({"job_id": job_id, "status": "started"})


@app.get("/transcribe/status/{job_id}")
def get_status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return JSONResponse({"job_id": job_id, "status": job.get("status"), "progress": job.get("progress", 0), "transcript_file": job.get("transcript_path"), "error": job.get("error")})


@app.get("/transcribe/result/{job_id}")
def get_result(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.get("status") != "done":
        return JSONResponse({"job_id": job_id, "status": job.get("status"), "progress": job.get("progress"), "message": "Not ready"})

    transcript_file = job.get("transcript_path")
    if not transcript_file:
        return JSONResponse({"job_id": job_id, "status": "done", "text": job.get("text", "")})

    return FileResponse(TRANSCRIPT_DIR / transcript_file, media_type="text/plain", filename=transcript_file)


@app.get("/download/{filename}")
def download_file(filename: str):
    f = TRANSCRIPT_DIR / filename
    if not f.exists():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(f, media_type="text/plain", filename=filename)


# Tiny health endpoint
@app.get("/health")
def health():
    return {"status": "ok", "model": DEFAULT_MODEL, "device": TORCH_DEVICE}


# Serve demo index
@app.get("/")
def root():
    return FileResponse(BASE_DIR / "static" / "upload.html")
