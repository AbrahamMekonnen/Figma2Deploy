# pip install fastapi "uvicorn[standard]" aiokafka python-dotenv httpx

import os
import re
import httpx
import json
from datetime import datetime
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from dotenv import load_dotenv
from fastapi.middleware.cors import CORSMiddleware
from aiokafka import AIOKafkaProducer
from contextlib import asynccontextmanager

load_dotenv()

# Global Kafka producer
kafka_producer = None

# Lifespan context manager for startup/shutdown
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Connect to Kafka
    global kafka_producer
    kafka_producer = AIOKafkaProducer(
        bootstrap_servers=os.getenv("KAFKA_BROKER", "localhost:9093"),
        value_serializer=lambda v: json.dumps(v).encode('utf-8')
    )
    await kafka_producer.start()
    print("✅ Kafka Producer connected")
    
    yield
    
    # Shutdown: Disconnect from Kafka
    await kafka_producer.stop()
    print("👋 Kafka Producer disconnected")

app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],  # Your React URL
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

@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "kafka_connected": kafka_producer is not None
    }

@app.post("/generate")
async def start_pipeline(payload: FigmaLink):
    file_key = extract_file_key(payload.url)
    token = os.getenv("FIGMA_TOKEN")

    if not file_key:
        raise HTTPException(status_code=400, detail="Invalid Figma URL")
    
    # 1. Print the Key to your terminal (to confirm step 1 works)
    print(f"📥 Received request for File Key: {file_key}")

    # 2. Real-world check: Talk to Figma API
    headers = {"X-Figma-Token": token}
    async with httpx.AsyncClient() as client:
        response = await client.get(
            f"https://api.figma.com/v1/files/{file_key}", 
            headers=headers,
            timeout=30.0
        )
    print(f"Figma API Status: {response.status_code}")
    print(f"Figma API Response: {response.text}")
    if response.status_code != 200:
        raise HTTPException(status_code=response.status_code, detail="Figma API error")

    file_data = response.json()
    
    # 3. Generate job ID
    job_id = f"job-{datetime.now().timestamp()}-{file_key[:8]}"
    
    # 4. Publish to Kafka
    kafka_message = {
        "job_id": job_id,
        "figma_url": payload.url,
        "file_key": file_key,
        "file_name": file_data.get("name"),
        "timestamp": datetime.now().isoformat(),
        "status": "pending"
    }
    
    try:
        await kafka_producer.send(
            topic="figma-url-requests",
            value=kafka_message,
            key=job_id.encode('utf-8')
        )
        print(f"📤 Published to Kafka: {job_id}")
        print(f"   Topic: figma-url-requests")
        print(f"   File: {file_data.get('name')}")
    except Exception as e:
        print(f"❌ Kafka publish error: {e}")
        raise HTTPException(status_code=500, detail="Failed to publish to Kafka")
    
    # 5. Return success to the frontend
    return {
        "status": "success",
        "job_id": job_id,
        "file_name": file_data.get("name"),
        "file_key": file_key,
        "message": "Your design is being processed by AI agents"
    }