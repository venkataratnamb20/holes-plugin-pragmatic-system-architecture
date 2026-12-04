import amqp from "amqplib";
import { EXCHANGE, FernleafEvent, withTransaction } from "@fernleaf/models";
import { alreadyProcessed, release } from "./repository";

const QUEUE = "inventory.order-events";

export async function startConsumer(): Promise<void> {
  const connection = await amqp.connect(process.env.AMQP_URL ?? "amqp://rabbitmq");
  const channel = await connection.createChannel();
  await channel.assertExchange(EXCHANGE, "topic", { durable: true });
  await channel.assertQueue(QUEUE, { durable: true });
  await channel.bindQueue(QUEUE, EXCHANGE, "order.cancelled");
  await channel.prefetch(10);

  await channel.consume(QUEUE, async (msg) => {
    if (!msg) return;
    try {
      const event = JSON.parse(msg.content.toString()) as FernleafEvent;
      const messageId = msg.properties.messageId ?? `${event.type}:${event.orderId}`;
      if (event.type === "order.cancelled") {
        await withTransaction(async (client) => {
          if (await alreadyProcessed(client, messageId)) return;
          await release(client, event.reservationId);
        });
      }
      channel.ack(msg);
    } catch (err) {
      console.error("could not handle message", (err as Error).message);
      channel.nack(msg, false, false);
    }
  });
}
