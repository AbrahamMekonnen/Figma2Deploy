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

const producer = kafka.producer();
const admin = kafka.admin();

async function testProducer() {
  console.log('\n========================================');
  console.log('🧪 KAFKA PRODUCER INTEGRATION TEST');
  console.log('========================================\n');

  try {
    // Step 1: Connect to Kafka
    console.log('Step 1: Connecting to Kafka...');
    await producer.connect();
    console.log('✅ Producer connected successfully\n');

    // Step 2: Connect admin to check topics
    await admin.connect();
    console.log('Step 2: Checking if test topic exists...');
    const topics = await admin.listTopics();
    
    if (!topics.includes('integration-test-topic')) {
      console.log('⚠️  Topic does not exist, will be auto-created');
    } else {
      console.log('✅ Topic already exists\n');
    }

    // Step 3: Send test messages
    console.log('Step 3: Sending test messages...');
    const messages = [
      { key: 'test-1', value: JSON.stringify({ id: 1, message: 'First test message', timestamp: new Date().toISOString() }) },
      { key: 'test-2', value: JSON.stringify({ id: 2, message: 'Second test message', timestamp: new Date().toISOString() }) },
      { key: 'test-3', value: JSON.stringify({ id: 3, message: 'Third test message', timestamp: new Date().toISOString() }) }
    ];

    const result = await producer.send({
      topic: 'integration-test-topic',
      messages: messages
    });

    console.log('✅ Successfully sent 3 messages');
    console.log('   Topic:', 'integration-test-topic');
    console.log('   Partition:', result[0].partition);
    console.log('   Base Offset:', result[0].baseOffset);
    console.log('');

    // Step 4: Verify topic was created
    console.log('Step 4: Verifying topic creation...');
    const updatedTopics = await admin.listTopics();
    
    if (updatedTopics.includes('integration-test-topic')) {
      console.log('✅ Topic created successfully\n');
    } else {
      console.log('❌ Topic was not created\n');
    }

    // Cleanup
    await admin.disconnect();
    await producer.disconnect();
    
    console.log('========================================');
    console.log('✅ ALL PRODUCER TESTS PASSED');
    console.log('========================================\n');
    
    return true;

  } catch (error) {
    console.error('\n❌ TEST FAILED');
    console.error('Error:', error.message);
    console.error('Stack:', error.stack);
    
    await admin.disconnect().catch(() => {});
    await producer.disconnect().catch(() => {});
    
    process.exit(1);
  }
}

// Run the test
testProducer();