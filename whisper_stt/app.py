import streamlit as st
import whisper
import os
import time
from pathlib import Path

# --- Configuration ---
UPLOAD_DIR = Path("uploads")
OUTPUT_DIR = Path("transcriptions")
UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

# Page setup
st.set_page_config(page_title="Offline Whisper STT", page_icon="🎙️")

@st.cache_resource
def load_whisper_model(model_size="base"):
    """
    Loads the whisper model once and caches it.
    Using 'base' as requested, which balances speed and accuracy for most low-resource machines.
    """
    st.info(f"Loading Whisper '{model_size}' model... (This may take a moment on first run)")
    return whisper.load_model(model_size)

def main():
    st.title("🎙️ Offline Speech-to-Text")
    st.markdown("""
    This application uses OpenAI's Whisper model to transcribe audio files locally.
    **No data leaves your machine.**
    """)

    # Model Selection Guidance
    with st.sidebar:
        st.header("Settings")
        model_size = st.selectbox(
            "Select Model Size",
            options=["tiny", "base", "small"],
            index=1,
            help="Tiny: Fastest, lowest RAM. Base: Balanced. Small: Better accuracy, higher RAM/CPU usage."
        )
        
        st.markdown("---")
        st.markdown("### Performance Tips")
        st.caption("• **Tiny/Base**: Best for CPUs or low-RAM (8GB).")
        st.caption("• **Small**: Requires ~2GB VRAM or strong CPU.")
        st.caption("• **GPU (CUDA)**: If compatible, Whisper will use it automatically.")

    model = load_whisper_model(model_size)

    # File Uploader
    uploaded_file = st.file_uploader("Upload Audio File", type=["mp3", "wav", "m4a", "ogg"])

    if uploaded_file is not None:
        # Save temporary file
        file_path = UPLOAD_DIR / uploaded_file.name
        with open(file_path, "wb") as f:
            f.write(uploaded_file.getbuffer())

        st.audio(uploaded_file)

        if st.button("Start Transcription"):
            with st.spinner("Transcribing..."):
                start_time = time.time()
                
                # Run Whisper Transcription
                # fp16=False ensures it runs on CPU without specific GPU optimizations if not available
                result = model.transcribe(str(file_path), fp16=False)
                
                duration = time.time() - start_time
                text = result["text"].strip()

                st.success(f"Transcription complete in {duration:.2f} seconds!")
                
                # Display Output
                st.text_area("Output Text", value=text, height=300)

                # Save to Text File
                output_filename = f"{Path(uploaded_file.name).stem}_transcription.txt"
                output_path = OUTPUT_DIR / output_filename
                
                with open(output_path, "w", encoding="utf-8") as f:
                    f.write(text)

                # Download button
                st.download_button(
                    label="Download .txt File",
                    data=text,
                    file_name=output_filename,
                    mime="text/plain"
                )
                
                st.info(f"File saved to: `{output_path}`")

if __name__ == "__main__":
    main()
