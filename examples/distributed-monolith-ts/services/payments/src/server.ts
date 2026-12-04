import express from "express";
import { router } from "./routes";

const app = express();
app.use(express.json({ limit: "50kb" }));
app.get("/healthz", (_req, res) => res.json({ status: "ok" }));
app.use(router);

const port = Number(process.env.PORT ?? 3002);
app.listen(port, () => console.log(`payments listening on ${port}`));
