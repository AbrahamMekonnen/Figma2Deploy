const { Kafka } = require('kafkajs');

// Kafka configuration
const kafka = new Kafka({
  clientId: 'kafka-integration-test',
  brokers: ['localhost:9093'],
  retry: {
    initialRetryTime: 100,
    retries: 8
  }
});

const consumer = kafka.consumer({ groupId: 'integration-test-group' });

async function testConsumer() {
  console.log('\n========================================');
  console.log('🧪 KAFKA CONSUMER INTEGRATION TEST');
  console.log('========================================\n');

  const receivedMessages = [];
  const expectedMessageCount = 3;

  try {
    // Step 1: Connect to Kafka
    console.log('Step 1: Connecting consumer to Kafka...');
    await consumer.connect();
    console.log('✅ Consumer connected successfully\n');

    // Step 2: Subscribe to topic
    console.log('Step 2: Subscribing to integration-test-topic...');
    await consumer.subscribe({ 
      topic: 'integration-test-topic', 
      fromBeginning: true 
    });
    console.log('✅ Subscribed successfully\n');

    // Step 3: Consume messages
    console.log('Step 3: Consuming messages...');
    console.log('   Waiting for messages (timeout: 10 seconds)...\n');

    // Create a promise that resolves when we receive all messages or timeout
    const consumePromise = new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
        reject(new Error('Timeout: Did not receive all messages within 10 seconds'));
      }, 10000);

      consumer.run({
        eachMessage: async ({ topic, partition, message }) => {
          const value = JSON.parse(message.value.toString());
          receivedMessages.push(value);

          console.log(`   📨 Received message ${receivedMessages.length}/${expectedMessageCount}:`);
          console.log('      Key:', message.key.toString());
          console.log('      Value:', value);
          console.log('      Offset:', message.offset);
          console.log('');

          // Check if we received all messages
          if (receivedMessages.length >= expectedMessageCount) {
            clearTimeout(timeout);
            resolve();
          }
        }
      });
    });

    await consumePromise;

    // Step 4: Verify messages
    console.log('Step 4: Verifying received messages...');
    console.log(`   Expected: ${expectedMessageCount} messages`);
    console.log(`   Received: ${receivedMessages.length} messages`);

    if (receivedMessages.length === expectedMessageCount) {
      console.log('✅ Received correct number of messages\n');
    } else {
      throw new Error(`Expected ${expectedMessageCount} messages but received ${receivedMessages.length}`);
    }

    // Step 5: Verify message content
    console.log('Step 5: Verifying message content...');
    const allValid = receivedMessages.every(msg => 
      msg.id && msg.message && msg.timestamp
    );

    if (allValid) {
      console.log('✅ All messages have correct structure\n');
    } else {
      throw new Error('Some messages have invalid structure');
    }

    // Cleanup
    await consumer.disconnect();

    console.log('========================================');
    console.log('✅ ALL CONSUMER TESTS PASSED');
    console.log('========================================\n');

    process.exit(0);

  } catch (error) {
    console.error('\n❌ TEST FAILED');
    console.error('Error:', error.message);
    
    await consumer.disconnect().catch(() => {});
    process.exit(1);
  }
}

// Run the test
testConsumer();