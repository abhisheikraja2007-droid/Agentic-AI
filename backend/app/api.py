import os
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

app = FastAPI(title="ESG Geo Auditor API", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str | bool]:
    return {
        "status": "ok",
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY")),
        "sandbox_image": os.getenv("SANDBOX_IMAGE", "esg-geo-sandbox:latest"),
    }
