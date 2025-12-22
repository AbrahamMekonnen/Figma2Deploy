"""
Test script to verify FastAPI publishes to Kafka correctly
"""
import asyncio
import json
from aiokafka import AIOKafkaConsumer

async def test_consumer():
    """Listen for messages published by FastAPI"""
    
    consumer = AIOKafkaConsumer(
        'figma-url-requests',
        bootstrap_servers='localhost:9093',
        auto_offset_reset='earliest',
        value_deserializer=lambda m: json.loads(m.decode('utf-8'))
    )
    
    await consumer.start()
    print("🎧 Listening for messages from FastAPI...")
    print("   Topic: figma-url-requests")
    print("   Waiting... (Press Ctrl+C to stop)\n")
    
    try:
        async for message in consumer:
            print(f"📨 Received message:")
            print(f"   Job ID: {message.value.get('job_id')}")
            print(f"   Figma URL: {message.value.get('figma_url')}")
            print(f"   File Name: {message.value.get('file_name')}")
            print(f"   Status: {message.value.get('status')}")
            print(f"   Timestamp: {message.value.get('timestamp')}")
            print("-------------------------------------------\n")
    except KeyboardInterrupt:
        print("\nStopping listener...")
    finally:
        await consumer.stop()

if __name__ == "__main__":
    asyncio.run(test_consumer())