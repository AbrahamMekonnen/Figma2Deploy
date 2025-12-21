
#pip install fastapi "uvicorn[standard]" aiokafka python-dotenv "dependencies to install"
import os
import re
import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from dotenv import load_dotenv
from fastapi.middleware.cors import CORSMiddleware

load_dotenv()

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"], # Your React URL
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Data model for the request
class FigmaLink(BaseModel):
    url: str

# Helper to pull the ID out of the URL
def extract_file_key(url: str):
    # Regex looks for the string after /file/ or /design/
    match = re.search(r"figma\.com/(?:file|design)/([a-zA-Z0-9]+)", url)
    return match.group(1) if match else None

@app.post("/generate")
async def start_pipeline(payload: FigmaLink):
    file_key = extract_file_key(payload.url)
    token = os.getenv("FIGMA_TOKEN")

    if not file_key:
        raise HTTPException(status_code=400, detail="Invalid Figma URL")
    
    # 1. Print the Key to your terminal (to confirm step 1 works)
    print(f" Received request for File Key: {file_key}")

    # 2. Real-world check: Talk to Figma
    headers = {"X-Figma-Token": token}
    async with httpx.AsyncClient() as client:
        response = await client.get(
            f"https://api.figma.com/v1/files/{file_key}", 
            headers=headers,
            timeout=30.0
        )
    
    if response.status_code != 200:
        raise HTTPException(status_code=response.status_code, detail="Figma API error")

    file_data = response.json()
    
    # Return success to the frontend
    return {
        "status": "success",
        "file_name": file_data.get("name"),
        "file_key": file_key
    }
