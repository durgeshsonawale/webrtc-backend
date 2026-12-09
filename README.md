# PeerStream FastAPI Backend (`webrtc-backend`)

FastAPI signaling and matchmaking backend for the `angular-boilerplate` WebRTC peer-to-peer video chat platform.

## Endpoints

- `GET /api/health` — Service health status (`Health Check Path` for Render)
- `GET /api/rtc-config` — STUN and optional TURN `iceServers` for `RTCPeerConnection`
- `WS /ws` — WebSocket endpoint for tag-aware matchmaking, SDP/ICE relay, and live text chat

## Local Setup

```powershell
# Create and activate virtual environment (already created in .venv)
.\.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt

# Optional: copy .env.example to .env to configure TURN servers or ports
copy .env.example .env
```

## Run Server & Tests

```powershell
# Run FastAPI dev server (port 8080)
.\.venv\Scripts\uvicorn app.main:app --reload --host 127.0.0.1 --port 8080

# Run pytest suite
.\.venv\Scripts\python.exe -m pytest -v
```

Then start the Angular frontend in `../angular-boilerplate` with `npm start` and open two browser tabs at `http://localhost:4200/chat` to stream peer-to-peer video, audio, and text chat.

## Deploy Both Apps on Render (No Docker)

### 1. Backend (`webrtc-backend` → Render Web Service)
- **Language / Runtime:** Python 3
- **Build Command:** `pip install -r requirements.txt`
- **Start Command** (also in `Procfile`):
  ```bash
  uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1 --ws-ping-interval 20 --ws-ping-timeout 20
  ```
- **Health Check Path:** `/api/health`
- **Environment Variables:**
  - `ENVIRONMENT` = `production`
  - `CORS_ORIGINS` = `["https://YOUR-FRONTEND.onrender.com"]`
  - *(Optional TURN)* `TURN_URLS`, `TURN_USERNAME`, `TURN_CREDENTIAL`

### 2. Frontend (`../angular-boilerplate` → Render Static Site)
First update `../angular-boilerplate/src/environments/environment.ts` with your Render backend URL:
```ts
export const environment = {
  production: true,
  apiBaseUrl: 'https://YOUR-BACKEND.onrender.com/api',
  wsUrl: 'wss://YOUR-BACKEND.onrender.com/ws',
};
```
Then create the Render Static Site:
- **Build Command:** `npm install && npm run build`
- **Publish Directory:** `dist/angular-boilerplate/browser`
- **Redirects / Rewrites:** Add rule `/*` → `/index.html` with action **Rewrite** (so refreshing `/chat` or `/about` works).
