import express, { Request, Response, NextFunction } from "express";
import cors from "cors";
import { config } from "./config.js";
import { ZaloManager } from "./zalo-manager.js";

const app = express();
const manager = new ZaloManager();
app.use(cors({ origin: ["http://127.0.0.1:5173", "http://localhost:5173"] }));
app.use(express.json({ limit: "1mb" }));

function requireGatewayKey(req: Request, res: Response, next: NextFunction) {
  if (req.header("X-Gateway-Key") !== config.secret) return res.status(401).json({ error: "Gateway authentication failed" });
  next();
}

app.get("/health", (_req, res) => res.json({ status: "ok", service: "zalo-gateway", accounts: manager.list() }));
app.get("/accounts", requireGatewayKey, (_req, res) => res.json(manager.list()));
app.post("/accounts/:id/login", requireGatewayKey, async (req, res) => {
  try { res.status(202).json(await manager.startLogin(String(req.params.id))); }
  catch (err) { res.status(500).json({ error: (err as Error).message }); }
});
app.get("/accounts/:id/qr/status", requireGatewayKey, (req, res) => {
  res.setHeader("Cache-Control", "no-store");
  res.json(manager.qrStatus(String(req.params.id)));
});

app.get("/accounts/:id/qr", requireGatewayKey, (req, res) => {
  const image = manager.qrImage(String(req.params.id));
  if (!image) return res.status(404).json({ error: "QR has not been generated yet" });

  res.setHeader("Cache-Control", "no-store, no-cache, must-revalidate");
  res.setHeader("Pragma", "no-cache");
  res.type("png").send(Buffer.from(image, "base64"));
});
app.post("/accounts/:id/groups/sync", requireGatewayKey, async (req, res) => {
  try { res.json({ groups: await manager.syncGroups(String(req.params.id)) }); }
  catch (err) { res.status(409).json({ error: (err as Error).message }); }
});
app.post("/accounts/:id/users/lookup", requireGatewayKey, async (req, res) => {
  try { res.json(await manager.lookupUserId(String(req.params.id), String(req.body?.phone ?? ""))); }
  catch (err) { res.status(409).json({ error: (err as Error).message }); }
});
app.post("/accounts/:id/disconnect", requireGatewayKey, async (req, res) => {
  await manager.disconnect(String(req.params.id));
  res.json({ ok: true });
});

app.listen(config.port, config.host, async () => {
  console.info(`[gateway] listening on http://${config.host}:${config.port}`);
  try { await (await import("./backend-client.js")).backend.post("/internal/gateway/reset"); }
  catch (err) { console.error("[gateway] backend startup reconciliation failed:", (err as Error).message); }
  manager.startOutboxPolling();
});
