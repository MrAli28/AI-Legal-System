from __future__ import annotations
import json
import os
import re
import threading
import time
from dataclasses import dataclass
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import tempfile
from io import BytesIO
import hashlib
import uuid
import email.policy
from email import message_from_bytes

# Local TTS helper (ElevenLabs multilingual v2 support)
try:
    from elevenlabs_tts import speak_urdu, get_voices
except Exception:
    # If the helper is missing or fails to import, we'll raise errors at runtime when used
    speak_urdu = None

# Import response formatter for friendly answers
try:
    from response_formatter import format_friendly_response, add_call_to_action, format_with_citations, get_encouragement_message
except ImportError:
    # Fallback if formatter not available
    def format_friendly_response(answer, language="en"):
        return answer
    def add_call_to_action(answer, language="en"):
        return answer
    def format_with_citations(answer, citations, language="en"):
        return answer
    def get_encouragement_message(language="en"):
        return ""

MAX_JSON_BODY_BYTES = 256 * 1024
MAX_UPLOAD_BYTES = 8 * 1024 * 1024

WORKDIR = Path(__file__).resolve().parent
import logging
import socket
LOG_PATH = WORKDIR / "server_debug.log"
logging.basicConfig(filename=str(LOG_PATH), level=logging.DEBUG, format="%(asctime)s %(levelname)s %(message)s")


# Simple multipart parser to replace deprecated cgi.FieldStorage (removed in Python 3.13)
class SimpleFieldStorage(dict):
    """Minimal replacement for cgi.FieldStorage using email library for multipart parsing."""
    
    def __init__(self, fp=None, environ=None, keep_blank_values=False):
        super().__init__()
        if not fp or not environ:
            return
        
        content_type = environ.get("CONTENT_TYPE", "")
        if "multipart" not in content_type.lower():
            return
            
        try:
            # Build email header with content-type
            header = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("ascii", errors="replace")
            body = fp.read() if hasattr(fp, "read") else fp
            msg = message_from_bytes(header + body, policy=email.policy.default)
            
            if msg.is_multipart():
                for part in msg.walk():
                    if part.get_content_maintype() == "multipart":
                        continue
                    # Get field name from Content-Disposition
                    cd = part.get("Content-Disposition", "")
                    if "form-data" not in cd:
                        continue
                    
                    # Extract name parameter
                    name = None
                    for item in cd.split(";"):
                        item = item.strip()
                        if item.startswith("name="):
                            name = item[5:].strip('"\'')
                            break
                    
                    if not name and not keep_blank_values:
                        continue
                    
                    # Create a field-like object
                    field = type('Field', (), {})()
                    field.filename = part.get_filename()
                    field.value = part.get_payload(decode=True)
                    field.file = BytesIO(field.value) if isinstance(field.value, bytes) else BytesIO(field.value.encode())
                    
                    if name:
                        self[name] = field
        except Exception as e:
            logging.debug(f"Error parsing multipart: {e}")


# Your corpus (only the files the user listed)
CORPUS_FILES = [
    "Code of civil procedure.pdf",
    "Constitution of pakistan_1973.pdf",
    "Constitution_of_Pakistan_1956.pdf",
    "FIR-41_2022.pdf",
    "Pakistan penal code.pdf",
    "leagal ai review.docx",
]

# Cache extracted chunks to speed up restarts.
# Bump cache version after adding rel_path to citations
CACHE_VERSION = 2
CACHE_PATH = WORKDIR / "rag_cache.json"
DATA_DIR = WORKDIR / "data"

# Indexing this workspace's `data/` can be extremely large.
# By default, skip known huge folders unless explicitly included.
RAG_EXCLUDE_DIRS_ENV = "RAG_EXCLUDE_DIRS"
DEFAULT_EXCLUDE_DIRS = {"Hackathon"}
RAG_INCLUDE_ARCHIVE_ENV = "RAG_INCLUDE_ARCHIVE"

# HARDCODED KEY (FOR PERMANENT ACCESS)
# Replace the placeholder below with your actual key if not using environment variables.
HARDCODED_GROQ_KEY = ""  # Replace with your Groq API key or set GROQ_API_KEY environment variable

GROQ_API_KEY_ENV = "GROQ_API_KEY"
GROQ_MODEL_ENV = "GROQ_MODEL"
OPENAI_API_KEY_ENV = "OPENAI_API_KEY"
OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"
DEFAULT_MODEL = "llama-3.1-8b-instant"
GROQ_FALLBACK_MODEL_ENV = "GROQ_FALLBACK_MODEL"
# Used when the primary model returns 429 (separate Groq quota bucket).
DEFAULT_GROQ_FALLBACK_MODEL = "llama-3.3-70b-versatile"
GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"


@dataclass(frozen=True)
class Chunk:
    source: str
    page: int | None
    text: str
    tokens: frozenset[str]
    folder: str = ""
    rel_path: str = ""


_store: list[Chunk] | None = None
_store_built_at: float | None = None
_store_lock = threading.Lock()
_store_ready = threading.Event()
_store_build_started = False

# Optional embedding-based retrieval (multilingual) for better Urdu/Roman Urdu matching.
_emb_lock = threading.Lock()
_emb_ready = threading.Event()
_emb_build_started = False
_emb_model = None
_emb_matrix = None
_emb_norms = None
_emb_model_name = None


def _env_flag(name: str, default: bool = False) -> bool:
    v = (os.environ.get(name, "") or "").strip().lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "y", "on")


def _try_import_sentence_transformers():
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore
        return SentenceTransformer
    except Exception:
        return None


def _get_embedding_model():
    """
    Lazy-load a multilingual embedding model (if installed).

    Recommended models:
    - intfloat/multilingual-e5-small (fast, strong multilingual retrieval)
    - sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 (widely available)
    """
    global _emb_model, _emb_model_name
    if _emb_model is not None:
        return _emb_model

    SentenceTransformer = _try_import_sentence_transformers()
    if SentenceTransformer is None:
        return None

    model_name = (os.environ.get("RAG_EMBED_MODEL", "") or "").strip() or "intfloat/multilingual-e5-small"
    try:
        _emb_model = SentenceTransformer(model_name)
        _emb_model_name = model_name
        return _emb_model
    except Exception:
        # fallback to a smaller/more common model name
        try:
            model_name2 = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
            _emb_model = SentenceTransformer(model_name2)
            _emb_model_name = model_name2
            return _emb_model
        except Exception:
            return None


def _start_embedding_build_if_needed() -> None:
    """Build the embedding matrix in the background (idempotent)."""
    global _emb_build_started
    with _emb_lock:
        if _emb_matrix is not None:
            _emb_ready.set()
            return
        if _emb_build_started:
            return
        _emb_build_started = True

    def _worker() -> None:
        global _emb_matrix, _emb_norms
        try:
            model = _get_embedding_model()
            if model is None:
                _emb_ready.set()
                return

            store = _get_store(block=True, timeout=60)
            if not store:
                _emb_ready.set()
                return

            # Prefix helps E5 models, harmless for others.
            texts = [f"passage: {c.text}" for c in store]
            emb = model.encode(texts, normalize_embeddings=False, show_progress_bar=False)

            try:
                import numpy as np  # type: ignore
                mat = np.asarray(emb, dtype="float32")
                norms = np.linalg.norm(mat, axis=1) + 1e-12
                with _emb_lock:
                    _emb_matrix = mat
                    _emb_norms = norms
                    _emb_ready.set()
            except Exception:
                # Fallback: keep Python lists
                vecs = [list(map(float, v)) for v in emb]
                norms = []
                for v in vecs:
                    s = 0.0
                    for x in v:
                        s += x * x
                    norms.append((s ** 0.5) + 1e-12)
                with _emb_lock:
                    _emb_matrix = vecs
                    _emb_norms = norms
                    _emb_ready.set()
        except Exception:
            with _emb_lock:
                _emb_ready.set()

    threading.Thread(target=_worker, name="embedding-indexer", daemon=True).start()


def _start_store_build_if_needed() -> None:
    """Start building/loading the corpus store in the background (idempotent)."""

    global _store_build_started
    with _store_lock:
        if _store is not None:
            _store_ready.set()
            return
        if _store_build_started:
            return
        _store_build_started = True

    def _worker() -> None:
        global _store, _store_built_at
        started = time.time()
        try:
            cached = _try_load_cache()
            if cached is not None:
                with _store_lock:
                    _store = cached
                    _store_built_at = time.time() - started
                    _store_ready.set()
                return

            built = _build_store()
            _save_cache(built)
            with _store_lock:
                _store = built
                _store_built_at = time.time() - started
                _store_ready.set()
        except Exception:
            with _store_lock:
                # Mark ready to avoid permanent waits; callers will see empty store.
                if _store is None:
                    _store = []
                _store_built_at = time.time() - started
                _store_ready.set()

    threading.Thread(target=_worker, name="corpus-indexer", daemon=True).start()


def _tokenize(text: str) -> frozenset[str]:
    """
    OPTIMIZED: Better tokenization for Urdu/English legal documents.
    Removed overly aggressive filtering to preserve context.
    """
    # Latin + Arabic/Urdu letters + digits
    parts = re.findall(r"[\w\u0600-\u06FF]+", (text or "").lower())
    
    # Only filter extreme stop words, keep legal context words
    stop = {
        "the", "a", "an", "and", "or", "but", "as", "is", "are", "was", "were", "be", "been",
        "it", "its", "that", "this", "these", "those", "i", "you", "he", "she", "we", "they",
        "at", "to", "in", "on", "by", "from", "with", "for", "of", "into", "through",
        "what", "why", "how", "who", "which", "when", "where",
        # Urdu stop words (minimal set - keep legal terms)
        "کہ", "تو", "ہے", "ہیں", "تھا", "تھی", "ہو", "یا", "اور"
    }
    
    out: list[str] = []
    for p in parts:
        if len(p) <= 2:  # Increased from 1 to catch more meaningful tokens
            continue
        if p in stop:
            continue
        out.append(p)
    return frozenset(out)


def _chunk_text(text: str, *, max_chars: int = 800, overlap: int = 200) -> list[str]:
    """
    OPTIMIZED: Better chunking for legal documents.
    Preserves sentence and clause boundaries.
    Increased overlap for better context preservation.
    """
    t = " ".join((text or "").split())
    if not t:
        return []

    chunks: list[str] = []
    i = 0
    n = len(t)
    
    while i < n:
        j = min(n, i + max_chars)
        
        # Try to break at sentence boundary first
        cut = t.rfind(". ", i, j)
        if cut != -1 and cut > i + 300:  # Only if we have enough content
            j = cut + 1
        else:
            # Try to break at clause boundary (e.g., after comma and space)
            cut_clause = t.rfind(", ", i, j)
            if cut_clause != -1 and cut_clause > i + 150:
                j = cut_clause + 1
        
        chunk = t[i:j].strip()
        if len(chunk) > 50:  # Only add meaningful chunks
            chunks.append(chunk)
        
        # Move forward with overlap to catch cross-boundary content
        i = max(i + (max_chars - overlap), j)
    
    return chunks


def _read_docx(path: Path) -> str:
    try:
        from docx import Document  # type: ignore
    except Exception as e:  # pragma: no cover
        raise RuntimeError("Missing dependency: python-docx") from e

    doc = Document(str(path))
    parts = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
    return "\n".join(parts)


def _read_pdf_pages(path: Path) -> list[str]:
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception as e:  # pragma: no cover
        raise RuntimeError("Missing dependency: pypdf") from e

    reader = PdfReader(str(path))
    pages: list[str] = []
    for p in reader.pages:
        try:
            pages.append(p.extract_text() or "")
        except Exception:
            pages.append("")
    return pages


def _corpus_signature() -> dict[str, dict[str, int]]:
    sig: dict[str, dict[str, int]] = {}

    exclude_dirs = set(DEFAULT_EXCLUDE_DIRS)
    raw_ex = os.environ.get(RAG_EXCLUDE_DIRS_ENV, "").strip()
    if raw_ex:
        exclude_dirs = {p.strip() for p in raw_ex.split(",") if p.strip()}

    def _is_excluded(path: Path) -> bool:
        return any(part in exclude_dirs for part in path.parts)
    
    # Files in root
    for name in CORPUS_FILES:
        p = WORKDIR / name
        if p.exists():
            st = p.stat()
            sig[str(p.relative_to(WORKDIR))] = {"size": int(st.st_size), "mtime": int(st.st_mtime)}

    include_archive = os.environ.get(RAG_INCLUDE_ARCHIVE_ENV, "").strip().lower() in ("1", "true", "yes", "on")

    # Files in data directory recursively. Keep this opt-in so the usable root
    # corpus is indexed quickly and reliably by default.
    if include_archive and DATA_DIR.exists():
        try:
            for p in DATA_DIR.rglob("*"):
                if _is_excluded(p):
                    continue
                if p.suffix.lower() in (".pdf", ".docx") and p.is_file():
                    st = p.stat()
                    sig[str(p.relative_to(WORKDIR))] = {"size": int(st.st_size), "mtime": int(st.st_mtime)}
        except Exception as e:
            logging.warning("Skipping archive corpus signature scan: %s", e)
    return sig


