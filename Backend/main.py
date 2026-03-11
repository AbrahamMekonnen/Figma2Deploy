from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from groq import Groq
import httpx
import os
import json
import re
import base64
from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="Figma2Deploy API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

FIGMA_TOKEN = os.getenv("FIGMA_TOKEN")
GROQ_KEY = os.getenv("GROQ_API_KEY")
VERCEL_TOKEN = os.getenv("Vercel")

groq = Groq(api_key=GROQ_KEY)


class FigmaRequest(BaseModel):
    url: str

class GenerateRequest(BaseModel):
    figma_data: dict
    file_name: str = "Untitled"

class DeployRequest(BaseModel):
    code: str
    file_name: str = "Untitled"


def extract_file_key(url: str) -> str:
    match = re.search(r'figma\.com/(?:file|design)/([a-zA-Z0-9]+)', url)
    if not match:
        raise HTTPException(status_code=400, detail="Invalid Figma URL.")
    return match.group(1)


def serialize_node(node: dict, depth: int = 0) -> dict:
    if depth > 4:
        return {"id": node.get("id"), "name": node.get("name"), "type": node.get("type")}

    base = {"id": node.get("id"), "name": node.get("name"), "type": node.get("type")}

    for key in ["absoluteBoundingBox", "fills", "strokes", "style", "characters",
                "layoutMode", "itemSpacing", "paddingTop", "paddingBottom",
                "paddingLeft", "paddingRight", "cornerRadius", "opacity", "effects"]:
        if node.get(key) is not None:
            base[key] = node[key]

    if node.get("children"):
        base["children"] = [serialize_node(c, depth + 1) for c in node["children"]]

    return base


def clean_code(raw: str) -> str:
    raw = re.sub(r"^```(?:jsx?|tsx?|javascript)?\n?", "", raw.strip())
    raw = re.sub(r"\n?```$", "", raw.strip())
    return raw.strip()


def build_vercel_payload(react_code: str, project_name: str) -> dict:
    clean = re.sub(r'^import\s+.*from\s+[\'"].*[\'"];?\n?', '', react_code, flags=re.MULTILINE)
    clean = re.sub(r'^export\s+default\s+App;?\n?', '', clean, flags=re.MULTILINE)

    index_html = f"""<!DOCTYPE html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Figma2Deploy</title>
    <script src="https://unpkg.com/react@18/umd/react.production.min.js"></script>
    <script src="https://unpkg.com/react-dom@18/umd/react-dom.production.min.js"></script>
    <script src="https://unpkg.com/@babel/standalone/babel.min.js"></script>
    <style>* {{ margin:0; padding:0; box-sizing:border-box; }}</style>
  </head>
  <body>
    <div id="root"></div>
    <script type="text/babel">
const {{ useState, useEffect, useRef }} = React;
{clean}
const root = ReactDOM.createRoot(document.getElementById('root'));
root.render(React.createElement(App));
    </script>
  </body>
</html>"""

    def to_b64(text: str) -> str:
        return base64.b64encode(text.encode()).decode()

    slug = re.sub(r'[^a-z0-9-]', '-', project_name.lower())[:30].strip('-')

    return {
        "name": f"figma2deploy-{slug}",
        "files": [
            {"file": "index.html", "data": to_b64(index_html), "encoding": "base64"},
        ],
        "projectSettings": {
            "framework": None,
            "buildCommand": "",
            "outputDirectory": ".",
        },
    }


@app.get("/")
def root():
    return {"status": "ok", "message": "Figma2Deploy API running"}


@app.post("/figma")
async def fetch_figma(req: FigmaRequest):
    if not FIGMA_TOKEN:
        raise HTTPException(status_code=500, detail="FIGMA_TOKEN not set")

    file_key = extract_file_key(req.url)

    async with httpx.AsyncClient(timeout=30) as client:
        res = await client.get(
            f"https://api.figma.com/v1/files/{file_key}",
            headers={"X-Figma-Token": FIGMA_TOKEN},
        )

    if res.status_code != 200:
        raise HTTPException(status_code=res.status_code, detail=f"Figma API error: {res.text[:300]}")

    data = res.json()
    return {
        "file_key": file_key,
        "file_name": data.get("name", "Untitled"),
        "last_modified": data.get("lastModified"),
        "figma_data": serialize_node(data["document"]),
    }


