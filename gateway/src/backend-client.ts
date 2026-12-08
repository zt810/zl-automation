import axios from "axios";
import { config } from "./config.js";

export const backend = axios.create({
  baseURL: `${config.backendUrl}/api`,
  timeout: 15000,
  headers: { "X-Gateway-Key": config.secret, "Content-Type": "application/json" },
});

export async function reportAccount(accountId: string, status: string, zcaUserId = "", error = "", displayName = "") {
  try {
    await backend.post(`/internal/accounts/${accountId}/status`, {
      status, zca_user_id: zcaUserId, display_name: displayName, error
    });
  } catch (err) {
    console.error(`[gateway] cannot report account ${accountId}:`, (err as Error).message);
  }
}

export async function reportInbound(payload: Record<string, unknown>) {
  try {
    await backend.post("/internal/events/message", payload);
  } catch (err) {
    console.error("[gateway] inbound event could not be persisted:", (err as Error).message);
  }
}
