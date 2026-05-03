# Offline Whisper Speech-to-Text (STT)

A senior-engineered, fully offline transcription system using OpenAI Whisper and Streamlit.

## Installation

1. **Install FFmpeg** (Required for audio processing):
   - **Windows**: `choco install ffmpeg` or download from [ffmpeg.org](https://ffmpeg.org/download.html) and add to PATH.
   - **Linux**: `sudo apt update && sudo apt install ffmpeg`
   - **Mac**: `brew install ffmpeg`

2. **Setup Python Environment**:
   ```bash
   cd whisper_stt
   python -m venv venv
   .\venv\Scripts\activate  # Windows
   pip install streamlit openai-whisper setuptools-rust
   ```

3. **Run Application**:
   ```bash
   streamlit run app.py
   ```

## Model Selection Guidance
- **`tiny`**: Optimized for speed. Recommended for real-time tests or extremely weak CPUs.
- **`base`**: The default. Best balance for general English transcription on standard laptops.
- **`small`**: High accuracy. Use if you have >8GB RAM and a decent CPU (late-gen i5/i7).

## Performance Tips
- **CPU vs GPU**: If you have an NVIDIA GPU, ensure `torch` with CUDA is installed. Whisper will automatically detect and accelerate transcription (often 5-10x faster).
- **FP16**: In `app.py`, `fp16=False` is set to ensure compatibility on CPU-only machines. If you have a GPU, setting it to `True` improves speed.
- **Resource Management**: Large files may consume significant RAM. Close other heavy applications during transcription.