def _infer_category(path: str) -> str:
    """Infer a simple category for a document based on its path or name.

    Returns one of: 'constitution', 'case_law', 'law_sections'
    """
    s = (path or "").lower()
    if any(k in s for k in ("constit", "constitu", "constitution", "constut")):
        return "constitution"
    if any(k in s for k in ("case", "pld", "federal", "kpk", "punjab", "sindh")):
        return "case_law"
    return "law_sections"


def _try_load_cache() -> list[Chunk] | None:
    try:
        if not CACHE_PATH.exists():
            return None
        raw = CACHE_PATH.read_text(encoding="utf-8")
        obj: Any = json.loads(raw)
        if obj.get("version") != CACHE_VERSION:
            return None
        if obj.get("files") != _corpus_signature():
            return None
        if not obj.get("chunks"):
            return None

        out: list[Chunk] = []
        for item in obj.get("chunks", []) or []:
            source = str(item.get("source", ""))
            if not source:
                continue
            page = item.get("page")
            page_int = int(page) if isinstance(page, int) else None
            text = str(item.get("text", ""))
            folder = str(item.get("folder", ""))
            rel_path = str(item.get("rel_path", "")) or source
            toks = item.get("tokens")
            if isinstance(toks, list) and toks:
                tokens = frozenset(str(t) for t in toks if t)
            else:
                tokens = _tokenize(text)
            out.append(
                Chunk(
                    source=source,
                    page=page_int,
                    text=text,
                    tokens=tokens,
                    folder=folder,
                    rel_path=rel_path,
                )
            )

        return out
    except Exception:
        return None


def _save_cache(chunks: list[Chunk]) -> None:
    try:
        payload = {
            "version": CACHE_VERSION,
            "files": _corpus_signature(),
            "chunks": [
                {
                    "source": c.source,
                    "page": c.page,
                    "text": c.text,
                    "tokens": sorted(list(c.tokens))[:400],
                    "folder": c.folder,
                    "rel_path": c.rel_path,
                }
                for c in chunks
            ],
        }
        CACHE_PATH.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except Exception:
        # cache is best-effort
        return


def _build_store() -> list[Chunk]:
    chunks: list[Chunk] = []

    exclude_dirs = set(DEFAULT_EXCLUDE_DIRS)
    raw_ex = os.environ.get(RAG_EXCLUDE_DIRS_ENV, "").strip()
    if raw_ex:
        exclude_dirs = {p.strip() for p in raw_ex.split(",") if p.strip()}

    def _is_excluded(path: Path) -> bool:
        return any(part in exclude_dirs for part in path.parts)
    
    # 1. Gather all files
    files_to_process: list[Path] = []
    for name in CORPUS_FILES:
        p = WORKDIR / name
        if p.exists():
            files_to_process.append(p)

    include_archive = os.environ.get(RAG_INCLUDE_ARCHIVE_ENV, "").strip().lower() in ("1", "true", "yes", "on")

    if include_archive and DATA_DIR.exists():
        try:
            for p in DATA_DIR.rglob("*"):
                if _is_excluded(p):
                    continue
                if p.suffix.lower() in (".pdf", ".docx") and p.is_file():
                    files_to_process.append(p)
        except Exception as e:
            logging.warning("Skipping archive corpus scan: %s", e)

    # 2. Process each file
    for path in files_to_process:
        rel_path = path.relative_to(WORKDIR)
        rel_path_str = rel_path.as_posix()
        folder_name = rel_path.parent.name if rel_path.parent != Path(".") else ""
        
        try:
            if path.suffix.lower() == ".pdf":
                pages = _read_pdf_pages(path)
                for idx, page_text in enumerate(pages, start=1):
                    if not page_text.strip(): continue
                    for piece in _chunk_text(page_text):
                        chunks.append(
                            Chunk(
                                source=path.name,
                                page=idx,
                                text=piece,
                                tokens=_tokenize(piece),
                                folder=folder_name,
                                rel_path=rel_path_str,
                            )
                        )
            elif path.suffix.lower() == ".docx":
                doc_text = _read_docx(path)
                if doc_text.strip():
                    for piece in _chunk_text(doc_text):
                        chunks.append(
                            Chunk(
                                source=path.name,
                                page=None,
                                text=piece,
                                tokens=_tokenize(piece),
                                folder=folder_name,
                                rel_path=rel_path_str,
                            )
                        )
        except Exception as e:
            print(f"Error processing {path}: {e}")

    return chunks


def _get_store(*, block: bool = True, timeout: float | None = None) -> list[Chunk]:
    """Return the in-memory corpus store.

    If the store is not ready:
    - starts background build (idempotent)
    - returns [] immediately when block=False
    - waits up to timeout when block=True
    """

    if _store is not None:
        return _store

    _start_store_build_if_needed()
    if not block:
        return []

    _store_ready.wait(timeout=timeout)
    return _store or []


def _token_retrieve(query: str, *, k: int = 10, block: bool = False, timeout: float | None = None) -> list[Chunk]:
    """Token/keyword based retrieval (works offline, but weak for Urdu→English matching)."""
    store = _get_store(block=block, timeout=timeout)
    q_tokens = _tokenize(query)
    
    if not store:
        return []
    
    # Return empty only if absolutely no query
    if not q_tokens and not query.strip():
        return []

    q_terms = _expand_query_terms(q_tokens)
    q_lower = query.lower().strip()
    
    scored: list[tuple[float, int, Chunk]] = []

    # Strategy 1: Exact phrase matching (highest priority)
    phrase_matches = []
    # Check for multi-word phrases from query
    query_phrases = [w for w in query.split() if len(w) > 3]  # Words longer than 3 chars
    
    for i, ch in enumerate(store):
        ch_lower = ch.text.lower()
        
        # === SCORING LOGIC (Multi-pass) ===
        
        # Pass 1: Exact phrase matching
        exact_phrase_score = 0.0
        for phrase in query_phrases:
            if phrase.lower() in ch_lower:
                exact_phrase_score += 5.0
        
        # Pass 2: Token overlap scoring (improved)
        overlap = 0
        for t in q_tokens:
            if t in ch.tokens:
                overlap += 1
        
        # Pass 3: Expanded query term matching
        expanded_overlap = 0
        for t in q_terms:
            if t in ch.tokens:
                expanded_overlap += 1
        
        # Skip only if absolutely no relevance found
        if overlap == 0 and expanded_overlap == 0 and exact_phrase_score == 0:
            continue

        chunk_len = len(ch.text.split())
        
        # === FINAL SCORE CALCULATION ===
        
        # Adjust scoring based on chunk quality
        if chunk_len < 20:
            # Small chunks: lower token score but higher exact match
            token_score = (overlap * 2.5) + (expanded_overlap * 0.8)
            exact_boost = 2.0
        elif chunk_len > 200:
            # Very long chunks: penalize slightly
            token_score = (overlap * 3.5) + (expanded_overlap * 1.2)
            exact_boost = 1.5
        else:
            # Optimal chunk size
            token_score = (overlap * 4.0) + (expanded_overlap * 1.3)
            exact_boost = 1.8

        # Language match bonus (Urdu/Arabic script)
        lang_bonus = 1.6 if (_contains_arabic_script(ch.text) and _contains_arabic_script(query)) else 1.0
        
        # Source credibility
        source_bonus = 1.3 if ch.source.lower().endswith('.pdf') else 1.1
        
        # Semantic bonus for legal concepts
        semantic_bonus = 0.0
        legal_keywords_query = [t for t in q_terms if t in ("arrest", "custody", "detention", "warrant", "bail", "release", "bond", "fir", "section", "article")]
        if legal_keywords_query:
            ch_lower = ch.text.lower()
            for keyword in legal_keywords_query:
                if keyword in ch_lower:
                    semantic_bonus += 2.5
        
        # Recency bonus (assuming PDFs from key files are prioritized)
        key_sources = ("penal", "constitution", "fir", "procedure")
        recency_bonus = 1.0
        if any(key in ch.source.lower() for key in key_sources):
            recency_bonus = 1.4
        
        # FINAL: Combine all scores
        final_score = ((token_score * lang_bonus * source_bonus * recency_bonus) 
                      + (exact_phrase_score * exact_boost) 
                      + semantic_bonus)
        
        scored.append((final_score, -chunk_len, ch))

    # === SORTING & FALLBACK ===
    
    # Sort by score, then by chunk length (prefer longer meaningful chunks)
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    
    results = [c for _, _, c in scored[:k]]
    
    # Fallback: If we found very few results, try a more lenient approach
    if len(results) < 3 and len(scored) > 0:
        # Include all scored results even with lower scores
        results = [c for _, _, c in scored[:min(k, len(scored))]]
    
    logging.debug(f"_token_retrieve: query='{query[:50]}', found={len(results)}, total_candidates={len(scored)}, k={k}")
    
    return results


def _cosine_scores(query_vec, matrix, norms):
    """Compute cosine scores against matrix (numpy or python-list)."""
    try:
        import numpy as np  # type: ignore
        q = np.asarray(query_vec, dtype="float32")
        qn = float(np.linalg.norm(q) + 1e-12)
        # matrix: [N, D], norms: [N]
        dots = matrix @ q
        return (dots / (norms * qn)).tolist()
    except Exception:
        # Python fallback
        q = list(map(float, query_vec))
        s = 0.0
        for x in q:
            s += x * x
        qn = (s ** 0.5) + 1e-12
        out = []
        for i, v in enumerate(matrix):
            dot = 0.0
            for a, b in zip(v, q):
                dot += a * b
            out.append(dot / (norms[i] * qn))
        return out


def _embed_retrieve(
    query: str,
    *,
    k: int = 10,
    block: bool = False,
    timeout: float | None = None,
    min_score: float = 0.20,
) -> list[Chunk]:
    """
    Multilingual embedding retrieval (if sentence-transformers installed).
    Returns [] when embeddings aren't available.
    """
    store = _get_store(block=block, timeout=timeout)
    if not store or not (query or "").strip():
        return []

    model = _get_embedding_model()
    if model is None:
        return []

    # Ensure embeddings are built
    _start_embedding_build_if_needed()
    if block:
        _emb_ready.wait(timeout=timeout)

    with _emb_lock:
        mat = _emb_matrix
        norms = _emb_norms

    if mat is None or norms is None:
        return []

    q = model.encode([f"query: {query}"], normalize_embeddings=False, show_progress_bar=False)[0]
    scores = _cosine_scores(q, mat, norms)

    # Take top candidates, then filter by threshold
    top_idx = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[: max(k * 6, 30)]
    picked = [(scores[i], store[i]) for i in top_idx if scores[i] >= min_score]
    picked.sort(key=lambda x: x[0], reverse=True)
    results = [c for _, c in picked[:k]]
    logging.debug(
        "_embed_retrieve: query='%s', model=%s, found=%d, min_score=%.2f",
        query[:50],
        _emb_model_name,
        len(results),
        min_score,
    )
    return results


def _dedupe_chunks(chunks: list[Chunk], *, k: int) -> list[Chunk]:
    seen: set[tuple[str, int | None, str]] = set()
    out: list[Chunk] = []
    for ch in chunks:
        key = (ch.rel_path or ch.source, ch.page, (ch.text or "")[:120])
        if key in seen:
            continue
        seen.add(key)
        out.append(ch)
        if len(out) >= k:
            break
    return out


