import { Zalo, ThreadType, LoginQRCallbackEventType } from "zca-js";
import { config } from "./config.js";
import { backend, reportAccount, reportInbound } from "./backend-client.js";

type QRStatus =
  | "idle"
  | "generating"
  | "ready"
  | "scanned"
  | "authenticating"
  | "expired"
  | "declined"
  | "error"
  | "connected";

type RuntimeAccount = {
  id: string;
  status: "disconnected" | "connecting" | "connected" | "error";
  qrImageBase64?: string;
  qrStatus: QRStatus;
  qrGeneration: number;
  generation: number;
  loginAbort?: () => unknown;
  userId?: string;
  zaloDisplayName?: string;
  api?: any;
  loginPromise?: Promise<void>;
  polling: boolean;
  lastError?: string;
};

type OutboxMention = { uid: string; pos: number; len: number };
type OutboxItem = { id: string; request_id: string; thread_id: string; thread_type: "group" | "user"; content: string; mentions?: OutboxMention[] };

export class ZaloManager {
  private accounts = new Map<string, RuntimeAccount>();
  private outboxBusy = false;
  private lastAutomaticSendAt = 0;
  private roundRobinIndex = 0;

  list() {
    return [...this.accounts.values()].map((item) => ({
      id: item.id,
      status: item.status,
      qr_ready: Boolean(item.qrImageBase64),
      qr_status: item.qrStatus,
      qr_generation: item.qrGeneration,
      user_id: item.userId ?? "",
      last_error: item.lastError ?? "",
    }));
  }

  get(accountId: string) {
    let item = this.accounts.get(accountId);
    if (!item) {
      item = {
        id: accountId,
        status: "disconnected",
        qrStatus: "idle",
        qrGeneration: 0,
        generation: 0,
        polling: false,
      };
      this.accounts.set(accountId, item);
    }
    return item;
  }

  qrStatus(accountId: string) {
    const item = this.accounts.get(accountId);
    if (!item) {
      return {
        status: "disconnected",
        qr_status: "idle",
        qr_ready: false,
        qr_generation: 0,
        last_error: "",
      };
    }
    return {
      status: item.status,
      qr_status: item.qrStatus,
      qr_ready: Boolean(item.qrImageBase64),
      qr_generation: item.qrGeneration,
      last_error: item.lastError ?? "",
    };
  }

  qrImage(accountId: string) {
    return this.accounts.get(accountId)?.qrImageBase64 ?? null;
  }

