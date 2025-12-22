"""
Agent 2 - Architecture Planner with Kafka Integration

Consumes: design_spec topic (from Agent 1)
Processes: Uses Gemini AI to generate architecture plan
Produces: architecture_plan topic (for Agent 3)
"""

import os
import json
import asyncio
from datetime import datetime
from dotenv import load_dotenv
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
import google.generativeai as genai

load_dotenv()

# Configuration
KAFKA_BROKER = os.getenv("KAFKA_BROKER", "localhost:9093")
AGENT_ID = "agent-2-architecture-planner"
INPUT_TOPIC = "design_spec"
OUTPUT_TOPIC = "architecture_plan"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# Initialize Gemini
genai.configure(api_key=GEMINI_API_KEY)
model = genai.GenerativeModel('gemini-2.5-flash')


def create_architecture_prompt(design_spec):
    """Create strict prompt for Gemini"""
    pages = design_spec.get('pages', [])
    components = design_spec.get('components', [])
    styles = design_spec.get('styles', {})
    
    prompt = f"""
You are an expert React architect. Analyze this design specification EXACTLY and create a precise architecture plan.

DESIGN SPECIFICATION:
{json.dumps(design_spec, indent=2)}

CRITICAL RULES - FOLLOW STRICTLY:
1. Create routes ONLY for pages explicitly listed in "pages" array
2. Use EXACT color values, fonts, and spacing from "styles"
3. Match component hierarchy EXACTLY as shown in design
4. DO NOT add pages, routes, or features not specified
5. DO NOT speculate about authentication, APIs, or features not in design

TASK: Create a Next.js architecture plan with ONLY what's in the design.

OUTPUT FORMAT (JSON only, no markdown):
{{
  "pipeline_id": "{design_spec.get('pipeline_id', 'unknown')}",
  "routes": [
    {{
      "path": "/page-name",
      "name": "PageName",
      "component": "app/page-name/page.tsx",
      "maps_to_design_page": "Page from design"
    }}
  ],
  "component_tree": {{}},
  "file_structure": [],
  "shared_components": [],
  "design_values": {{
    "colors": {json.dumps(styles.get('colors', {}))},
    "fonts": {json.dumps(styles.get('fonts', {}))},
    "spacing": {json.dumps(styles.get('spacing', {}))}
  }},
  "tailwind_config": {{
    "theme": {{
      "extend": {{
        "colors": {json.dumps(styles.get('colors', {}))}
      }}
    }}
  }},
  "styling_approach": "Tailwind CSS with custom theme using exact design values",
  "state_management": "React hooks for local state",
  "validation": {{
    "total_pages_in_design": {len(pages)},
    "total_routes_created": {len(pages)}
  }}
}}

Return ONLY valid JSON.
"""
    return prompt


def parse_gemini_response(response_text):
    """Parse Gemini response and extract JSON"""
    try:
        text = response_text.strip()
        
        # Remove markdown if present
        if "```json" in text:
            text = text.split("```json")[1].split("```")[0].strip()
        elif "```" in text:
            text = text.split("```")[1].split("```")[0].strip()
        
        return json.loads(text)
    except json.JSONDecodeError as e:
        print(f"❌ JSON parse error: {e}")
        print(f"Raw: {response_text[:300]}...")
        return None


async def process_design(design_spec):
    """Process design spec with Gemini AI"""
    pipeline_id = design_spec.get('pipeline_id', 'unknown')
    
    print(f"\n{'='*60}")
    print(f"🏗️  Processing Pipeline: {pipeline_id}")
    print(f"{'='*60}")
    print(f"📄 Pages: {len(design_spec.get('pages', []))}")
    print(f"🧩 Components: {len(design_spec.get('components', []))}")
    
    try:
        print("🤖 Calling Gemini AI...")
        prompt = create_architecture_prompt(design_spec)
        response = model.generate_content(prompt)
        
        architecture_plan = parse_gemini_response(response.text)
        
        if architecture_plan:
            print("✅ Architecture plan generated!")
            
            # Validate
            pages_count = len(design_spec.get('pages', []))
            routes_count = len(architecture_plan.get('routes', []))
            
            if pages_count == routes_count:
                print(f"✅ Validation: {routes_count} routes for {pages_count} pages")
            else:
                print(f"⚠️  Warning: {routes_count} routes for {pages_count} pages")
            
            return architecture_plan
        else:
            print("❌ Failed to parse architecture plan")
            return None
            
    except Exception as e:
        print(f"❌ Error: {e}")
        return None


async def run_agent():
    """Main agent loop - consume from Kafka, process, produce to Kafka"""
    
    print(f"\n{'='*60}")
    print(f"🚀 AGENT 2: ARCHITECTURE PLANNER (Kafka Mode)")
    print(f"{'='*60}")
    print(f"📥 Consuming from: {INPUT_TOPIC}")
    print(f"📤 Producing to: {OUTPUT_TOPIC}")
    print(f"🔗 Kafka broker: {KAFKA_BROKER}")
    print(f"{'='*60}\n")
    
    # Initialize Kafka consumer
    consumer = AIOKafkaConsumer(
        INPUT_TOPIC,
        bootstrap_servers=KAFKA_BROKER,
        group_id=f"{AGENT_ID}-group",
        value_deserializer=lambda m: json.loads(m.decode('utf-8')),
        auto_offset_reset='latest'  # Only process new messages
    )
    
    # Initialize Kafka producer
    producer = AIOKafkaProducer(
        bootstrap_servers=KAFKA_BROKER,
        value_serializer=lambda v: json.dumps(v).encode('utf-8')
    )
    
    await consumer.start()
    await producer.start()
    
    print("✅ Connected to Kafka")
    print("👂 Listening for design specs...\n")
    
    try:
        async for message in consumer:
            design_spec = message.value
            pipeline_id = design_spec.get('pipeline_id', 'unknown')
            
            print(f"📨 Received design spec: {pipeline_id}")
            
            # Process with Gemini
            architecture_plan = await process_design(design_spec)
            
            if architecture_plan:
                # Add metadata
                architecture_plan['agent'] = AGENT_ID
                architecture_plan['timestamp'] = datetime.now().isoformat()
                architecture_plan['status'] = 'success'
                
                # Publish to Kafka
                await producer.send(
                    OUTPUT_TOPIC,
                    value=architecture_plan,
                    key=pipeline_id.encode('utf-8')
                )
                
                print(f"📤 Published architecture plan to: {OUTPUT_TOPIC}")
                print(f"   Pipeline: {pipeline_id}")
                print(f"   Routes: {len(architecture_plan.get('routes', []))}")
                print(f"{'='*60}\n")
            else:
                # Publish error
                error_message = {
                    'pipeline_id': pipeline_id,
                    'agent': AGENT_ID,
                    'status': 'error',
                    'error': 'Failed to generate architecture plan',
                    'timestamp': datetime.now().isoformat()
                }
                
                await producer.send(
                    OUTPUT_TOPIC,
                    value=error_message,
                    key=pipeline_id.encode('utf-8')
                )
                
                print(f"❌ Published error to: {OUTPUT_TOPIC}")
                print(f"{'='*60}\n")
                
    except KeyboardInterrupt:
        print("\n🛑 Shutting down Agent 2...")
    finally:
        await consumer.stop()
        await producer.stop()
        print("👋 Agent 2 stopped")


if __name__ == "__main__":
    asyncio.run(run_agent())