def _retrieve(
    query: str,
    *,
    k: int = 10,
    block: bool = False,
    timeout: float | None = None,
    min_embed_score: float | None = None,
) -> list[Chunk]:
    """
    Hybrid retrieval:
    - embeddings (multilingual) when available
    - token retrieval as a backup
    - query variants (Urdu/Roman Urdu → English) to match mostly-English PDFs
    """
    # Defaults: be lenient; better to return some context than nothing.
    if min_embed_score is None:
        try:
            min_embed_score = float(os.environ.get("RAG_MIN_EMBED_SCORE", "0.20"))
        except Exception:
            min_embed_score = 0.20

    # Build query variants
    queries: list[str] = []
    q0 = (query or "").strip()
    if q0:
        queries.append(q0)

    # If query is Urdu/Roman Urdu and corpus is English-heavy, always try English variant.
    api_key = os.environ.get(GROQ_API_KEY_ENV, "").strip() or HARDCODED_GROQ_KEY.strip()
    model = os.environ.get(GROQ_MODEL_ENV, DEFAULT_MODEL).strip() or DEFAULT_MODEL
    try:
        if api_key and (_contains_arabic_script(q0) or (not _contains_arabic_script(q0) and any(w in q0.lower() for w in ("kya", "ka", "ke", "ki", "bail", "giraft", "zamanat", "dafah")))):
            eng = _enforce_language(api_key, model=model, text=q0, language="en")
            if eng and eng.strip() and eng.strip().lower() != q0.strip().lower():
                queries.append(eng.strip())
    except Exception:
        logging.exception("Query translation for retrieval variants failed")

    # Execute retrieval across variants and merge
    merged: list[Chunk] = []
    use_embed = _env_flag("RAG_USE_EMBEDDINGS", default=True)
    for q in queries[:2]:
        if use_embed:
            merged.extend(_embed_retrieve(q, k=max(8, k), block=block, timeout=timeout, min_score=float(min_embed_score)))
        merged.extend(_token_retrieve(q, k=max(8, k), block=block, timeout=timeout))

    # If still weak, broaden token retrieval once more (no extra translation call)
    if len(merged) < 4 and q0:
        merged.extend(_token_retrieve(q0, k=max(12, k * 2), block=block, timeout=timeout))

    merged = _dedupe_chunks(merged, k=max(12, k))
    logging.debug("_retrieve(hybrid): query='%s', variants=%d, merged=%d, k=%d", q0[:50], len(queries), len(merged), k)
    return merged[:k]


def _groq_chat(api_key: str, *, model: str, messages: list[dict[str, str]]) -> str:
    payload = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 700,
        "messages": messages,
    }

    data = json.dumps(payload).encode("utf-8")
    req = Request(
        GROQ_CHAT_URL,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        },
    )

    try:
        with urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        raise RuntimeError(f"Groq API error ({e.code}). {body[:200]}")
    except URLError as e:
        raise RuntimeError(f"Network error. {e}")

    try:
        parsed: Any = json.loads(raw)
        return str(parsed["choices"][0]["message"]["content"])
    except Exception:
        raise RuntimeError("Bad response from Groq API")


def _is_groq_rate_limit_error(exc: BaseException) -> bool:
    msg = str(exc)
    low = msg.lower()
    return "429" in msg or "rate limit" in low or "too many requests" in low


def _openai_chat(api_key: str, *, model: str, messages: list[dict[str, str]]) -> str:
    payload = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 700,
        "messages": messages,
    }

    data = json.dumps(payload).encode("utf-8")
    req = Request(
        OPENAI_CHAT_URL,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        },
    )

    try:
        with urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        raise RuntimeError(f"OpenAI API error ({e.code}). {body[:200]}")
    except URLError as e:
        raise RuntimeError(f"Network error. {e}")

    try:
        parsed: Any = json.loads(raw)
        return str(parsed["choices"][0]["message"]["content"])
    except Exception:
        raise RuntimeError("Bad response from OpenAI API")


def _arabic_ratio(text: str) -> float:
    if not text:
        return 0.0
    total = 0
    arabic = 0
    for ch in text:
        if ch.isspace():
            continue
        total += 1
        o = ord(ch)
        if 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F or 0x08A0 <= o <= 0x08FF:
            arabic += 1
    if total == 0:
        return 0.0
    return arabic / total


def _contains_latin_letters(text: str) -> bool:
    for ch in text or "":
        o = ord(ch)
        if 0x0041 <= o <= 0x005A or 0x0061 <= o <= 0x007A:
            return True
    return False


def _contains_arabic_script(text: str) -> bool:
    for ch in text or "":
        o = ord(ch)
        if 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F or 0x08A0 <= o <= 0x08FF:
            return True
    return False

def _simple_english_to_urdu(text: str) -> str:
    """
    Best-effort word-level fallback translation for common legal terms.
    This is a lightweight offline fallback when external translators are unavailable.
    """
    try:
        mapping = {
            "penal code": "پینل کوڈ",
            "penal": "فوجداری",
            "constitution": "دستور",
            "bail": "ضمانت",
            "arrest": "گرفتاری",
            "arrested": "گرفتار",
            "custody": "حراست",
            "detention": "حراست",
            "court": "عدالت",
            "judge": "جج",
            "police": "پولیس",
            "fir": "مقدمہ",
            "section": "دفعہ",
            "article": "آرٹیکل",
            "rights": "حقوق",
            "right": "حق",
            "complaint": "شکایت",
            "charge": "الزام",
            "evidence": "شواہد",
            "law": "قانون",
            "procedure": "طریقہ کار",
            "release": "رہائی",
            "file": "درخواست",
            "detained": "حراست",
            "arresting": "گرفتار کرنا",
        }
        out = text or ""
        # Replace longer phrases first
        for eng in sorted(mapping.keys(), key=lambda k: -len(k)):
            pat = re.compile(r"\b" + re.escape(eng) + r"\b", flags=re.IGNORECASE)
            out = pat.sub(mapping[eng], out)
        return out
    except Exception:
        return text


def _simple_english_to_roman(text: str) -> str:
    """
    Convert English -> Urdu (word-mapped) -> Romanize as a fallback for Roman Urdu.
    """
    try:
        ur = _simple_english_to_urdu(text)
   # If no Urdu words were produced, return original text
        if ur == (text or ""):
            return text
        return _romanize_urdu(ur)
    except Exception:
        return text


def _expand_query_terms(tokens: frozenset[str]) -> set[str]:
    """
    OPTIMIZED: Expanded term mapping for legal queries in Urdu/English.
    Includes Pakistani legal terminology.
    """
    expansions = {
        # Arrest/Detention
        "arrest": {"apprehend", "apprehended", "apprehension", "detain", "detained", "detention", "custody", "warrant", "police", "prisoner", "escape", "گرفتار", "گرفتاری", "حراست"},
        "graftari": {"apprehend", "detain", "detention", "custody", "warrant", "arrest", "گرفتار"},
        "گرفتار": {"arrest", "apprehend", "detention", "custody", "warrant", "police"},
        "حراست": {"custody", "detention", "arrest", "detain", "prisoner"},
        
        # Bail/Release
        "bail": {"release", "bond", "surety", "guarantee", "provisional", "relief", "ضمانت", "رہائی"},
        "release": {"bail", "bond", "liberation", "freedom", "discharge", "رہائی"},
        "ضمانت": {"bail", "bond", "surety", "guarantee"},
        "رہائی": {"release", "discharge", "freedom"},
        
        # Rights
        "rights": {"right", "lawful", "legal", "entitled", "entitlement", "haq", "حق", "حقوق"},
        "haq": {"rights", "right", "entitled", "lawful"},
        "حق": {"rights", "entitled", "lawful", "legal"},
        
        # Custody/Detention
        "custody": {"arrest", "detain", "detained", "detention", "prisoner", "police", "حراست", "گرفتاری"},
        "detention": {"arrest", "detain", "detained", "custody", "prisoner", "police", "حراست"},
        
        # Police
        "police": {"officer", "public", "servant", "arrest", "detain", "custody", "پولیس", "اہلکار"},
        "پولیس": {"police", "officer", "arrest", "custody"},
        
        # FIR/Case
        "fir": {"first", "information", "report", "case", "complaint", "رپورٹ", "مقدمہ"},
        "case": {"fir", "matter", "proceeding", "suit", "litigation", "مقدمہ"},
        "مقدمہ": {"case", "suit", "matter", "proceeding"},
        
        # Section/Article
        "section": {"article", "clause", "provision", "rule", "law", "statute", "دفعہ"},
        "article": {"section", "clause", "provision", "constitution"},
        "دفعہ": {"section", "clause", "provision", "law"},
        
        # Legal Procedure
        "procedure": {"process", "method", "steps", "طریقہ", "کاروائی"},
        "court": {"judge", "judicial", "trial", "hearing", "عدالت", "قاضی"},
        "عدالت": {"court", "judge", "judicial", "trial"},
        
        # Crimes/Offenses
        "crime": {"offense", "offence", "wrongdoing", "violation", "جرم", "قانون"},
        "murder": {"kill", "killing", "death", "homicide", "قتل"},
        "قتل": {"murder", "kill", "death", "killing"},
        
        # Pakistan-specific
        "pakistan": {"pakistani", "pak", "penal", "code", "constitution"},
        "penal": {"code", "criminal", "offense", "crime", "punishment"},
    }

    expanded: set[str] = set(tokens)
    for token in tokens:
        # Add direct expansions
        if token in expansions:
            expanded.update(expansions[token])
        
        # Try lowercase versions
        token_lower = token.lower()
        if token_lower in expansions:
            expanded.update(expansions[token_lower])
    
    return expanded


def _groq_reachable(timeout: int = 2) -> bool:
    try:
        host = "api.groq.com"
        with socket.create_connection((host, 443), timeout=timeout):
            return True
    except Exception:
        return False


def _fallback_answer_from_context(query: str, ctx: list[Chunk], language: str) -> str | None:
    if not ctx:
        return None

    excerpts: list[str] = []
    for ch in ctx[:2]:
        snippet = " ".join((ch.text or "").split())
        if len(snippet) > 260:
            snippet = snippet[:260] + "..."
        excerpts.append(snippet)

    # Keep fallback answers grounded strictly in the retrieved context.
    header_en = "Relevant local excerpts from your documents:"
    header_ur = "آپ کے مقامی دستاویزات کے متعلقہ اقتباسات:"
    header_ru = "Neeche local documents ke relevant excerpts hain:"

    if language == "ur":
        return header_ur + "\n\n" + "\n\n".join(excerpts)
    if language == "roman_ur":
        return header_ru + "\n\n" + "\n\n".join(excerpts)
    return header_en + "\n\n" + "\n\n".join(excerpts)


def _enforce_language(api_key: str, *, model: str, text: str, language: str) -> str:
    """Best-effort: ensure the response matches the requested language/script.

    This function prefers high-quality translations via OpenAI/Groq when available.
    If external services are not reachable or keys are not configured, it falls back
    to a lightweight, rule-based word-mapping translator for a minimal Urdu/RomanUrdu
    experience (covers common legal words).
    """

    lang = (language or "en").strip().lower()
    if lang not in ("en", "ur", "roman_ur"):
        lang = "en"

    ratio = _arabic_ratio(text)
    has_latin = _contains_latin_letters(text)
    has_arabic = _contains_arabic_script(text)

    openai_api_key = os.environ.get(OPENAI_API_KEY_ENV, "").strip()
    openai_model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"

    def _translate_with_openai(target_language: str, source_text: str) -> str:
        if not openai_api_key:
            raise RuntimeError("OpenAI key not configured")
        if target_language == "ur":
            messages = [
                {
                    "role": "system",
                    "content": (
                        "Translate the user's text into Urdu (Arabic script) only. "
                        "Do not include English or Roman Urdu. Do not add labels."
                    ),
                },
                {"role": "user", "content": source_text},
            ]
        else:
            messages = [
                {
                    "role": "system",
                    "content": (
                        "Translate the user's text into Roman Urdu (Latin alphabet) only. "
                        "Do not use Urdu/Arabic script. Do not add labels."
                    ),
                },
                {"role": "user", "content": source_text},
            ]
        return _openai_chat(openai_api_key, model=openai_model, messages=messages).strip()

    # Urdu requested: prefer script-only Urdu
    if lang == "ur":
        if ratio >= 0.15 and not has_latin:
            return text

        # Try OpenAI first if configured
        if openai_api_key:
            try:
                out = _translate_with_openai("ur", text)
                if _arabic_ratio(out) >= 0.15 and not _contains_latin_letters(out):
                    return out
            except Exception:
                logging.exception("OpenAI Urdu translation failed; falling back to Groq/Open-source methods")

        # Try Groq translator if reachable
        try:
            if api_key and _groq_reachable(timeout=2):
                messages = [
                    {
                        "role": "system",
                        "content": (
                            "You are a translator. Translate the user's text into Urdu (Urdu/Arabic script) ONLY. "
                            "Do NOT include English or Roman Urdu. Do NOT include any Latin letters (a-z). "
                            "Keep headings and bullets."
                        ),
                    },
                    {"role": "user", "content": text},
                ]
                out = _groq_chat(api_key, model=model, messages=messages).strip()
                if _arabic_ratio(out) >= 0.15 and not _contains_latin_letters(out):
                    return out
        except Exception:
            logging.exception("Groq Urdu translation failed or Groq unreachable")

        # Offline fallback: best-effort, word-level mapping
        try:
            mapped = _simple_english_to_urdu(text)
            if mapped and mapped.strip() != (text or "").strip():
                return mapped
        except Exception:
            pass

        return "معذرت، میں اس وقت اردو میں جواب نہیں دے سکتا۔"

    # Roman Urdu requested: prefer Latin-only output
    if lang == "roman_ur":
        if openai_api_key:
            try:
                out = _translate_with_openai("roman_ur", text)
                if not _contains_arabic_script(out):
                    return out
            except Exception:
                logging.exception("OpenAI Roman Urdu translation failed; falling back to Groq/heuristics")

        try:
            if api_key and _groq_reachable(timeout=2):
                messages = [
                    {
                        "role": "system",
                        "content": (
                            "You are a translator. Convert the user's text into Roman Urdu (Latin alphabet) ONLY. "
                            "Do NOT use Urdu/Arabic script. Do NOT add labels like 'English:' or 'Roman Urdu:'. "
                            "Avoid English unless unavoidable."
                        ),
                    },
                    {"role": "user", "content": text},
                ]
                out = _groq_chat(api_key, model=model, messages=messages).strip()
                if not _contains_arabic_script(out):
                    return out
        except Exception:
            logging.exception("Groq Roman Urdu translation failed or Groq unreachable")

        # Offline fallback: map English words to Urdu then romanize
        try:
            rom = _simple_english_to_roman(text)
            if rom and rom.strip():
                return rom
        except Exception:
            pass

        # Best-effort English fallback
        return text

    # If English requested but input has heavy Urdu script, try to translate to English via Groq (if available)
    if lang == "en" and ratio >= 0.20:
        try:
            if api_key and _groq_reachable(timeout=2):
                messages = [
                    {
                        "role": "system",
                        "content": "You are a translator. Translate the user's text into English ONLY.",
                    },
                    {"role": "user", "content": text},
                ]
                return _groq_chat(api_key, model=model, messages=messages).strip()
        except Exception:
            logging.exception("Groq English translation failed")

    return text


