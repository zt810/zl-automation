import path from "node:path";
import dotenv from "dotenv";
dotenv.config({ path: path.resolve(process.cwd(), "../.env") });
export const config = {
  port: Number(process.env.GATEWAY_PORT ?? 3100),
  backendUrl: process.env.BACKEND_INTERNAL_URL ?? "http://127.0.0.1:8000",
  secret: process.env.GATEWAY_SECRET ?? "change-this-local-secret",
  host: process.env.GATEWAY_HOST ?? "127.0.0.1",
  pollMs: Number(process.env.OUTBOX_POLL_MS ?? 2500),
  minSendIntervalMs: Math.max(10000, Number(process.env.OUTBOX_MIN_SEND_INTERVAL_MS) || 12000),
};
