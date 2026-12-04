# .NET templates (MassTransit v8 + EF Core)

MassTransit ships a transactional outbox (sender side) and an inbox (consumer-side
duplicate detection) on top of EF Core, plus retry policies and error queues. Check the
licence terms of the MassTransit major version you adopt (v8 is open source; later major
versions changed licensing). Examples follow the book's case: Patient Treatment publishes
`TreatmentCompleted`, Invoicing consumes it.

## Stage 1: in-memory transport inside the modular monolith

```csharp
builder.Services.AddMassTransit(x =>
{
    x.AddConsumers(typeof(InvoicingModule).Assembly);
    x.UsingInMemory((context, cfg) => cfg.ConfigureEndpoints(context));
});
```

In-memory messages are lost if the process dies. That is acceptable while lost events are
rare (book: about one every two weeks, fixed by hand); count failures so you notice when
they reach dozens a day.

## Message contract (public event, in the producer's Contracts project)

```csharp
namespace Clinic.PatientTreatment.Contracts;

public record TreatmentCompleted(Guid TreatmentId, Guid PatientId);
```

## DbContext: schema per module plus outbox/inbox tables

```csharp
public class InvoicingDbContext(DbContextOptions<InvoicingDbContext> options) : DbContext(options)
{
    public DbSet<Invoice> Invoices => Set<Invoice>();

    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        modelBuilder.HasDefaultSchema("invoicing");
        modelBuilder.Entity<Invoice>().HasIndex(i => i.TreatmentId).IsUnique(); // natural idempotency key
        modelBuilder.AddInboxStateEntity();
        modelBuilder.AddOutboxMessageEntity();
        modelBuilder.AddOutboxStateEntity();
    }
}
```

Add the same three entity calls to the producer's DbContext and create migrations for both.

## Registration: outbox, retries, error queue

```csharp
builder.Services.AddDbContext<InvoicingDbContext>(o =>
    o.UseNpgsql(builder.Configuration.GetConnectionString("clinic")));

builder.Services.AddMassTransit(x =>
{
    x.AddConsumer<TreatmentCompletedConsumer, TreatmentCompletedConsumerDefinition>();

    x.AddEntityFrameworkOutbox<InvoicingDbContext>(o =>
    {
        o.UsePostgres();
        o.UseBusOutbox();                                       // Publish/Send outside consumers go through the outbox
        o.QueryDelay = TimeSpan.FromSeconds(1);                 // relay polling interval
        o.DuplicateDetectionWindow = TimeSpan.FromMinutes(30);  // inbox retention for dedupe
    });

    x.UsingRabbitMq((context, cfg) =>
    {
        cfg.Host(builder.Configuration.GetConnectionString("rabbitmq"));
        cfg.ConfigureEndpoints(context);
    });
});

public class TreatmentCompletedConsumerDefinition : ConsumerDefinition<TreatmentCompletedConsumer>
{
    protected override void ConfigureConsumer(
        IReceiveEndpointConfigurator endpoint,
        IConsumerConfigurator<TreatmentCompletedConsumer> consumer,
        IRegistrationContext context)
    {
        // Book: cap retries (5 or 10); spaced attempts for transient errors.
        endpoint.UseMessageRetry(r =>
        {
            r.Intervals(1_000, 5_000, 30_000, 120_000, 600_000);
            r.Ignore<ValidationException>();                     // permanent: no retry
        });
        endpoint.UseEntityFrameworkOutbox<InvoicingDbContext>(context); // inbox + outbox for this consumer
    }
}
```

When retries are exhausted, MassTransit moves the message to the `<queue>_error` queue (with
the exception in its headers): that queue is the DLQ. Monitor its depth and follow the DLQ
runbook; move fixed messages back to the main queue to replay them. For a second level of
spaced retries, add `UseDelayedRedelivery` (needs a delayed-message scheduler).

## Producer: state change and outbox row in one transaction

```csharp
public class CompleteTreatmentHandler(PatientTreatmentDbContext db, IPublishEndpoint publish)
{
    public async Task Handle(Guid treatmentId, CancellationToken ct)
    {
        var treatment = await db.Treatments.FindAsync([treatmentId], ct)
            ?? throw new TreatmentNotFoundException(treatmentId);
        treatment.Complete();
        await publish.Publish(new TreatmentCompleted(treatment.Id, treatment.PatientId), ct);
        await db.SaveChangesAsync(ct); // commits the change AND the outbox message together
    }
}
```

With `UseBusOutbox`, `Publish` only stores the message; a background delivery service sends
it after `SaveChangesAsync` commits. Never call `SaveChangesAsync` and then publish on the bus
directly (the dual write the scanner reports as `MSG-DUAL-WRITE`).

## Consumer: idempotent by message id and by business key

```csharp
public class TreatmentCompletedConsumer(InvoicingDbContext db) : IConsumer<TreatmentCompleted>
{
    public async Task Consume(ConsumeContext<TreatmentCompleted> context)
    {
        var message = context.Message;
        // Inbox: the outbox middleware already skipped duplicates by MessageId.
        // Business key: one invoice per treatment, even if a duplicate slipped through.
        if (await db.Invoices.AnyAsync(i => i.TreatmentId == message.TreatmentId, context.CancellationToken))
            return;
        db.Invoices.Add(Invoice.For(message.TreatmentId, message.PatientId));
        // No SaveChangesAsync here: the middleware saves the DbContext, the inbox state and
        // any outgoing messages in one transaction after Consume returns.
    }
}
```

## Housekeeping

The EF outbox removes delivered outbox messages and cleans inbox state older than
`DuplicateDetectionWindow`; confirm this in the version you run and watch table sizes. Your
own archive tables (if any) still need a scheduled job (Hangfire, Quartz, a hosted
`BackgroundService` with a daily timer).

## Without MassTransit

Same shapes by hand: an `OutboxMessage` entity saved in the same `SaveChangesAsync` as the
change; a `BackgroundService` relay that reads `NotSent` rows with
`FOR UPDATE SKIP LOCKED` and publishes; an `InboxMessage` table with a unique key on the
sender's message id checked inside the consumer's transaction; Azure Service Bus
`MaxDeliveryCount` (default dead-letter sub-queue) or RabbitMQ `x-dead-letter-exchange` for
the DLQ.