def _no_answer_message(language: str, *, has_uploaded_document: bool = False) -> str:
    """
    OPTIMIZED: More helpful no-answer messages with retry suggestions.
    """
    lang = (language or "en").strip().lower()
    if lang not in ("en", "ur", "roman_ur"):
        lang = "en"

    if has_uploaded_document:
        if lang == "ur":
            return "اپ لوڈ کی گئی دستاویز میں اس سوال سے متعلق معلومات موجود نہیں ہیں۔"
        if lang == "roman_ur":
            return "Is query ke liye uploaded document mein relevant maloomat mojood nahi hain."
        return "The uploaded document does not contain relevant information for this query."

    if lang == "ur":
        return (
            "معذرت، میں نے موجودہ دستاویزات میں اس سوال کا براہ راست جواب نہیں پایا۔\n\n"
            "آپ کوشش کر سکتے ہیں:\n"
            "• سوال کو سادہ الفاظ میں دوبارہ پوچھیں\n"
            "• کلیدی الفاظ شامل کریں (مثلاً 'دفعہ'، 'قانون'، 'حقوق')\n"
            "• متعلقہ فائل کا نام بتائیں (مثلاً 'پینل کوڈ'، 'دستور')"
        )
    if lang == "roman_ur":
        return (
            "Maafi chahta hoon, maine current documents mein is sawal ka braah e raast jawab nahi paaya.\n\n"
            "Aap koshish kar sakte hain:\n"
            "• Sawal ko sadah alfaaz mein dobara poochhein\n"
            "• Keyword shamil karein (jaise 'dafah', 'qanoon', 'haqooq')\n"
            "• Mutalliq file ka naam batayein (jaise 'Penal Code', 'Constitution')"
        )
    
    return (
        "I couldn't find a direct answer in the provided documents.\n\n"
        "You can try:\n"
        "• Rephrase your question in simpler terms\n"
        "• Include relevant keywords (e.g., 'section', 'law', 'rights')\n"
        "• Mention the relevant document (e.g., 'Penal Code', 'Constitution')"
    )


def _localize_text(api_key: str, *, model: str, text: str, language: str) -> str:
    lang = (language or "en").strip().lower()
    if lang not in ("en", "ur", "roman_ur"):
        lang = "en"
    if lang == "en":
        return text

    if lang == "roman_ur":
        # Produce Roman Urdu by first attempting a high-quality translation,
        # then falling back to a lightweight, word-mapped romanization.
        try:
            urdu_text = _enforce_language(api_key, model=model, text=text, language="ur")
            if urdu_text and _arabic_ratio(urdu_text) >= 0.05:
                return _romanize_urdu(urdu_text)
        except Exception:
            logging.exception("Primary Urdu->Roman localization failed")

        # Offline fallback: map words and romanize
        try:
            rom = _simple_english_to_roman(text)
            if rom and rom.strip():
                return rom
        except Exception:
            pass
        return text

    try:
        localized = _enforce_language(api_key, model=model, text=text, language=lang)
        return localized.strip() or text
    except Exception:
        return text


def _romanize_urdu(text: str) -> str:
    s = text or ""
    replacements = [
        ("تش", "tash"),
        ("چ", "ch"),
        ("ش", "sh"),
        ("خ", "kh"),
        ("غ", "gh"),
        ("ژ", "zh"),
        ("ق", "q"),
        ("گ", "g"),
        ("ک", "k"),
        ("ج", "j"),
        ("پ", "p"),
        ("ٹ", "t"),
        ("ڈ", "d"),
        ("ڑ", "r"),
        ("ث", "s"),
        ("ص", "s"),
        ("ض", "z"),
        ("ظ", "z"),
        ("ع", "a"),
        ("ح", "h"),
        ("ہ", "h"),
        ("ھ", "h"),
        ("ف", "f"),
        ("ت", "t"),
        ("س", "s"),
        ("ز", "z"),
        ("ر", "r"),
        ("د", "d"),
        ("ب", "b"),
        ("م", "m"),
        ("ن", "n"),
        ("ل", "l"),
        ("و", "o"),
        ("ی", "y"),
        ("ے", "e"),
        ("ا", "a"),
        ("آ", "aa"),
        ("ء", "'"),
        ("ؤ", "o"),
        ("ئ", "i"),
        ("ً", ""),
        ("ٌ", ""),
        ("ٍ", ""),
        ("َ", ""),
        ("ُ", ""),
        ("ِ", ""),
        ("ّ", ""),
        ("ْ", ""),
        ("ٰ", "a"),
        ("۔", "."),
        ("،", ","),
        ("؟", "?"),
        ("؛", ";"),
        ("٪", "%"),
    ]

    for old, new in replacements:
        s = s.replace(old, new)

    # Remove remaining Arabic-script marks while preserving any Latin content.
    out_chars: list[str] = []
    for ch in s:
        o = ord(ch)
        if 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F or 0x08A0 <= o <= 0x08FF:
            continue
        out_chars.append(ch)

    return "".join(out_chars)


def _guess_ext_from_magic(blob: bytes) -> str:
    if len(blob) >= 5 and blob[:5] == b"%PDF-":
        return ".pdf"
    if len(blob) >= 4 and blob[:4] == b"%PDF":
        return ".pdf"
    # DOCX / XLSX / ZIP family
    if len(blob) >= 4 and blob[:2] == b"PK":
        return ".docx"
    return ""


def _bytes_from_cgi_file_field(fileitem: Any) -> bytes:
    """Read uploaded bytes from a cgi.FieldStorage field (file may be spooled to disk)."""
    data = b""
    fp = getattr(fileitem, "file", None)
    if fp is not None:
        try:
            if hasattr(fp, "seek"):
                fp.seek(0)
        except Exception:
            pass
        try:
            data = fp.read() or b""
        except Exception:
            data = b""
    if not data:
        val = getattr(fileitem, "value", None)
        if isinstance(val, bytes):
            data = val
        elif isinstance(val, str):
            data = val.encode("utf-8", errors="replace")
    return data


def _pick_cgi_file_field(fs: Any) -> Any | None:
    """Find the best file field: prefer name 'file' (any case), else first part with a filename or non-empty body."""
    try:
        if "file" in fs:
            return fs["file"]
    except Exception:
        pass
    try:
        for key in fs.keys():
            if str(key).lower() == "file":
                return fs[key]
    except Exception:
        pass
    try:
        for key in fs.keys():
            cand = fs[key]
            if isinstance(cand, list):
                cand = cand[0] if cand else None
            if cand is None:
                continue
            if getattr(cand, "filename", None):
                return cand
    except Exception:
        pass
    return None


def _extract_file_email_fallback(raw: bytes, content_type: str) -> tuple[str, bytes]:
    """Parse multipart/alternative with email.message when cgi.FieldStorage drops content (Windows/WebKit edge cases)."""
    if "multipart" not in (content_type or "").lower() or not raw:
        return "", b""
    try:
        header = (
            b"Content-Type: "
            + content_type.encode("ascii", errors="replace")
            + b"\r\nMIME-Version: 1.0\r\n\r\n"
        )
        msg = message_from_bytes(header + raw, policy=email.policy.default)
        if not msg.is_multipart():
            return "", b""
        match_file = b""
        match_name = ""
        largest = b""
        largest_name = ""
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            cd = part.get("Content-Disposition") or ""
            if "form-data" not in cd:
                continue
            fname = part.get_filename()
            pl = part.get_payload(decode=True)
            if pl is None:
                pl = b""
            if not isinstance(pl, bytes):
                pl = bytes(pl)
            disp_name = ""
            try:
                disp_name = part.get_param("name", header="content-disposition") or ""
            except Exception:
                pass
            if str(disp_name).lower() == "file" and pl:
                match_file = pl
                match_name = (fname or "upload.bin").strip()
                break
            if fname and len(pl) > len(largest):
                largest = pl
                largest_name = (fname or "").strip()
        if match_file:
            return os.path.basename(match_name), match_file
        if largest:
            return os.path.basename(largest_name), largest
        return "", b""
    except Exception:
        logging.exception("email multipart fallback failed")
    return "", b""


def _default_query_for_uploaded_doc(language: str) -> str:
    """When the user attaches a file without typing a question, use this as the LLM/RAG query."""
    lang = (language or "en").strip().lower()
    if lang not in ("en", "ur", "roman_ur"):
        lang = "en"
    if lang == "ur":
        return (
            "براہ کرم اس دستاویز کو پڑھیں اور اہم نکات اردو میں سمجھائیں: مختصر خلاصہ، "
            "اہم تاریخیں اور فریقین، اور اگلے ممکنہ قانونی اقدامات۔ اگر یہ ایف آئی آر ہے تو بتائیں کہ اس کا کیا مطلب ہے اور عام طور پر آگے کیا ہوتا ہے۔"
        )
    if lang == "roman_ur":
        return (
            "Meherbani karke yeh document parhein aur important points Roman Urdu mein batayein: chhota sa summary, "
            "important dates aur parties, aur aglay mumkin legal steps. Agar yeh FIR hai to batayein is ka matlab kya hai aur aam tor par aage kya hota hai."
        )
    return (
        "Please read the attached document and explain the main points in clear, simple language: a brief summary, "
        "key dates and parties, and sensible next steps. If it is an FIR or police report, say what it means and what usually happens next."
    )


def _document_processing_failed_message(language: str) -> str:
    lang = (language or "en").strip().lower()
    if lang not in ("en", "ur", "roman_ur"):
        lang = "en"
    if lang == "ur":
        return "دستاویز درست طریقے سے پراسیس نہیں ہو سکی۔ براہ کرم دوبارہ اپ لوڈ کریں یا فائل فارمیٹ چیک کریں۔"
    if lang == "roman_ur":
        return "Dastavez durust tareeqay se process nahi ho saki. Barah-e-karam dobara upload karein ya file format check karein."
    return "The document could not be processed properly. Please re-upload or check the file format."


def _error_answer(language: str, err: str) -> str:
    lang = (language or "en").strip().lower()
    if lang not in ("en", "ur", "roman_ur"):
        lang = "en"

    err_l = (err or "").lower()
    is_rate_limit = "(429)" in err_l or " 429" in err_l or "rate limit" in err_l
    is_network = "network error" in err_l or "timed out" in err_l or "urlerror" in err_l

    if is_rate_limit:
        if lang == "ur":
            return "معذرت، اس وقت سروس پر زیادہ درخواستیں ہیں۔ براہِ کرم کچھ دیر بعد دوبارہ کوشش کریں۔"
        if lang == "roman_ur":
            return "Maazrat, is waqt service par zyada requests hain. Meherbani karke thori der baad dobara koshish karein."
        return "Sorry, the service is busy right now (rate limit). Please try again in a minute."

    if is_network:
        if lang == "ur":
            return "معذرت، نیٹ ورک مسئلہ ہے۔ براہِ کرم اپنا انٹرنیٹ چیک کریں اور دوبارہ کوشش کریں۔"
        if lang == "roman_ur":
            return "Maazrat, network masla hai. Meherbani karke internet check karein aur dobara koshish karein."
        return "Sorry, there was a network issue. Please check your connection and try again."

    if lang == "ur":
        return "معذرت، اس وقت جواب تیار نہیں ہو سکا۔ براہِ کرم دوبارہ کوشش کریں۔"
    if lang == "roman_ur":
        return "Maazrat, is waqt jawab tayyar nahi ho saka. Meherbani karke dobara koshish karein."
    return "Sorry, I couldn't generate an answer right now. Please try again."


