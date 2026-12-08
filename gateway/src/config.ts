
import path from "node:path";
import { fileURLToPath } from "node:url";
import dotenv from "dotenv";

const currentFile = fileURLToPath(import.meta.url);
const currentDir = path.dirname(currentFile);
const projectRoot = path.resolve(currentDir, "../..");

dotenv.config({
  path: path.join(projectRoot, ".env"),
});

export const config = {
  port: Number(process.env.GATEWAY_PORT ?? 3100),
  backendUrl:
    process.env.BACKEND_INTERNAL_URL ?? "http://127.0.0.1:8000",

  secret:
    process.env.GATEWAY_SECRET ?? "e49c17b9bfa149949daf64eba221b3f1d5c838f50b3144a4826e7978598a9083",

  host: process.env.GATEWAY_HOST ?? "127.0.0.1",
  pollMs: Number(process.env.OUTBOX_POLL_MS ?? 2500),
  minSendIntervalMs: Math.max(5000, Number(process.env.OUTBOX_MIN_SEND_INTERVAL_MS) || 12000),
};
