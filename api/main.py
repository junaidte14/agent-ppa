from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from api.routes.auth import router as auth_router
from api.routes.users import router as users_router
from api.routes.settings import router as settings_router
from api.routes.chat import router as chat_router
from api.routes.notes import router as notes_router
from api.routes.conversations import router as conversations_router
from api.routes.approvals import router as approvals_router
from api.routes.activity import router as activity_router

app=FastAPI(title="Personal Productivity Assistant API",description="API for the Personal Productivity Assistant.",version="1.1.0")
app.add_middleware(CORSMiddleware,allow_origins=["http://localhost:5173","http://127.0.0.1:5173"],allow_credentials=True,allow_methods=["*"],allow_headers=["*"],expose_headers=["Retry-After"])
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(settings_router)
app.include_router(notes_router)
app.include_router(chat_router)
app.include_router(conversations_router)
app.include_router(approvals_router)
app.include_router(activity_router)
@app.get("/api/health")
def health_check(): return {"status":"healthy","application":"agent-ppa-api","version":app.version}
