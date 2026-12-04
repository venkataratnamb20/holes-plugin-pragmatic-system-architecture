import amqp, { Channel } from "amqplib";
import { EXCHANGE, FernleafEvent } from "@fernleaf/models";

let channel: Channel | undefined;

async function getChannel(): Promise<Channel> {
  if (!channel) {
    const connection = await amqp.connect(process.env.AMQP_URL ?? "amqp://rabbitmq");
    channel = await connection.createChannel();
    await channel.assertExchange(EXCHANGE, "topic", { durable: true });
  }
  return channel;
}

export async function publish(event: FernleafEvent): Promise<void> {
  const ch = await getChannel();
  ch.publish(EXCHANGE, event.type, Buffer.from(JSON.stringify(event)), {
    contentType: "application/json",
    persistent: true,
  });
}
