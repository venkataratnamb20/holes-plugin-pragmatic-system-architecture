# Java templates (Spring Boot 3, Spring Modulith, Spring Kafka, Spring AMQP)

Examples follow the book's case: Patient Treatment publishes `TreatmentCompleted`, Invoicing
consumes it. Pick the section that matches the stage.

## Stage 1–2: in-process events with a publication registry (Spring Modulith)

Spring Modulith stores each event publication in the same transaction as the business
change and marks it complete when the listener succeeds: an outbox for in-process events
without writing one yourself.

```xml
<dependency>
  <groupId>org.springframework.modulith</groupId>
  <artifactId>spring-modulith-starter-jpa</artifactId>
</dependency>
```

```java
// patienttreatment module
public record TreatmentCompleted(UUID treatmentId, UUID patientId) {}

@Service
class TreatmentService {
    private final TreatmentRepository treatments;
    private final ApplicationEventPublisher events;

    TreatmentService(TreatmentRepository treatments, ApplicationEventPublisher events) {
        this.treatments = treatments;
        this.events = events;
    }

    @Transactional
    public void complete(UUID id) {
        Treatment treatment = treatments.findById(id).orElseThrow();
        treatment.complete();
        events.publishEvent(new TreatmentCompleted(id, treatment.getPatientId())); // registered in this transaction
    }
}

// invoicing module
@Component
class InvoicingListener {
    private final InvoiceService invoices;

    InvoicingListener(InvoiceService invoices) { this.invoices = invoices; }

    @ApplicationModuleListener // async, after commit, in its own transaction
    void on(TreatmentCompleted event) {
        invoices.createOnce(event.treatmentId()); // idempotent: unique constraint on treatment_id
    }
}
```

```properties
# Re-deliver publications that did not complete (crash, failed listener) on restart.
spring.modulith.events.republish-outstanding-events-on-restart=true
```

Housekeeping: delete completed publications on a schedule.

```java
@Component
class PublicationHousekeeping {
    private final CompletedEventPublications completed;

    PublicationHousekeeping(CompletedEventPublications completed) { this.completed = completed; }

    @Scheduled(cron = "0 30 3 * * *") // daily, off-peak
    void purge() {
        completed.deletePublicationsOlderThan(Duration.ofDays(7));
    }
}
```

Moving a module out later: annotate the event with `@Externalized("patient-treatment.events")`
and add `spring-modulith-events-kafka` or `spring-modulith-events-amqp`; the registry then
relays it to the broker.

## Hand-written outbox (JPA) when Modulith is not used

```java
@Entity
@Table(name = "outbox", schema = "patient_treatment")
class OutboxMessage {
    @Id UUID id = UUID.randomUUID();      // message id, the consumers' dedupe key
    UUID aggregateId;                     // Kafka key: keeps per-aggregate ordering
    Instant occurredAt = Instant.now();
    String status = "NotSent";
    String eventType;
    @JdbcTypeCode(SqlTypes.JSON) String eventData;
    int attempts;
    String lastError;
    Instant sentAt;
}

@Transactional // state change + outbox row commit together
public void complete(UUID id) {
    Treatment treatment = treatments.findById(id).orElseThrow();
    treatment.complete();
    outbox.save(OutboxMessage.of(id, "TreatmentCompleted.v1", json(new TreatmentCompleted(id, treatment.getPatientId()))));
}

@Scheduled(fixedDelay = 1000)
@Transactional
public void relay() {
    List<OutboxMessage> batch = outbox.lockUnsent(100); // native: ... WHERE status='NotSent' ORDER BY occurred_at LIMIT 100 FOR UPDATE SKIP LOCKED
    for (OutboxMessage m : batch) {
        var record = new ProducerRecord<>("patient-treatment.events", m.aggregateId.toString(), m.eventData);
        record.headers().add("message_id", m.id.toString().getBytes(StandardCharsets.UTF_8));
        kafka.send(record).join();                        // wait for the broker ack; failure → rollback, retried next run
        m.status = "Sent";
        m.sentAt = Instant.now();
    }
}
```

Never `repository.save(x)` followed by `kafkaTemplate.send(...)` outside an outbox: that is
the dual write the scanner reports as `MSG-DUAL-WRITE`.

## Kafka consumer: inbox + capped retries + dead-letter topic

```java
@Bean
DefaultErrorHandler kafkaErrorHandler(KafkaTemplate<Object, Object> template) {
    var recoverer = new DeadLetterPublishingRecoverer(template);   // publishes to <topic>.DLT
    var backOff = new ExponentialBackOffWithMaxRetries(5);         // book: cap retries (5 or 10)
    backOff.setInitialInterval(1_000L);
    backOff.setMultiplier(3.0);
    var handler = new DefaultErrorHandler(recoverer, backOff);
    handler.addNotRetryableExceptions(ValidationException.class);  // permanent: straight to DLT
    return handler;
}

@KafkaListener(topics = "patient-treatment.events", groupId = "invoicing")
@Transactional
public void on(TreatmentCompleted event, @Header("message_id") byte[] rawMessageId) {
    String messageId = new String(rawMessageId, StandardCharsets.UTF_8);
    if (inbox.existsById(messageId)) {
        return;                                    // duplicate delivery
    }
    inbox.save(new InboxMessage(messageId, "TreatmentCompleted.v1"));
    invoices.createOnce(event.treatmentId());
}
```

Spring Boot wires a single `CommonErrorHandler` bean into the listener container factory.
The inbox row and the invoice commit together; a concurrent duplicate fails on the primary
key, rolls back and is skipped on retry.

## RabbitMQ consumer (Spring AMQP): DLX and retry cap

```java
@Bean
Queue treatmentCompletedQueue() {
    return QueueBuilder.durable("invoicing.treatment-completed")
            .deadLetterExchange("invoicing.dlx")
            .build();
}
```

```properties
spring.rabbitmq.listener.simple.retry.enabled=true
spring.rabbitmq.listener.simple.retry.max-attempts=5
spring.rabbitmq.listener.simple.retry.initial-interval=1s
spring.rabbitmq.listener.simple.retry.multiplier=3
spring.rabbitmq.listener.simple.default-requeue-rejected=false
```

After the last attempt the message is rejected without requeue and RabbitMQ routes it to the
dead-letter exchange; bind `invoicing.dlq` to `invoicing.dlx` and follow the DLQ runbook.

## Housekeeping for hand-written tables

```java
@Scheduled(cron = "0 0 3 * * *")
@Transactional
public void cleanUp() {
    outbox.deleteSentBefore(Instant.now().minus(Duration.ofDays(7)));
    inbox.deleteProcessedBefore(Instant.now().minus(Duration.ofDays(7)));
}
```

Run scheduled jobs on one instance only (ShedLock or a platform scheduler) once there are
several instances.