def _sanitize_history(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []

    out: list[dict[str, str]] = []
    for item in raw[-14:]:
        if not isinstance(item, dict):
            continue

        role = item.get("role")
        if role not in ("user", "assistant"):
            continue

        content = str(item.get("content", "") or "").strip()
        if not content:
            continue

        out.append({"role": role, "content": content[:1400]})

    return out[-10:]


def _build_prompt(
    query: str,
    ctx: list[Chunk],
    *,
    history: list[dict[str, str]],
    language: str,
    indexing: bool = False,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    context_lines: list[str] = []
    citations: list[dict[str, str]] = []

    seen: set[str] = set()
    for ch in ctx:
        label = ch.source
        if ch.page is not None:
            label = f"{label} (p. {ch.page})"

        if label not in seen:
            seen.add(label)
            citations.append({"label": label, "path": ch.rel_path, "page": ch.page})

        context_lines.append(f"[Source: {label}]\n{ch.text}")

    context_block = "\n\n".join(context_lines)

    lang = (language or "en").strip().lower()
    if lang not in ("en", "ur", "roman_ur"):
        lang = "en"

    if lang == "ur":
        language_rules = (
            "اردو میں جواب دیں (اردو اسکرپٹ میں)۔ انگریزی یا رومن اردو شامل نہ کریں۔ "
            "کوئی لیبل جیسے 'انگریزی:' یا مخلوط زبانیں نہ شامل کریں۔ "
            "صرف فراہم کردہ سیاق و سباق استعمال کریں۔ پہلے 'Context' کو غور سے پڑھیں اور اسی سے جواب نکالیں۔ "
            "جواب آسان، دوست انہ اور سمجھنے میں آسان الفاظ میں دیں۔ "
            "اگر جواب اپ لوڈ کی گئی دستاویز کے سیاق پر مبنی ہو تو ابتدا میں لکھیں: 'اپ لوڈ کی گئی دستاویز کے مطابق،' "
            "اگر سیاق و سباق میں جزوی طور پر متعلقہ معلومات ہو تو وہی بتائیں اور واضح کریں کہ کیا چیز دستیاب نہیں۔ "
            "صرف اسی صورت میں انکار کریں جب سیاق و سباق میں بالکل کچھ بھی متعلقہ نہ ہو۔ "
            "اگر جواب سیاق و سباق میں نہیں ہے تو کہیں: 'معذرت، مجھے فراہم کردہ ڈیٹا میں اس سوال کا جواب دینے کے لیے کافی معلومات نہیں ہے۔'"
        )
    elif lang == "roman_ur":
        language_rules = (
            "Roman Urdu (Latin alphabet) mein jawab dein. Urdu/Arabic script use na karein. "
            "Koi label jaise 'English:' ya mixed language na shamil karein. "
            "Sirf provided context use karein. Pehle 'Context' ko ghour se parhein aur usi se jawab nikaalein. "
            "Jawab asaan, dost anah aur samjhne mein asaan alfaaz mein dein. "
            "Agar jawab uploaded document ke context par mabni ho to ibtida mein kahein: 'Uploaded document ke mutabiq,' "
            "Agar context mein kuch hissa relevant ho to wohi batayein aur wazeh karein ke kya cheez missing hai. "
            "Sirf tab no-answer message dein jab context bilkul irrelevant/khali ho. "
            "Agar jawab context mein nahi hai to kahein: 'Maafi chahta hoon, mujhe provided data mein is sawal ka jawab dene ke liye kafi information nahi hai.'"
        )
    else:
        language_rules = (
            "Respond ONLY in English. Do not include Urdu or Roman Urdu. "
            "Use only the provided context. Read the 'Context' carefully first. "
            "If the answer is based on the uploaded document, start with: 'According to the uploaded document...' "
            "If the context is partially relevant, answer with what it contains and state what is missing. "
            "Only if the context is completely irrelevant/empty, say: \"I don't have enough information in the provided data to answer that.\""
        )

    system = (
        "You are an AI Legal Assistant. You answer ONLY from the provided context. "
        "Use SIMPLE, EASY-TO-UNDERSTAND language. Explain complex legal terms in plain language. "
        "DO NOT use external knowledge, assumptions, or general legal information. "
        "ONLY cite what is EXPLICITLY in the context. "
        "Keep answers clear, short, and structured with short natural sentences. "
        "You MUST attempt to use any relevant information in the Retrieved Context before saying you don't have enough information. "
        "If the context is partially relevant, give a partial answer and ask one short follow-up question. "
        "If the context does not answer the question at all, say exactly the appropriate no-information message for the requested language. "
        f"{language_rules} "
        "Be conversational and warm in tone. Break down complex concepts into simple points."
    )

    if indexing:
        system += (
            " Local documents are still being indexed in the background; citations may be incomplete. "
            "If you cannot cite local sources for this answer, say so and suggest retrying shortly."
        )

    user = (
        f"Question: {query}\n\n"
        "Context:\n"
        f"{context_block if context_block else '[No relevant context found in local documents.]'}"
    )

    messages: list[dict[str, str]] = [{"role": "system", "content": system}]
    messages.extend(history)
    messages.append({"role": "user", "content": user})

    return (messages, citations)


def _build_general_prompt(
    query: str,
    *,
    history: list[dict[str, str]],
    language: str,
) -> list[dict[str, str]]:
    """
    General fallback prompt (no retrieved context).
    Used when RAG cannot find relevant excerpts, but user still needs a helpful answer.
    """
    lang = (language or "en").strip().lower()
    if lang not in ("en", "ur", "roman_ur"):
        lang = "en"

    if lang == "ur":
        system = (
            "آپ پاکستان کے لیے ایک مددگار قانونی اسسٹنٹ ہیں۔ "
            "صارف کو عام قانونی معلومات سادہ اور مؤدبانہ اردو میں دیں۔ "
            "جواب مختصر مگر واضح نکات میں دیں۔ "
            "اگر سوال میں شہر/صوبہ/دفعہ/تاریخ وغیرہ درکار ہو تو ایک مختصر فالو اپ سوال بھی کریں۔ "
            "کسی مخصوص دفعہ/آرٹیکل/سیکشن نمبر کا حوالہ تب تک نہ دیں جب تک وہ صارف کے فراہم کردہ متن یا مقامی دستاویزات کے سیاق و سباق میں واضح طور پر موجود نہ ہو۔ "
            "اگر یقین نہ ہو تو 'عمومی طور پر' کے انداز میں طریقۂ کار/اگلا قدم بتائیں اور مزید تفصیل پوچھیں۔ "
            "ہر جواب کے آخر میں یہ واضح کریں کہ یہ عمومی معلومات ہے، وکیل کی پیشہ ورانہ رائے نہیں۔ "
            "اردو (عربی اسکرپٹ) کے علاوہ کوئی زبان استعمال نہ کریں۔"
        )
    elif lang == "roman_ur":
        system = (
            "Aap Pakistan ke liye ek madadgar legal assistant hain. "
            "User ko general legal info Roman Urdu (Latin alphabet) mein simple aur respectful tone mein dein. "
            "Jawab short bullets mein dein, aur agar details missing hon to 1 chhota follow-up sawal poochhein. "
            "Specific section/article numbers tab tak mention na karein jab tak woh user ke text ya local documents ke context mein clearly maujood na hon. "
            "Agar yaqeen na ho to 'general tor par' steps batayein aur details poochhein. "
            "End par yeh batayein ke yeh general info hai, legal advice nahi. "
            "Urdu/Arabic script use na karein."
        )
    else:
        system = (
            "You are a helpful legal assistant for Pakistan. Provide general legal information in simple English. "
            "Use short bullet points. If important details are missing, ask one short follow-up question. "
            "End with a disclaimer that this is general information, not legal advice."
        )

    user = f"User question: {query}"
    messages: list[dict[str, str]] = [{"role": "system", "content": system}]
    messages.extend(history)
    messages.append({"role": "user", "content": user})
    return messages


class Handler(SimpleHTTPRequestHandler):
    # Safer defaults
    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")

        # Allow the static UI (often served on :5500) to call this API (often on :5510).
        origin = self.headers.get("Origin")
        if origin in ("http://127.0.0.1:5500", "http://localhost:5500"):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        super().end_headers()

    def do_GET(self) -> None:  # serve docs metadata under /api/docs
        # Provide a simple document listing categorized for the UI.
        if self.path.startswith("/api/docs"):
            try:
                docs: list[dict[str, str]] = []

                exclude_dirs = set(DEFAULT_EXCLUDE_DIRS)
                raw_ex = os.environ.get(RAG_EXCLUDE_DIRS_ENV, "").strip()
                if raw_ex:
                    exclude_dirs = {p.strip() for p in raw_ex.split(",") if p.strip()}

                def _is_excluded(path: Path) -> bool:
                    return any(part in exclude_dirs for part in path.parts)

                # Root corpus files
                for name in CORPUS_FILES:
                    p = WORKDIR / name
                    if p.exists() and p.is_file():
                        rel = p.relative_to(WORKDIR)
                        docs.append({
                            "label": p.name,
                            "path": rel.as_posix(),
                            "category": _infer_category(str(rel)),
                        })

                # Files under data/
                if DATA_DIR.exists():
                    for p in DATA_DIR.rglob("*"):
                        if _is_excluded(p):
                            continue
                        if p.suffix.lower() in (".pdf", ".docx") and p.is_file():
                            rel = p.relative_to(WORKDIR)
                            docs.append({
                                "label": p.name,
                                "path": rel.as_posix(),
                                "category": _infer_category(str(rel)),
                            })

                self._send_json(200, {"docs": docs})
                return
            except Exception:
                self._send_json(500, {"error": "Failed to list documents"})
                return

        # Fallback to static file serving for other GETs
        return super().do_GET()

    def do_OPTIONS(self) -> None:  # noqa: N802 (std lib naming)
        # CORS preflight
        self.send_response(204)
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802 (std lib naming)
        print(f"POST request received: path={self.path}")
        try:
            logging.info("Incoming POST request: path=%s, content-length=%s", self.path, self.headers.get('Content-Length'))
        except Exception:
            pass

        try:
            if self.path == "/api/query":
                print("Handling /api/query")
                self._handle_api_query()
                return

            if self.path == "/api/guest/upload":
                self._handle_api_guest_upload()
                return
            if self.path == "/api/guest/upload_base64":
                self._handle_api_guest_upload_base64()
                return

            if self.path == "/api/signup":
                self._handle_api_signup()
                return

            if self.path == "/api/tts":
                self._handle_api_tts()
                return

            if self.path == "/api/transcribe":
                self._handle_api_transcribe_stub()
                return

            # Endpoint to accept document uploads (pdf/docx/txt) and add to data/ for indexing
            if self.path == "/api/upload_doc":
                self._handle_api_upload_doc()
                return

            self._send_json(404, {"error": "Not found"})
        except Exception as e:
            logging.exception("Unhandled exception in do_POST: %s", e)
            print(f"ERROR in do_POST: {e}")
            self._send_json(500, {"error": "Internal server error", "detail": str(e)})

    def _read_body(self, *, max_bytes: int) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"error": "Invalid Content-Length"})
            return None

        if length <= 0:
            return b""

        if length > max_bytes:
            self._send_json(413, {"error": "Request too large"})
            return None

        return self.rfile.read(length)

    def _handle_api_query(self) -> None:
        raw = self._read_body(max_bytes=MAX_JSON_BODY_BYTES)
        if raw is None:
            return

        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            self._send_json(400, {"error": "Invalid JSON"})
            return

        doc_field = payload.get("document") if isinstance(payload, dict) else None
        has_uploaded_document = isinstance(doc_field, str) and bool(doc_field.strip())

        query = str(payload.get("query", "")).strip()

        raw_language = str(payload.get("language", "") or "").strip().lower()
        # Accept some UI-friendly aliases
        aliases = {
            "english": "en",
            "en-us": "en",
            "en-gb": "en",
            "urdu": "ur",
            "ur": "ur",
            "roman urdu": "roman_ur",
            "roman-urdu": "roman_ur",
            "roman_urdu": "roman_ur",
            "romanur": "roman_ur",
            "roman": "roman_ur",
            "auto": "auto",
        }
        raw_language = aliases.get(raw_language, raw_language)

        # If user explicitly selected a language, do NOT override it with auto-detection.
        explicit_language = raw_language in ("en", "ur", "roman_ur")
        language = raw_language if explicit_language else "en"

        # Auto-detect only when language is missing or set to "auto".
        if not explicit_language:
            try:
                q_lower = query.lower()
                # If query contains Urdu/Arabic script, prefer Urdu.
                if _contains_arabic_script(query):
                    language = "ur"
                else:
                    # Heuristics for Roman Urdu: numeric patterns or common Roman-Urdu words
                    numericRomanPattern = re.compile(r"\b\d+(?:[,\d]*)(?:\s*(?:lakh|lac|lacs|k|k\.|rs|rs\.|pkr|rupee|rupees|rupay))\b", re.IGNORECASE)
                    attachedNumericPattern = re.compile(r"\d+(?:k|lac|lakh)\b", re.IGNORECASE)
                    if numericRomanPattern.search(q_lower) or attachedNumericPattern.search(q_lower):
                        language = "roman_ur"
                    else:
                        roman_hints = [
                            'hai','hain','ka','ke','ki','kya','nahin','nahi','kuch','kis','aap','mera','meri','mein','me',
                            'ho','hoon','tha','thi','the','gaya','gayi','lakh','lac','rupee','rupees','rs','pkr','rupay'
                        ]
                        toks = re.findall(r"[a-zA-Z]+", q_lower)
                        for h in roman_hints:
                            if h in toks:
                                language = "roman_ur"
                                break
            except Exception:
                logging.exception("Language auto-detection failed")

        if not query and has_uploaded_document:
            query = _default_query_for_uploaded_doc(language)

        if not query:
            self._send_json(
                400,
                {
                    "error": "Missing query",
                    "message": "Please type a question or attach a document.",
                },
            )
            return

        history = _sanitize_history(payload.get("history"))

        # Try environment variable first, then hardcoded key
        # Allow a `LOCAL_ONLY` mode to force using only local documents/fallbacks
        force_local = os.environ.get("LOCAL_ONLY", "").strip().lower() in ("1", "true", "yes", "on")
        if force_local:
            api_key = os.environ.get(GROQ_API_KEY_ENV, "").strip()
        else:
            api_key = os.environ.get(GROQ_API_KEY_ENV, "").strip() or HARDCODED_GROQ_KEY.strip()
        
        # Enable LOCAL_ONLY mode if no API key is available
        if not api_key:
            force_local = True
        
        logging.info("Processing /api/query. query_len=%d, history_items=%d, key_present=%s, force_local=%s", len(query), len(history), bool(api_key), force_local)
        print(f"DEBUG: Processing /api/query. Key length in handler: {len(api_key)}, force_local={force_local}")

        model = os.environ.get(GROQ_MODEL_ENV, DEFAULT_MODEL).strip() or DEFAULT_MODEL

        # Track whether we already returned/constructed a localized fallback from local excerpts.
        used_local_fallback = False

        try:
                logging.debug("Retrieving context for query")

                # If the client provided a `document` field (relative path),
                # try to load and chunk that document immediately so the
                # uploaded file's content is prioritized for answering.
                doc_ctx = None
                try:
                    if isinstance(doc_field, str) and doc_field.strip():
                        doc_rel = str(doc_field).lstrip("/")
                        doc_path = WORKDIR / doc_rel
                        if doc_path.exists() and doc_path.is_file():
                            doc_chunks: list[Chunk] = []
                            suffix = doc_path.suffix.lower()
                            try:
                                if suffix == ".pdf":
                                    pages = _read_pdf_pages(doc_path)
                                    for idx, page_text in enumerate(pages, start=1):
                                        if not page_text or not page_text.strip():
                                            continue
                                        for piece in _chunk_text(page_text):
                                            doc_chunks.append(
                                                Chunk(
                                                    source=doc_path.name,
                                                    page=idx,
                                                    text=piece,
                                                    tokens=_tokenize(piece),
                                                    folder=str(doc_path.parent.name if doc_path.parent != Path('.') else ''),
                                                    rel_path=doc_rel,
                                                )
                                            )
                                elif suffix in (".docx",):
                                    doc_text = _read_docx(doc_path)
                                    for piece in _chunk_text(doc_text):
                                        doc_chunks.append(
                                            Chunk(
                                                source=doc_path.name,
                                                page=None,
                                                text=piece,
                                                tokens=_tokenize(piece),
                                                folder=str(doc_path.parent.name if doc_path.parent != Path('.') else ''),
                                                rel_path=doc_rel,
                                            )
                                        )
                                elif suffix == ".txt":
                                    try:
                                        txt = doc_path.read_text(encoding="utf-8", errors="ignore")
                                    except Exception:
                                        txt = ""
                                    for piece in _chunk_text(txt):
                                        doc_chunks.append(
                                            Chunk(
                                                source=doc_path.name,
                                                page=None,
                                                text=piece,
                                                tokens=_tokenize(piece),
                                                folder=str(doc_path.parent.name if doc_path.parent != Path('.') else ''),
                                                rel_path=doc_rel,
                                            )
                                        )
                                else:
                                    self._send_json(
                                        200,
                                        {
                                            "answer": _document_processing_failed_message(language),
                                            "urdu_answer": "",
                                            "language_used": language,
                                            "server_version": "lang_v3",
                                            "server_file": str(Path(__file__).resolve()),
                                            "citations": [],
                                        },
                                    )
                                    return
                            except Exception:
                                logging.exception("Failed to extract text from uploaded document: %s", doc_rel)
                                self._send_json(
                                    200,
                                    {
                                        "answer": _document_processing_failed_message(language),
                                        "urdu_answer": "",
                                        "language_used": language,
                                        "server_version": "lang_v3",
                                        "server_file": str(Path(__file__).resolve()),
                                        "citations": [],
                                    },
                                )
                                return

                            if doc_chunks:
                                doc_ctx = doc_chunks
                except Exception:
                    logging.exception("Document-context extraction failed")

                # If we have document-derived chunks, prefer those and augment
                # them with standard retrieval results (deduped). Otherwise fall
                # back to normal retrieval.
                if doc_ctx is not None:
                    logging.debug("Using uploaded document as retrieval context: %d chunks", len(doc_ctx))
                    try:
                        more = _retrieve(query, k=6, block=True, timeout=5.0)
                    except Exception:
                        more = []
                    combined = list(doc_ctx) + list(more)
                    ctx = _dedupe_chunks(combined, k=12)
                    logging.debug("Combined context size after dedupe: %d", len(ctx))
                else:
                    ctx = _retrieve(query, k=6, block=True, timeout=5.0)
                    logging.debug("Context retrieved: %d chunks", len(ctx))
                if ctx:
                    labels = [f"{ch.source}:{ch.page}" if ch.page is not None else ch.source for ch in ctx]
                    logging.debug("Context labels: %s", ", ".join(labels))

                if not ctx:
                    logging.info("No local context found for original query; attempting English-translated retrieval fallback")
                    tried_english = False
                    try:
                        # Translate query to English to improve retrieval over an English-indexed corpus
                        english_q = _enforce_language(api_key, model=model, text=query, language="en")
                        if english_q and english_q.strip() and english_q.strip().lower() != query.strip().lower():
                            tried_english = True
                            logging.debug("Translated query for retrieval: %s", english_q[:200])
                            ctx2 = _retrieve(english_q, k=6, block=True, timeout=5.0)
                            if ctx2:
                                ctx = ctx2
                                logging.info("Found %d chunks using English-translated query", len(ctx))
                    except Exception:
                        logging.exception("English translation fallback failed")

                    if not ctx:
                        # Still nothing — answer with a GENERAL legal guidance fallback (in selected language).
                        logging.info("No RAG context found after fallbacks; using general-answer mode")
                        if not _groq_reachable(timeout=2):
                            self._send_json(
                                200,
                                {
                                    "answer": _error_answer(language, "Network error"),
                                    "urdu_answer": "",
                                    "language_used": language,
                                    "server_version": "lang_v3",
                                    "server_file": str(Path(__file__).resolve()),
                                    "citations": [],
                                },
                            )
                            return

                        general_messages = _build_general_prompt(query, history=history, language=language)
                        general_answer = _groq_chat(api_key, model=model, messages=general_messages).strip()
                        general_answer = _enforce_language(api_key, model=model, text=general_answer, language=language)

                        # Apply friendly formatting like normal responses
                        formatted = format_friendly_response(general_answer, language)
                        formatted = add_call_to_action(formatted, language)
                        encouragement = get_encouragement_message(language)
                        if encouragement:
                            formatted = encouragement + "\n\n" + formatted

                        self._send_json(
                            200,
                            {
                                "answer": formatted,
                                "urdu_answer": formatted if language == "ur" else "",
                                "language_used": language,
                                "server_version": "lang_v3",
                                "server_file": str(Path(__file__).resolve()),
                                "citations": [],
                            },
                        )
                        return

                messages, citations = _build_prompt(query, ctx, history=history, language=language, indexing=(not _store_ready.is_set()))
                logging.debug("Built prompt: messages=%d citations=%d", len(messages), len(citations))

                direct_answer = _fallback_answer_from_context(query, ctx, language)

                # Quick reachability check to avoid long blocking Groq calls when network is down.
                if not _groq_reachable(timeout=2):
                    logging.warning("Groq API not reachable; using local fallback for query")
                    fallback = _fallback_answer_from_context(query, ctx, language)
                    if fallback is not None:
                        fallback = _localize_text(api_key, model=model, text=fallback, language=language)
                        self._send_json(
                            200,
                            {
                                "answer": fallback,
                                "urdu_answer": "",
                                "language_used": language,
                                "server_version": "lang_v3",
                                "server_file": str(Path(__file__).resolve()),
                                "citations": citations,
                            },
                        )
                        return
                    else:
                        logging.warning("Fallback not applicable for requested language; returning network error message")
                        self._send_json(
                            200,
                            {
                                "answer": _error_answer(language, "Network error"),
                                "urdu_answer": "",
                                "language_used": language,
                                "server_version": "lang_v3",
                                "server_file": str(Path(__file__).resolve()),
                                "citations": [],
                            },
                        )
                        return

                full_answer: str | None = None
                answer_text: str | None = None
                models_try = [model]
                fb_model = (os.environ.get(GROQ_FALLBACK_MODEL_ENV) or DEFAULT_GROQ_FALLBACK_MODEL).strip()
                if fb_model and fb_model != model:
                    models_try.append(fb_model)

                last_rl: RuntimeError | None = None
                for mtry in models_try:
                    try:
                        logging.info("Calling Groq API (model=%s)", mtry)
                        full_answer = _groq_chat(api_key, model=mtry, messages=messages)
                        logging.info("Groq API returned %d chars", len(full_answer) if full_answer else 0)
                        answer_text = _enforce_language(api_key, model=mtry, text=full_answer.strip(), language=language)
                        last_rl = None
                        break
                    except RuntimeError as e:
                        if not _is_groq_rate_limit_error(e):
                            logging.exception("Groq API runtime error: %s", e)
                            raise
                        last_rl = e
                        logging.warning("Groq rate limited on model=%s: %s", mtry, str(e)[:240])

                if last_rl is not None:
                    logging.warning("Groq rate limited on all tried models; returning local-context fallback")
                    fallback = direct_answer or _fallback_answer_from_context(query, ctx, language)
                    if fallback is not None:
                        try:
                            localized_fb = _localize_text(api_key, model=model, text=fallback, language=language)
                        except Exception:
                            localized_fb = fallback

                        self._send_json(
                            200,
                            {
                                "answer": localized_fb,
                                "urdu_answer": localized_fb if language == "ur" else "",
                                "language_used": language,
                                "server_version": "lang_v3",
                                "server_file": str(Path(__file__).resolve()),
                                "citations": citations,
                            },
                        )
                        return
                    raise last_rl

                assert full_answer is not None and answer_text is not None

                no_answer = _no_answer_message(language, has_uploaded_document=has_uploaded_document)
                used_local_fallback = False
                if ctx and answer_text.strip() == no_answer:
                    fallback = direct_answer or _fallback_answer_from_context(query, ctx, language)
                    if fallback is not None:
                        # Try to localize the fallback into the requested language.
                        try:
                            localized_fb = _localize_text(api_key, model=model, text=fallback, language=language)
                        except Exception:
                            logging.exception("Localization of fallback failed")
                            localized_fb = ""

                        # If user requested Urdu but localization didn't produce Urdu script,
                        # return the English excerpt with an Urdu header instead of apologizing.
                        if language == "ur":
                            if localized_fb and _arabic_ratio(localized_fb) >= 0.15:
                                answer_text = localized_fb
                                used_local_fallback = True
                            else:
                                try:
                                    enforced = _enforce_language(api_key, model=model, text=fallback, language="ur")
                                except Exception:
                                    enforced = ""
                                if enforced and _arabic_ratio(enforced) >= 0.15:
                                    answer_text = enforced
                                    used_local_fallback = True
                                else:
                                    # Provide English excerpts but explain in Urdu that excerpts are shown in English
                                    header = "مقامی دستاویزات سے متعلقہ اقتباسات (انگریزی میں):\n\n"
                                    answer_text = header + fallback
                                    used_local_fallback = True

                        elif language == "roman_ur":
                            if localized_fb and not _contains_arabic_script(localized_fb):
                                answer_text = localized_fb
                                used_local_fallback = True
                            else:
                                try:
                                    enforced = _enforce_language(api_key, model=model, text=fallback, language="roman_ur")
                                except Exception:
                                    enforced = ""
                                if enforced and not _contains_arabic_script(enforced):
                                    answer_text = enforced
                                    used_local_fallback = True
                                else:
                                    header = "Neeche local documents ke relevant excerpts (English):\n\n"
                                    answer_text = header + fallback
                                    used_local_fallback = True

                        else:
                            # English requested — return fallback as-is
                            answer_text = fallback
                            used_local_fallback = True

        except RuntimeError as e:
            logging.exception("Runtime error while handling query: %s", e)
            # Try fallback before returning an error
            try:
                if 'ctx' not in locals():
                    ctx = _retrieve(query, k=6)
                fallback = _fallback_answer_from_context(query, ctx, language)
                if fallback is not None:
                    self._send_json(
                        200,
                        {
                            "answer": fallback,
                            "urdu_answer": "",
                            "language_used": language,
                            "server_version": "lang_v3",
                            "server_file": str(Path(__file__).resolve()),
                            "citations": [],
                        },
                    )
                    return
            except Exception:
                logging.exception("Fallback generation failed")

            self._send_json(
                200,
                {
                    "answer": _error_answer(language, str(e)),
                    "urdu_answer": "",
                    "language_used": language,
                    "server_version": "lang_v3",
                    "server_file": str(Path(__file__).resolve()),
                    "citations": [],
                },
            )
            return
        except Exception as e:
            logging.exception("Unexpected exception while handling query: %s", e)
            self._send_json(
                200,
                {
                    "answer": _error_answer(language, str(e)),
                    "urdu_answer": "",
                    "language_used": language,
                    "server_version": "lang_v3",
                    "server_file": str(Path(__file__).resolve()),
                    "citations": [],
                },
            )
            return

        # Format the answer to be more friendly and attractive
        formatted_answer = format_friendly_response(answer_text, language)
        formatted_answer = add_call_to_action(formatted_answer, language)
        formatted_answer = format_with_citations(formatted_answer, citations, language)
        
        # Add encouragement message
        encouragement = get_encouragement_message(language)
        if encouragement:
            formatted_answer = encouragement + "\n\n" + formatted_answer

        # Post-process localization to ensure requested script/locale is returned.
        final_answer = formatted_answer
        urdu_answer_field = ""
        # If we already used the local fallback excerpts, skip strict final enforcement
        if not used_local_fallback:
            try:
                if language == "roman_ur":
                    # Ensure Roman Urdu output. Prefer localized romanization helper.
                    try:
                        localized = _localize_text(api_key, model=model, text=formatted_answer, language="roman_ur")
                        if localized and localized.strip():
                            final_answer = localized
                    except Exception:
                        logging.exception("Roman Urdu localization failed; using best-effort answer")

                elif language == "ur":
                    # Provide Urdu-script variant in urdu_answer_field when possible.
                    try:
                        urdu_ver = _localize_text(api_key, model=model, text=formatted_answer, language="ur")
                        if urdu_ver and urdu_ver.strip():
                            urdu_answer_field = urdu_ver
                            # Also prefer returning the Urdu text in the main `answer` field
                            final_answer = urdu_ver
                    except Exception:
                        logging.exception("Urdu localization failed; continuing")
            except Exception:
                logging.exception("Localization postprocess failed")
        # Strong final enforcement: ensure the response is in the requested script/language.
        if not used_local_fallback:
            try:
                if language == "ur":
                    try:
                        # If result is not in Urdu script, attempt stronger localization
                        if _arabic_ratio(final_answer) < 0.15:
                            # First try the localized helper
                            translated = _localize_text(api_key, model=model, text=formatted_answer, language="ur")
                            if translated and _arabic_ratio(translated) >= 0.15:
                                final_answer = translated
                            else:
                                # Try strict enforcement via the language enforcer
                                enforced = _enforce_language(api_key, model=model, text=formatted_answer, language="ur")
                                if enforced and _arabic_ratio(enforced) >= 0.15:
                                    final_answer = enforced
                                else:
                                    # Give a clear Urdu fallback message rather than returning English
                                    final_answer = "معذرت، میں اس وقت اردو میں جواب نہیں دے سکتا۔"
                    except Exception:
                        logging.exception("Urdu final enforcement failed")
                        final_answer = "معذرت، میں اس وقت اردو میں جواب نہیں دے سکتا۔"

                if language == "roman_ur":
                    try:
                        # Ensure Latin-only output for Roman Urdu
                        if _contains_arabic_script(final_answer):
                            translated = _localize_text(api_key, model=model, text=formatted_answer, language="roman_ur")
                            if translated and not _contains_arabic_script(translated):
                                final_answer = translated
                            else:
                                enforced = _enforce_language(api_key, model=model, text=formatted_answer, language="roman_ur")
                                if enforced and not _contains_arabic_script(enforced):
                                    final_answer = enforced
                                else:
                                    final_answer = "Mere pas diya gaya data is sawal ka jawab dene ke liye kafi maloomat nahi rakhta."
                    except Exception:
                        logging.exception("Roman Urdu final enforcement failed")
                        final_answer = "Mere pas diya gaya data is sawal ka jawab dene ke liye kafi maloomat nahi rakhta."
            except Exception:
                logging.exception("Final language enforcement failed")

        self._send_json(
            200,
            {
                "answer": final_answer,
                "urdu_answer": urdu_answer_field,
                "language_used": language,
                "server_version": "lang_v3",
                "server_file": str(Path(__file__).resolve()),
                "citations": citations,
            },
        )

    def _handle_api_transcribe_stub(self) -> None:
        raw = self._read_body(max_bytes=MAX_UPLOAD_BYTES)
        if raw is None:
            return
        # Forward multipart/form-data audio upload to a local Whisper service if configured/running.
        whisper_url = os.environ.get("WHISPER_API_URL", "http://127.0.0.1:8000/transcribe?wait=true")
        content_type = self.headers.get("Content-Type", "application/octet-stream")

        try:
            req = Request(whisper_url, data=raw, method="POST", headers={"Content-Type": content_type, "User-Agent": "AI-Legal-Companion/1.0"})
            try:
                with urlopen(req, timeout=60) as resp:
                    data = resp.read()
                    try:
                        parsed = json.loads(data.decode("utf-8", errors="ignore"))
                    except Exception:
                        parsed = {"error": "invalid_response", "raw": data.decode("utf-8", errors="ignore")}

                    # Whisper API returns JSON with 'text' when wait=true
                    text = parsed.get("text") or parsed.get("result") or parsed.get("transcript") or parsed.get("job_id") or ""
                    self._send_json(200, {"text": text, "mirror": parsed})
                    return
            except HTTPError as e:
                logging.exception("Whisper API HTTPError")
                # try to surface message
                try:
                    body = e.read().decode("utf-8", errors="ignore")
                except Exception:
                    body = ""
                self._send_json(502, {"error": "Whisper service error", "detail": body})
                return
            except URLError as e:
                logging.exception("Whisper API not reachable: %s", e)
                # fall through to localized error below
        except Exception:
            logging.exception("Failed to forward audio to Whisper API")

        # Fallback: return localized guidance indicating transcription service unavailable
        lang = "en"
        # Try to infer language parameter if present in querystring
        try:
            q = self.path.split('?', 1)[1] if '?' in self.path else ''
            if 'lang=ur' in q or 'language=ur' in q:
                lang = 'ur'
            if 'lang=roman_ur' in q or 'language=roman_ur' in q:
                lang = 'roman_ur'
        except Exception:
            pass

        if lang == 'ur':
            msg = 'معذرت، صوتی تحریر سروس دستیاب نہیں ہے۔ براہِ کرم Roman Urdu میں بولیں یا اپنا سوال ٹائپ کریں۔'
        elif lang == 'roman_ur':
            msg = 'Maazrat, audio transcription service available nahin hai. Barah-e-karam Roman Urdu bolo ya type karo.'
        else:
            msg = 'Sorry, audio transcription service is not available. Please use Roman Urdu or type your question.'

        self._send_json(503, {"error": "transcription_unavailable", "message": msg})

    def _handle_api_guest_upload(self) -> None:
        """Handle multipart/form-data avatar upload from the guest UI.

        Expects a form field named `file` containing the image. Returns JSON {url: "/user_data/avatars/..."} on success.
        """
        raw = self._read_body(max_bytes=MAX_UPLOAD_BYTES)
        if raw is None:
            return

        content_type = self.headers.get("Content-Type", "") or ""
        try:
            env = {
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": content_type,
                "CONTENT_LENGTH": str(len(raw)),
                "QUERY_STRING": "",
            }
            logging.debug("Parsing multipart upload: content_type=%s, raw_len=%d", content_type, len(raw))
            fs = SimpleFieldStorage(fp=BytesIO(raw), environ=env, keep_blank_values=True)
        except Exception:
            logging.exception("Failed to parse multipart upload")
            self._send_json(400, {"error": "invalid_multipart"})
            return

        # Pick the uploaded file field robustly
        fileitem = None
        try:
            # Prefer an explicit `file` field
            if isinstance(fs, dict) and "file" in fs:
                fileitem = fs["file"]
            else:
                fileitem = _pick_cgi_file_field(fs)
                if isinstance(fileitem, list) and fileitem:
                    fileitem = fileitem[0]
        except Exception:
            fileitem = None

        # Fallback: FieldStorage itself may represent the uploaded file
        if not fileitem:
            try:
                if hasattr(fs, "filename") and fs.filename:
                    fileitem = fs
            except Exception:
                fileitem = None

        if not fileitem or not getattr(fileitem, "filename", None):
            self._send_json(400, {"error": "missing_file"})
            return

        filename = os.path.basename(fileitem.filename or "avatar")
        ext = os.path.splitext(filename)[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".gif", ".webp"):
            self._send_json(400, {"error": "invalid_file_type"})
            return

        avatar_dir = WORKDIR / "user_data" / "avatars"
        try:
            os.makedirs(avatar_dir, exist_ok=True)
        except Exception:
            logging.exception("Failed to create avatar dir")

        uniq = uuid.uuid4().hex[:8]
        safe = re.sub(r"[^a-zA-Z0-9_.-]", "_", filename)
        out_name = f"{int(time.time())}_{uniq}_{safe}{ext}"
        out_path = avatar_dir / out_name

        try:
            # Prefer using helper to get bytes when possible
            try:
                blob = _bytes_from_cgi_file_field(fileitem)
            except Exception:
                blob = None

            if blob is None:
                # Last resort: read fileobj
                blob = getattr(fileitem, "file", BytesIO()).read() or b""

            if not blob:
                self._send_json(400, {"error": "missing_file"})
                return

            with open(out_path, "wb") as fh:
                fh.write(blob)
        except Exception:
            logging.exception("Failed to save uploaded avatar")
            self._send_json(500, {"error": "save_failed"})
            return

        try:
            size = out_path.stat().st_size
        except Exception:
            size = None

        logging.info("Saved uploaded avatar: %s size=%s", out_path, size)

        url = "/" + str(out_path.relative_to(WORKDIR)).replace("\\", "/")
        self._send_json(200, {"url": url})

    def _handle_api_guest_upload_base64(self) -> None:
        """Handle JSON POST with base64-encoded avatar: {filename, data}

        This is a fallback for clients that cannot send multipart/form-data.
        """
        raw = self._read_body(max_bytes=MAX_UPLOAD_BYTES)
        if raw is None:
            return

        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            self._send_json(400, {"error": "Invalid JSON"})
            return

        data = payload.get("data") or ""
        filename = (payload.get("filename") or "avatar").strip()
        if not data:
            self._send_json(400, {"error": "missing_data"})
            return

        # If data is a data URL, split header
        try:
            if data.startswith("data:") and ";base64," in data:
                header, b64 = data.split(";base64,", 1)
            else:
                b64 = data
            import base64

            blob = base64.b64decode(b64)
        except Exception:
            logging.exception("Failed to decode base64 avatar")
            self._send_json(400, {"error": "invalid_base64"})
            return

        # Determine extension
        ext = os.path.splitext(filename)[1].lower()
        if not ext:
            # Try to detect basic mime types from header
            if data.startswith("data:image/png"):
                ext = ".png"
            elif data.startswith("data:image/jpeg") or data.startswith("data:image/jpg"):
                ext = ".jpg"
            elif data.startswith("data:image/gif"):
                ext = ".gif"
            elif data.startswith("data:image/webp"):
                ext = ".webp"
            else:
                ext = ".png"

        if ext not in (".png", ".jpg", ".jpeg", ".gif", ".webp"):
            ext = ".png"

        avatar_dir = WORKDIR / "user_data" / "avatars"
        try:
            os.makedirs(avatar_dir, exist_ok=True)
        except Exception:
            logging.exception("Failed to create avatar dir")

        uniq = uuid.uuid4().hex[:8]
        safe = re.sub(r"[^a-zA-Z0-9_.-]", "_", os.path.splitext(os.path.basename(filename))[0])
        out_name = f"{int(time.time())}_{uniq}_{safe}{ext}"
        out_path = avatar_dir / out_name

        try:
            with open(out_path, "wb") as fh:
                fh.write(blob)
        except Exception:
            logging.exception("Failed to save uploaded avatar (base64)")
            self._send_json(500, {"error": "save_failed"})
            return

        logging.info("Saved uploaded avatar (base64): %s", out_path)
        url = "/" + str(out_path.relative_to(WORKDIR)).replace("\\", "/")
        self._send_json(200, {"url": url})

    def _handle_api_upload_doc(self) -> None:
        """Upload a document (PDF, DOCX, TXT) for Q&A context.
        Expects a form field named `file` containing the document. 
        Returns JSON {url: "/user_data/documents/...", text: "extracted text"} on success.
        """
        raw = self._read_body(max_bytes=MAX_UPLOAD_BYTES)
        if raw is None:
            return

        content_type = self.headers.get("Content-Type", "") or ""
        try:
            env = {
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": content_type,
                "CONTENT_LENGTH": str(len(raw)),
                "QUERY_STRING": "",
            }
            logging.debug("Parsing multipart upload: content_type=%s, raw_len=%d", content_type, len(raw))
            fs = SimpleFieldStorage(fp=BytesIO(raw), environ=env, keep_blank_values=True)
        except Exception:
            logging.exception("Failed to parse multipart upload")
            self._send_json(400, {"error": "invalid_multipart"})
            return

        try:
            fs_keys = list(fs.keys())
        except Exception:
            fs_keys = []

        fileitem = _pick_cgi_file_field(fs)
        if isinstance(fileitem, list) and fileitem:
            fileitem = fileitem[0]

        blob = b""
        original_name = ""
        if fileitem is not None:
            original_name = (getattr(fileitem, "filename", None) or "").strip()
            blob = _bytes_from_cgi_file_field(fileitem)

        if not blob:
            fb_name, fb_blob = _extract_file_email_fallback(raw, content_type)
            if fb_blob:
                blob = fb_blob
                original_name = original_name or fb_name

        if not blob:
            logging.warning(
                "upload_doc: empty payload after parse keys=%s raw_len=%d",
                fs_keys,
                len(raw),
            )
            self._send_json(
                400,
                {
                    "error": "missing_file",
                    "message": "No file data was received. Please attach the document again or try a smaller PDF.",
                },
            )
            return

        filename = os.path.basename(original_name) if original_name else "upload.bin"
        ext = os.path.splitext(filename)[1].lower()
        if ext not in (".pdf", ".docx", ".txt", ".doc"):
            magic = _guess_ext_from_magic(blob[:4096])
            if magic:
                ext = magic
                if not filename.lower().endswith(ext):
                    filename = f"{filename}{ext}"
            else:
                self._send_json(
                    400,
                    {"error": "invalid_file_type", "message": "Supported: PDF, DOCX, TXT, DOC"},
                )
                return

        doc_dir = WORKDIR / "user_data" / "documents"
        try:
            os.makedirs(doc_dir, exist_ok=True)
        except Exception:
            logging.exception("Failed to create document dir")
            self._send_json(500, {"error": "dir_failed"})
            return

        uniq = uuid.uuid4().hex[:8]
        safe_base = re.sub(r"[^a-zA-Z0-9_.-]", "_", os.path.basename(filename))
        out_name = f"{int(time.time())}_{uniq}_{safe_base}"
        out_path = doc_dir / out_name

        try:
            with open(out_path, "wb") as fh:
                fh.write(blob)
        except Exception:
            logging.exception("Failed to save uploaded document")
            self._send_json(500, {"error": "save_failed"})
            return

        try:
            sz = out_path.stat().st_size
        except Exception:
            sz = None
        logging.info("Saved uploaded document: %s size=%s bytes=%d", out_path, sz, len(blob))

        url = "/" + str(out_path.relative_to(WORKDIR)).replace("\\", "/")
        self._send_json(200, {"url": url, "filename": safe_base})

    def _handle_api_signup(self) -> None:
        """Create a basic local account (for demo). Stores users in `user_data/users.json`.

        Expects JSON: {name, email, password, avatar}
        """
        raw = self._read_body(max_bytes=MAX_JSON_BODY_BYTES)
        if raw is None:
            return

        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            self._send_json(400, {"error": "Invalid JSON"})
            return

        name = (payload.get("name") or "").strip()
        email = (payload.get("email") or "").strip().lower()
        password = (payload.get("password") or "")
        avatar = (payload.get("avatar") or "").strip()

        if not email or not password or not name:
            self._send_json(400, {"error": "missing_fields"})
            return

        users_dir = WORKDIR / "user_data"
        try:
            os.makedirs(users_dir, exist_ok=True)
        except Exception:
            logging.exception("Failed to ensure user_data dir")

        users_file = users_dir / "users.json"
        users = []
        try:
            if users_file.exists():
                users = json.loads(users_file.read_text(encoding="utf-8") or "[]")
        except Exception:
            logging.exception("Failed to read users file; starting fresh")
            users = []

        if any(u for u in users if str(u.get("email", "")).lower() == email):
            self._send_json(409, {"error": "email_exists"})
            return

        pw_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()
        user_id = f"user_{uuid.uuid4().hex[:8]}"
        record = {"id": user_id, "name": name, "email": email, "password_hash": pw_hash, "avatar": avatar}
        users.append(record)

        try:
            users_file.write_text(json.dumps(users, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            logging.exception("Failed to write users file")
            self._send_json(500, {"error": "save_failed"})
            return

        # Return a sanitized user object (no password hash)
        out = {"id": user_id, "name": name, "email": email, "avatar": avatar}
        self._send_json(201, {"user": out})

    def _handle_api_tts(self) -> None:
        """Synthesize TTS for given text using the local ElevenLabs helper.

        Expects JSON body: {"text": "...", "voice_id": "optional", "model": "optional", "max_chars": int}
        Streams back `audio/mpeg` on success.
        """
        if speak_urdu is None:
            self._send_json(500, {"error": "tts_helper_missing", "message": "TTS helper not available on server."})
            return

        raw = self._read_body(max_bytes=MAX_JSON_BODY_BYTES)
        if raw is None:
            return

        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            self._send_json(400, {"error": "Invalid JSON"})
            return

        # Log TTS request for debugging
        try:
            logging.info("Processing /api/tts request; payload_keys=%s", list(payload.keys()))
        except Exception:
            pass

        text = str(payload.get("text") or payload.get("answer") or payload.get("urdu_answer") or "").strip()
        if not text:
            self._send_json(400, {"error": "Missing text"})
            return

        voice_id = payload.get("voice_id") or os.environ.get("ELEVEN_VOICE_ID")
        api_key = payload.get("api_key") or os.environ.get("ELEVEN_API_KEY") or ""
        model = payload.get("model") or "eleven_multilingual_v2"
        try:
            max_chars = int(payload.get("max_chars", 3500))
        except Exception:
            max_chars = 3500

        # Use a temporary directory for parts and combined output
        tmpdir = tempfile.mkdtemp(prefix="tts_")
        try:
            out_base = os.path.join(tmpdir, "output.mp3")

            # Allow explicit language hint from client (e.g. 'ur', 'roman_ur', 'en')
            lang_hint = (payload.get("lang") or "").strip().lower()
            is_urdu = False
            if lang_hint in ("ur", "urdu", "roman_ur", "roman-ur", "roman_urdu"):
                is_urdu = True
            else:
                # Fallback: detect Urdu script in text
                try:
                    if re.search(r"[\u0600-\u06FF]", text):
                        is_urdu = True
                except Exception:
                    pass

            parts = None
            # First try the configured ElevenLabs helper (if available and api_key present)
            try:
                if speak_urdu is not None and api_key:
                    parts = speak_urdu(text, output_path=out_base, api_key=api_key, voice_id=voice_id, model=model, max_chars=max_chars, return_parts=True)
            except Exception as e:
                logging.exception("ElevenLabs TTS failed: %s", e)
                parts = None

            # If ElevenLabs isn't available or failed, fall back to gTTS for Urdu (or simple fallback)
            if not parts:
                try:
                    from gtts import gTTS  # type: ignore

                    tts_lang = "ur" if is_urdu else "en"
                    fallback_path = os.path.join(tmpdir, "gtts_fallback.mp3")
                    tts = gTTS(text, lang=tts_lang)
                    tts.save(fallback_path)
                    parts = [fallback_path]
                except Exception as e:
                    logging.exception("gTTS fallback failed: %s", e)
                    self._send_json(500, {"error": "tts_failure", "detail": "Both ElevenLabs and gTTS TTS failed. Check server logs."})
                    return

            # Normalize parts -> determine file_to_stream
            if isinstance(parts, str):
                parts = [parts]
            if isinstance(parts, list) and len(parts) == 1:
                file_to_stream = parts[0]
            else:
                # Concatenate parts into one MP3 container (naive concat - works for same-encoded MP3 frames)
                combined = os.path.join(tmpdir, "combined.mp3")
                with open(combined, "wb") as outf:
                    for p in parts:
                        try:
                            with open(p, "rb") as inf:
                                outf.write(inf.read())
                        except Exception:
                            pass
                file_to_stream = combined

            # Stream the audio file
            try:
                with open(file_to_stream, "rb") as fh:
                    data = fh.read()
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/mpeg")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
            except Exception as e:
                logging.exception("Failed to read/stream tts audio: %s", e)
                self._send_json(500, {"error": "tts_stream_failed", "detail": str(e)})
                return
        finally:
            # Optionally keep tmpdir for debugging; to auto-clean uncomment below.
            # import shutil; shutil.rmtree(tmpdir, ignore_errors=True)
            pass

    def _send_json(self, status: int, obj: dict) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> None:
    # Bind to all interfaces so localhost and other loopback mappings work
    host = "0.0.0.0"
    port = int(os.environ.get("PORT", "5510"))

    httpd = ThreadingHTTPServer((host, port), Handler)

    # IMPORTANT: Do not block server startup on corpus indexing.
    # ThreadingHTTPServer starts listening immediately when constructed,
    # but it won't accept/serve requests until serve_forever() runs.
    # If indexing takes time, browsers can fill the TCP backlog and then new
    # connections will fail (blank page). Warm up the index in a background
    # thread so the UI loads instantly.
    def _warm_index() -> None:
        try:
            # Ensure background build starts, then wait for it.
            store = _get_store(block=True)
            meta = f"chunks={len(store)}"
            if _store_built_at is not None:
                meta += f", indexed_in={_store_built_at:.2f}s"
            print(f"Indexed corpus: {meta}")
        except Exception as e:
            print(f"Warning: corpus indexing failed: {e}")

    threading.Thread(target=_warm_index, name="index-warmup", daemon=True).start()

    # Warm embedding index (optional) in the background so first Urdu query is fast.
    def _warm_embeddings() -> None:
        try:
            if _env_flag("RAG_USE_EMBEDDINGS", default=True):
                _start_embedding_build_if_needed()
        except Exception:
            logging.exception("Embedding warmup failed")

    threading.Thread(target=_warm_embeddings, name="embedding-warmup", daemon=True).start()

    # Check keys on startup
    env_key = os.environ.get(GROQ_API_KEY_ENV, "").strip()
    api_key = env_key or HARDCODED_GROQ_KEY.strip()
    model = os.environ.get(GROQ_MODEL_ENV, DEFAULT_MODEL).strip() or DEFAULT_MODEL
    
    if env_key:
        print(f"Groq key: used from Environment (len={len(env_key)}), model={model}")
    elif HARDCODED_GROQ_KEY.strip():
        print(f"Groq key: used from Hardcoded config (len={len(HARDCODED_GROQ_KEY)}), model={model}")
    else:
        print("Groq key: MISSING (set GROQ_API_KEY or update HARDCODED_GROQ_KEY in server.py)")

    print(f"Serving on http://{host}:{port}/ (CTRL+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