  async startLogin(accountId: string) {
    const runtime = this.get(accountId);

    if (runtime.status === "connected") {
      return { ok: true, status: "connected", qr_status: "connected" };
    }

    // A repeated click must invalidate and abort the previous QR session first.
    if (runtime.loginPromise) {
      const previousLogin = runtime.loginPromise;
      runtime.generation += 1;
      try { runtime.loginAbort?.(); } catch { /* previous session may already have expired */ }
      runtime.loginAbort = undefined;
      await previousLogin.catch(() => undefined);
    }

    const generation = ++runtime.generation;
    runtime.status = "connecting";
    runtime.qrStatus = "generating";
    runtime.qrImageBase64 = undefined;
    runtime.qrGeneration += 1;
    runtime.lastError = "";
    runtime.zaloDisplayName = "";
    await reportAccount(accountId, "connecting");

    const loginTask = (async () => {
      try {
        const zalo = new Zalo({ selfListen: false, checkUpdate: true, logging: true });

        const api = await zalo.loginQR({}, (event) => {
          // Abort a stale session as soon as zca-js exposes its event actions.
          // This also handles the short period before the first QR is generated.
          if (runtime.generation !== generation) {
            if (event.actions && "abort" in event.actions) {
              try { event.actions.abort(); } catch { /* stale session already ended */ }
            }
            return;
          }

          switch (event.type) {
            case LoginQRCallbackEventType.QRCodeGenerated:
              runtime.qrImageBase64 = event.data.image;
              runtime.qrStatus = "ready";
              runtime.lastError = "";
              runtime.loginAbort = event.actions.abort;
              console.info(`[gateway] QR generated in memory for ${accountId} (generation ${runtime.qrGeneration})`);
              break;

            case LoginQRCallbackEventType.QRCodeExpired:
              runtime.qrImageBase64 = undefined;
              runtime.qrStatus = "expired";
              runtime.lastError = "Mã QR đã hết hạn. Hãy tạo mã mới.";
              runtime.loginAbort = event.actions.abort;
              console.warn(`[gateway] QR expired for ${accountId}`);
              break;

            case LoginQRCallbackEventType.QRCodeScanned:
              runtime.qrStatus = "scanned";
              runtime.loginAbort = event.actions.abort;
              runtime.zaloDisplayName = String(event.data.display_name ?? "").trim();
              void reportAccount(accountId, "connecting", runtime.userId ?? "", "", runtime.zaloDisplayName);
              console.info(`[gateway] QR scanned by ${event.data.display_name} (${accountId})`);
              break;

            case LoginQRCallbackEventType.QRCodeDeclined:
              runtime.qrImageBase64 = undefined;
              runtime.qrStatus = "declined";
              runtime.lastError = "Yêu cầu đăng nhập QR đã bị từ chối trên điện thoại.";
              runtime.loginAbort = event.actions.abort;
              console.warn(`[gateway] QR login declined for ${accountId}`);
              break;

            case LoginQRCallbackEventType.GotLoginInfo:
              runtime.qrImageBase64 = undefined;
              runtime.qrStatus = "authenticating";
              runtime.loginAbort = undefined;
              console.info(`[gateway] Login information received for ${accountId}`);
              break;
          }
        });

        if (runtime.generation !== generation) {
          try { api.listener?.stop?.(); } catch { /* stale session cleanup */ }
          return;
        }

        runtime.api = api;
        runtime.userId = String(api.getOwnId?.() ?? "");
        runtime.status = "connected";
        runtime.qrImageBase64 = undefined;
        runtime.qrStatus = "connected";
        runtime.loginAbort = undefined;

        api.listener.on("message", (message: any) => {
          const data = message?.data ?? {};
          const rawContent = data?.content;
          const content = typeof rawContent === "string" ? rawContent : rawContent ? JSON.stringify(rawContent) : "";
          if (!message?.threadId || !content.trim()) return;
          const isGroup = message.type === ThreadType.Group;
          void reportInbound({
            account_id: accountId,
            thread_id: String(message.threadId),
            external_message_id: String(data?.msgId ?? data?.cliMsgId ?? ""),
            sender_name: String(data?.dName ?? data?.senderName ?? data?.uidFrom ?? "Zalo user"),
            sender_id: String(data?.uidFrom ?? ""),
            content,
            is_self: Boolean(message.isSelf),
            thread_type: isGroup ? "group" : "user",
          });
        });
        api.listener.start();
        await reportAccount(accountId, "connected", runtime.userId, "", runtime.zaloDisplayName ?? "");
        console.info(`[gateway] Zalo account connected: ${accountId}`);
      } catch (err) {
        if (runtime.generation !== generation) return;

        const message = (err as Error)?.message ?? "Unknown Zalo login error";
        runtime.status = "error";
        runtime.qrImageBase64 = undefined;

        // Preserve the more useful event-specific state when the QR expired or was declined.
        if (runtime.qrStatus !== "expired" && runtime.qrStatus !== "declined") {
          runtime.qrStatus = "error";
          runtime.lastError = message;
        } else if (!runtime.lastError) {
          runtime.lastError = message;
        }

        await reportAccount(accountId, "error", runtime.userId ?? "", runtime.lastError);
        console.error(`[gateway] login failed for ${accountId}:`, runtime.lastError);
      } finally {
        if (runtime.generation === generation) {
          runtime.loginPromise = undefined;
          runtime.loginAbort = undefined;
        }
      }
    })();

    runtime.loginPromise = loginTask;
    return {
      ok: true,
      status: "connecting",
      qr_status: "generating",
      qr_generation: runtime.qrGeneration,
    };
  }

  async syncGroups(accountId: string) {
    const runtime = this.accounts.get(accountId);
    if (!runtime?.api || runtime.status !== "connected") throw new Error("Account is not connected");
    const all = await runtime.api.getAllGroups();
    const ids = Object.keys(all?.gridVerMap ?? {});
    const groups: Array<{ external_id: string; name: string; member_ids: string[] }> = [];
    // Keep batches small; the library documents getGroupInfo(string | string[]).
    for (let offset = 0; offset < ids.length; offset += 40) {
      const batch = ids.slice(offset, offset + 40);
      const info = await runtime.api.getGroupInfo(batch);
      const map = info?.gridInfoMap ?? {};
      for (const id of batch) {
        const item = map[id] ?? {};
        const memberIds: string[] = Array.isArray(item.memberIds) ? item.memberIds.map((value: unknown) => String(value)) : Array.isArray(item.currentMems) ? item.currentMems.map((member: any) => String(member?.id ?? "")).filter((value: string) => Boolean(value)) : [];
        groups.push({ external_id: id, name: String(item.name ?? item.groupName ?? `Zalo group ${id}`), member_ids: [...new Set(memberIds.map((value) => value.trim()).filter((value) => Boolean(value)))] });
      }
    }
    return groups;
  }

