import json
import os
import shutil
import uuid

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from rag_engine import get_engine, UPLOAD_DIR

app = FastAPI(title="RAG Knowledge Base API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}


class QueryRequest(BaseModel):
    query: str
    session_id: str = "default"
    top_k: int = 4


class ClearSessionRequest(BaseModel):
    session_id: str = "default"


@app.on_event("startup")
def startup():
    # Warm up the engine (loads embedding model + connects to Chroma) on boot
    get_engine()


@app.post("/api/upload")
async def upload_document(file: UploadFile = File(...)):
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}",
        )

    tmp_name = f"{uuid.uuid4().hex}{ext}"
    tmp_path = os.path.join(UPLOAD_DIR, tmp_name)
    with open(tmp_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    try:
        engine = get_engine()
        result = engine.add_document(tmp_path, file.filename)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


@app.get("/api/documents")
def list_documents():
    engine = get_engine()
    return {"documents": engine.list_documents()}


@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: str):
    engine = get_engine()
    deleted = engine.delete_document(doc_id)
    if deleted == 0:
        raise HTTPException(status_code=404, detail="Document not found")
    return {"deleted_chunks": deleted}


@app.delete("/api/documents")
def clear_documents():
    engine = get_engine()
    engine.clear_all()
    return {"status": "cleared"}


@app.post("/api/query")
def query(req: QueryRequest):
    engine = get_engine()
    try:
        result = engine.generate(req.query, req.session_id, top_k=req.top_k)
        return result
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/query/stream")
def query_stream(req: QueryRequest):
    engine = get_engine()

    def event_generator():
        try:
            for event_type, data in engine.generate_stream(req.query, req.session_id, top_k=req.top_k):
                payload = json.dumps({"type": event_type, "data": data})
                yield f"data: {payload}\n\n"
        except RuntimeError as e:
            payload = json.dumps({"type": "error", "data": str(e)})
            yield f"data: {payload}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.post("/api/session/clear")
def clear_session(req: ClearSessionRequest):
    engine = get_engine()
    engine.clear_session(req.session_id)
    return {"status": "cleared"}


@app.get("/api/health")
def health():
    engine = get_engine()
    return {
        "status": "ok",
        "documents_indexed": engine.collection.count(),
        "groq_configured": engine.groq_client is not None,
    }


# Serve the frontend as static files (index.html at "/")
FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend")
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
