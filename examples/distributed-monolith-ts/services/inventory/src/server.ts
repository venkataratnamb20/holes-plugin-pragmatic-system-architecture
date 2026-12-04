import express from "express";
import { startConsumer } from "./consumer";
import { router } from "./routes";

const app = express();
app.use(express.json({ limit: "100kb" }));
app.get("/healthz", (_req, res) => res.json({ status: "ok" }));
app.use(router);

const port = Number(process.env.PORT ?? 3001);
app.listen(port, () => console.log(`inventory listening on ${port}`));

startConsumer().catch((err) => {
  console.error("consumer failed to start", err);
  process.exit(1);
});
