const { Kafka } = require('kafkajs');

// Kafka configuration
const kafka = new Kafka({
  clientId: 'kafka-e2e-test',
  brokers: ['localhost:9093'],
  retry: {
    initialRetryTime: 100,
    retries: 8
  }
});

const producer = kafka.producer();
const consumer = kafka.consumer({ groupId: 'e2e-test-group' });
const admin = kafka.admin();

async function endToEndTest() {
  console.log('\n========================================');
  console.log('🧪 KAFKA END-TO-END INTEGRATION TEST');
  console.log('========================================\n');

  const testTopic = 'e2e-test-topic';
  const testMessages = [
    { key: 'msg-1', value: { type: 'test', data: 'Message 1' } },
    { key: 'msg-2', value: { type: 'test', data: 'Message 2' } },
  ];
  const receivedMessages = [];

  try {
    // Step 1: Connect everything
    console.log('Step 1: Connecting to Kafka...');
    await Promise.all([
      admin.connect(),
      producer.connect(),
      consumer.connect()
    ]);
    console.log('✅ All clients connected\n');

    // Step 2: Create topic explicitly
    console.log('Step 2: Creating test topic...');
    try {
      await admin.createTopics({
        topics: [{
          topic: testTopic,
          numPartitions: 1,
          replicationFactor: 1
        }]
      });
      console.log('✅ Topic created\n');
    } catch (error) {
      if (error.message.includes('already exists')) {
        console.log('⚠️  Topic already exists, continuing...\n');
      } else {
        throw error;
      }
    }

    // Step 3: Subscribe consumer
    console.log('Step 3: Subscribing consumer...');
    await consumer.subscribe({ topic: testTopic, fromBeginning: true });
    console.log('✅ Consumer subscribed\n');

    // Step 4: Start consuming
    console.log('Step 4: Starting consumer...');
    const consumePromise = new Promise((resolve) => {
      consumer.run({
        eachMessage: async ({ message }) => {
          const value = JSON.parse(message.value.toString());
          receivedMessages.push(value);
          
          console.log(`   📨 Received: ${value.data}`);
          
          if (receivedMessages.length === testMessages.length) {
            resolve();
          }
        }
      });
    });
    console.log('✅ Consumer running\n');

    // Step 5: Wait for consumer to be ready
    console.log('Step 5: Waiting for consumer to be ready...');
    await new Promise(resolve => setTimeout(resolve, 2000));
    console.log('✅ Consumer ready\n');

    // Step 6: Send messages
    console.log('Step 6: Sending test messages...');
    await producer.send({
      topic: testTopic,
      messages: testMessages.map(msg => ({
        key: msg.key,
        value: JSON.stringify(msg.value)
      }))
    });
    console.log(`✅ Sent ${testMessages.length} messages\n`);

    // Step 7: Wait for messages
    console.log('Step 7: Waiting for messages to be consumed...');
    const timeout = new Promise((_, reject) => 
      setTimeout(() => reject(new Error('Timeout waiting for messages')), 10000)
    );
    
    await Promise.race([consumePromise, timeout]);
    console.log('✅ All messages received\n');

    // Step 8: Verify
    console.log('Step 8: Verifying results...');
    console.log(`   Expected messages: ${testMessages.length}`);
    console.log(`   Received messages: ${receivedMessages.length}`);
    
    if (receivedMessages.length === testMessages.length) {
      console.log('✅ Message count matches\n');
    } else {
      throw new Error('Message count mismatch');
    }

    // Verify content
    const allMatch = receivedMessages.every((msg, idx) => 
      msg.data === testMessages[idx].value.data
    );
    
    if (allMatch) {
      console.log('✅ Message content matches\n');
    } else {
      throw new Error('Message content mismatch');
    }

    // Cleanup
    console.log('Step 9: Cleaning up...');
    await consumer.disconnect();
    await producer.disconnect();
    await admin.disconnect();
    console.log('✅ Cleanup complete\n');

    console.log('========================================');
    console.log('✅ END-TO-END TEST PASSED');
    console.log('========================================\n');
    
    process.exit(0);

  } catch (error) {
    console.error('\n❌ TEST FAILED');
    console.error('Error:', error.message);
    console.error('Stack:', error.stack);
    
    await consumer.disconnect().catch(() => {});
    await producer.disconnect().catch(() => {});
    await admin.disconnect().catch(() => {});
    
    process.exit(1);
  }
}

// Run the test
endToEndTest();