@app.post("/interpret")
async def interpret(req: GenerateRequest):
    if not GROQ_KEY:
        raise HTTPException(status_code=500, detail="GROQ_API_KEY not set")

    prompt = f"""You are a senior UI/UX analyst. Analyze this Figma design JSON and return a clear, structured interpretation.

FIGMA FILE: "{req.file_name}"
FIGMA DATA:
{json.dumps(req.figma_data, indent=2)[:12000]}

Return your analysis in this exact format:

TYPE: (what kind of UI this is)

SECTIONS:
- List each major section/component you detect

COLORS:
- List all hex color values found in fills

TYPOGRAPHY:
- Font families, sizes, weights detected

LAYOUT:
- How the layout is structured

NOTES:
- Any important design details to preserve when coding"""

    async def stream():
        try:
            completion = groq.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": prompt}],
                stream=True,
                max_tokens=2000,
            )
            for chunk in completion:
                text = chunk.choices[0].delta.content
                if text:
                    yield text
        except Exception as e:
            yield f"\n[ERROR: {str(e)}]"

    return StreamingResponse(stream(), media_type="text/plain")


@app.post("/generate")
async def generate(req: GenerateRequest):
    if not GROQ_KEY:
        raise HTTPException(status_code=500, detail="GROQ_API_KEY not set")

    prompt = f"""You are an expert frontend engineer. Convert this Figma design into a production-ready React component.

FIGMA FILE: "{req.file_name}"
FIGMA DATA:
{json.dumps(req.figma_data, indent=2)[:12000]}

STRICT RULES:
1. Output ONLY raw React JSX — no markdown, no backticks, no explanation
2. Start with: import React, {{ useState }} from 'react';
3. End with: export default App;
4. Use a function named App: function App() {{ ... }}
5. Use ONLY inline styles — no CSS files, no Tailwind, no external libraries
6. Extract every color from the fills array in the JSON
7. Match font sizes and weights from the style objects exactly
8. Use flexbox/grid to replicate Figma auto-layout
9. For images use placeholder divs with matching dimensions and background color
10. Add hover states on buttons/cards using onMouseEnter/onMouseLeave + useState

Start your response immediately with: import React"""

    async def stream():
        try:
            completion = groq.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": prompt}],
                stream=True,
                max_tokens=4000,
            )
            for chunk in completion:
                text = chunk.choices[0].delta.content
                if text:
                    yield text
        except Exception as e:
            yield f"\n[ERROR: {str(e)}]"

    return StreamingResponse(stream(), media_type="text/plain")


@app.post("/deploy")
async def deploy(req: DeployRequest):
    if not VERCEL_TOKEN:
        raise HTTPException(status_code=500, detail="VERCEL_TOKEN not set")

    code = clean_code(req.code)
    payload = build_vercel_payload(code, req.file_name)

    async with httpx.AsyncClient(timeout=60) as client:
        res = await client.post(
            "https://api.vercel.com/v13/deployments",
            headers={
                "Authorization": f"Bearer {VERCEL_TOKEN}",
                "Content-Type": "application/json",
            },
            json=payload,
        )

    if res.status_code not in (200, 201):
        raise HTTPException(status_code=res.status_code, detail=f"Vercel deploy error: {res.text[:400]}")

    data = res.json()
    return {
        "url": f"https://{data['url']}",
        "deployment_id": data.get("id"),
        "status": data.get("readyState", "DEPLOYING"),
    }


@app.get("/deploy/status/{deployment_id}")
async def deploy_status(deployment_id: str):
    if not VERCEL_TOKEN:
        raise HTTPException(status_code=500, detail="VERCEL_TOKEN not set")

    async with httpx.AsyncClient(timeout=15) as client:
        res = await client.get(
            f"https://api.vercel.com/v13/deployments/{deployment_id}",
            headers={"Authorization": f"Bearer {VERCEL_TOKEN}"},
        )

    data = res.json()
    return {
        "status": data.get("readyState"),
        "url": f"https://{data.get('url', '')}",
    }