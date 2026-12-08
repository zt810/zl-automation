import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const target = path.resolve(here, "../node_modules/zca-js/dist/apis/loginQR.js");

if (!fs.existsSync(target)) {
  console.warn("[zl-auto] zca-js QR retry patch skipped: package file not found.");
  process.exit(0);
}

let source = fs.readFileSync(target, "utf8");
const originalCatch = `.catch((e) => {
        if (!signal.aborted)
            logger(ctx).error(e);
    });`;

if (source.includes("zl-auto QR polling retry")) {
  console.info("[zl-auto] zca-js QR polling retry patch already applied.");
  process.exit(0);
}

if (source.split(originalCatch).length - 1 !== 2) {
  throw new Error("[zl-auto] zca-js 2.4.0 loginQR source changed; refusing to apply an unsafe patch.");
}

const scanCatch = `.catch(async (error) => {
        if (signal.aborted)
            return;
        logger(ctx).error("[zl-auto QR polling retry] waiting-scan request failed:", error);
        await new Promise((resolve) => setTimeout(resolve, 800));
        if (!signal.aborted)
            return waitingScan(ctx, version, code, signal);
    });`;

const confirmCatch = `.catch(async (error) => {
        if (signal.aborted)
            return;
        logger(ctx).error("[zl-auto QR polling retry] waiting-confirm request failed:", error);
        await new Promise((resolve) => setTimeout(resolve, 800));
        if (!signal.aborted)
            return waitingConfirm(ctx, version, code, signal);
    });`;

source = source.replace(originalCatch, scanCatch);
source = source.replace(originalCatch, confirmCatch);
fs.writeFileSync(target, source, "utf8");
console.info("[zl-auto] Applied transient-network retry patch to zca-js QR polling.");
