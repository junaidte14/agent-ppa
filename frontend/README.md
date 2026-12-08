# Agent PPA Frontend

React 19 + TypeScript + Vite frontend for the Personal Productivity Assistant API.

## Requirements

- Node.js 22 or newer
- npm 10 or newer
- A running Agent PPA FastAPI backend

## Local development

```powershell
Copy-Item .env.example .env
npm ci
npm run dev
```

The default API origin is `http://127.0.0.1:8000`. Set `VITE_API_BASE_URL` in `.env` to the backend's reachable origin. The backend must allow the frontend origin in its CORS configuration (Vite defaults to `http://localhost:5173`).

## Production build

```powershell
npm ci
npm run lint
npm run build
npm run preview
```

For a same-origin deployment, set `VITE_API_BASE_URL` to an empty value so API requests use the current origin (for example, `https://ppa.example.com/api/...`). If frontend and backend are on different origins, set it to the backend origin, such as `https://api.example.com` and configure backend CORS for the exact frontend origin.

### Docker

```bash
docker build --build-arg VITE_API_BASE_URL=https://api.example.com -t agent-ppa-frontend .
docker run --rm -p 8080:80 agent-ppa-frontend
```

The image serves the Vite build through Nginx, supports SPA route fallback, adds baseline security headers, and exposes `/healthz` for container health checks. HTTPS termination, domain configuration, reverse-proxy policy, and backend CORS/TLS remain deployment responsibilities.

## Authentication and token handling

The frontend implements the API's bearer-token contract:

- `POST /api/auth/register` and `POST /api/auth/login`
- `GET` / `PATCH /api/auth/me`
- `POST /api/auth/refresh` with refresh-token rotation
- `POST /api/auth/logout`
- Forgot/reset/change password endpoints

Access and refresh tokens are held in `sessionStorage`, not `localStorage`, and are cleared on sign-out or failed refresh. Authenticated API requests attach the access token. A `401` triggers one shared refresh attempt and one retry, preventing concurrent requests from independently rotating the same refresh token. This is a browser-side mitigation, not an HttpOnly-cookie architecture; an XSS vulnerability could still access session storage. Deploy a strong Content Security Policy at the hosting layer and keep dependencies updated.

## Implemented areas

- Login, registration, forgot-password, and reset-password token flow
- Authenticated application shell and profile display
- Existing Chat, conversation history, Notes, and Activity features retained
- Tool approval inbox in addition to in-chat approval handling
- Profile editing, provider/model settings, provider API key management, password change, account deletion, and sign-out
- Automatic refresh-token rotation on expired access tokens
- Responsive layout and production static-serving configuration

## Backend compatibility

The frontend calls the routes and request shapes described by the supplied Agent PPA OpenAPI 3.1.0 specification. Settings and profile response schemas are currently described as open objects in that specification, so the UI reads the documented fields defensively. The backend must continue enforcing authorization and tenant isolation; hiding or scoping UI elements is not a security boundary.

## Important production checks

Before public release, verify the exact production API origin and CORS allowlist, TLS, password-reset email URL format (`?token=...` or `?reset_token=...`), provider credential behavior, and account-deletion cascade behavior against the deployed backend. Run the browser-level end-to-end tests with two accounts to verify tenant isolation through the real API. This repository contains no frontend E2E suite yet.