  async lookupUserId(accountId: string, phone: string) {
    const runtime = this.accounts.get(accountId);
    if (!runtime?.api || runtime.status !== "connected") throw new Error("Account is not connected");
    const normalized = String(phone ?? "").replace(/[^0-9]/g, "");
    if (!normalized) throw new Error("A valid phone number is required");
    const profile = await runtime.api.findUser(normalized);
    return { uid: String(profile?.uid ?? profile?.userId ?? profile?.globalId ?? ""), display_name: String(profile?.display_name ?? profile?.displayName ?? "") };
  }

  async disconnect(accountId: string) {
    const runtime = this.accounts.get(accountId);
    if (!runtime) return;

    // Invalidate callbacks before aborting so the old login cannot overwrite this state.
    runtime.generation += 1;
    const pendingLogin = runtime.loginPromise;
    try { runtime.loginAbort?.(); } catch { /* login may already have completed */ }
    runtime.loginAbort = undefined;
    if (pendingLogin) await pendingLogin.catch(() => undefined);

    try { runtime.api?.listener?.stop?.(); } catch { /* best-effort local stop */ }
    runtime.api = undefined;
    runtime.status = "disconnected";
    runtime.qrStatus = "idle";
    runtime.qrImageBase64 = undefined;
    runtime.lastError = "";
    runtime.polling = false;
    runtime.loginPromise = undefined;
    await reportAccount(accountId, "disconnected");
    this.accounts.delete(accountId);
  }

  startOutboxPolling() {
    setInterval(() => { void this.pollAllAccounts(); }, config.pollMs).unref();
  }

  private async pollAllAccounts() {
    if (this.outboxBusy) return;
    if (Date.now() - this.lastAutomaticSendAt < config.minSendIntervalMs) return;
    const connected = [...this.accounts.values()].filter((item) => item.status === "connected" && item.api);
    if (!connected.length) return;

    this.outboxBusy = true;
    try {
      for (let offset = 0; offset < connected.length; offset += 1) {
        const index = (this.roundRobinIndex + offset) % connected.length;
        const runtime = connected[index];
        if (runtime.polling) continue;
        const processed = await this.processOne(runtime);
        if (processed) {
          this.roundRobinIndex = (index + 1) % connected.length;
          break;
        }
      }
    } finally {
      this.outboxBusy = false;
    }
  }

  private async processOne(runtime: RuntimeAccount): Promise<boolean> {
    runtime.polling = true;
    let currentId = "";
    try {
      const claim = await backend.get(`/internal/outbox/claim?account_id=${encodeURIComponent(runtime.id)}`);
      const item = claim.data?.item as OutboxItem | null;
      if (!item) return false;
      currentId = item.id;
      // Re-check task state immediately before sending: a task may have been completed
      // or cancelled after the claim request returned.
      const validation = await backend.post(`/internal/outbox/${item.id}/validate`);
      if (!validation.data?.allowed) {
        console.info(`[gateway] blocked outbox ${item.id}: ${validation.data?.reason ?? "task no longer eligible"}`);
        return true;
      }
      // Enforce a global minimum interval between automated sends, across all connected accounts.
      try {
        const threadType = item.thread_type === "group" ? ThreadType.Group : ThreadType.User;
        const messagePayload = item.mentions?.length
          ? { msg: item.content, mentions: item.mentions }
          : item.content;
        const response = await runtime.api.sendMessage(messagePayload, item.thread_id, threadType);
        const success = Boolean(response?.message?.msgId ?? response?.message);
        const state = success ? "sent" : "unknown";
        await backend.post(`/internal/outbox/${item.id}/result`, { state, error: success ? "" : "Zalo returned no message id; inspect the conversation before retrying." });
      } catch (err) {
        const message = (err as Error).message ?? "sendMessage failed";
        // Do not automatically retry: the network may fail after Zalo has accepted the send.
        await backend.post(`/internal/outbox/${item.id}/result`, { state: "unknown", error: message });
      } finally {
        // Start the cooldown after the send attempt finishes, not when it begins.
        this.lastAutomaticSendAt = Date.now();
      }
      return true;
    } catch (err) {
      console.error(`[gateway] outbox poll error (${runtime.id}):`, (err as Error).message);
      return Boolean(currentId);
    } finally {
      runtime.polling = false;
      if (currentId) console.info(`[gateway] processed outbox ${currentId}`);
    }
  }
}
