# Project Process Overview

This document summarizes the overall processes implemented in the repository, including account creation, avatar upload, chat flow, server endpoints, and deployment steps (GitHub + Render).

## Purpose
- Provide a concise single-file overview for maintainers and for deployment documentation.

## Quick Summary
- Single Account flow: only one option `Create Account` (no login, no third-party auth).
- Avatar upload: frontend tries `multipart/form-data` upload first, falls back to base64 JSON upload; server saves files under `user_data/avatars`.
- Chat remains independent from account system and runs inside the app.

## Key Files
- `index.html`: main UI and modal for account creation.
- `app.js`: frontend logic: signup modal, avatar preview, upload logic (multipart + base64 fallback), set avatar in navbar.
- `server.py`: backend HTTP server and API routes (see Endpoints).
- `user_data/avatars/`: stored avatars; `user_data/users.json`: stored user records.
- `README.md`: updated with GitHub + Render deployment steps.

## Backend Endpoints (implemented in `server.py`)
- `POST /api/guest/upload` — multipart/form-data upload; expects field `file`.
- `POST /api/guest/upload_base64` — JSON `{filename, data}` fallback for base64 uploads.
- `POST /api/signup` — JSON signup: `{name, email, password, avatar}` (server hashes password and stores user record).
- `POST /api/query` — chat/query endpoint (RAG/LLM handling).
- `POST /api/upload_doc` — upload documents (pdf/docx/txt) for indexing.
- `POST /api/tts` and `POST /api/transcribe` — auxiliary endpoints.

## Avatar Upload Flow (frontend ↔ backend)
1. User opens `Create Account` modal and selects a profile image.
2. Frontend `uploadAvatarFile(file)` attempts a multipart upload to `/api/guest/upload`.
3. If multipart fails (programmatic clients, edge cases), frontend falls back to reading the file as Data URL and `POST`ing JSON to `/api/guest/upload_base64`.
4. Server saves the image to `user_data/avatars/<timestamp>_<uniq>_<safe>.<ext>` and returns `{url: "/user_data/avatars/...."}`.
5. Frontend then includes the returned `avatar` URL in the `POST /api/signup` payload.

## Run / Dev commands
- Start server (task in VS Code):

```powershell
D:\New folder\\.venv\\Scripts\\python.exe server.py
```

- Programmatic test (base64 upload example):

```python
import requests, base64
with open('mohammad faheem.jpeg','rb') as f:
    b64 = base64.b64encode(f.read()).decode('ascii')
resp = requests.post('http://127.0.0.1:5510/api/guest/upload_base64', json={'filename':'avatar.jpg','data':b64})
print(resp.status_code, resp.json())
```

## Deployment (GitHub → Render)
1. Push repository to GitHub.
2. On Render, create a new Web Service from the GitHub repo.
3. Set build command: `pip install -r requirements.txt` (or create/activate venv), start command: `python server.py` and set the port using `PORT` environment variable (Render provides `$PORT`).
4. Add any required environment variables (e.g., model or API keys) in Render dashboard.

## Tests and Validation
- Verify `POST /api/signup` returns 201 and user is added to `user_data/users.json`.
- Verify avatar exists in `user_data/avatars/` and navbar shows uploaded avatar.
- If backend routes were changed, restart the server to load `server.py` changes.

## Notes & Recommendations
- `cgi.FieldStorage` usage is deprecated and can be fragile for programmatic clients; consider migrating `server.py` to Flask/Werkzeug or a robust multipart parser for production.
- For production use, replace SHA-256 password hashing with `bcrypt` or similar.
- Keep UI minimal and avoid external redirects per project design.

---
Generated: May 2, 2026
