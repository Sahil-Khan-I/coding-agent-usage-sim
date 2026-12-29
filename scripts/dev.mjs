#!/usr/bin/env node
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const WEB_DIR = path.join(ROOT, "apps", "web");

const args = new Set(process.argv.slice(2));
const shouldOpen = args.has("--open");
const isProd = args.has("--prod");
const noWatcher = args.has("--no-watcher");

function findPython() {
  const candidates = [
    path.join(ROOT, ".venv", "bin", "python"),
    path.join(ROOT, ".venv", "Scripts", "python.exe"),
    "python3",
    "python",
  ];
  for (const c of candidates) {
    if (c.includes(path.sep) ? fs.existsSync(c) : spawnSync(c, ["-V"], { stdio: "ignore" }).status === 0) {
      return c;
    }
  }
  return null;
}

function checkPortFree(port, host = "127.0.0.1") {
  const canBind = (bindHost) =>
    new Promise((resolve) => {
      const srv = net.createServer();
      srv.once("error", () => resolve(false));
      srv.once("listening", () => {
        srv.close(() => resolve(true));
      });
      srv.listen(port, bindHost);
    });
  return canBind(host).then((ok) => (ok ? canBind("::") : false));
}

async function findFreePort(preferred, attempts = 25) {
  for (let i = 0; i < attempts; i++) {
    const p = preferred + i;
    if (await checkPortFree(p)) return p;
  }
  throw new Error(`Could not find a free port starting at ${preferred}`);
}

function httpGetJson(url, timeoutMs = 1500) {
  return new Promise((resolve, reject) => {
    const req = http.get(url, { timeout: timeoutMs }, (res) => {
      let body = "";
      res.on("data", (chunk) => { body += chunk; });
      res.on("end", () => {
        if (res.statusCode && res.statusCode >= 200 && res.statusCode < 300) {
          try {
            resolve(JSON.parse(body));
          } catch {
            resolve(body);
          }
        } else {
          reject(new Error(`HTTP ${res.statusCode}`));
        }
      });
    });
    req.on("timeout", () => { req.destroy(); reject(new Error("timeout")); });
    req.on("error", reject);
  });
}

async function waitForHealth(apiPort, timeoutMs = 20000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const data = await httpGetJson(`http://127.0.0.1:${apiPort}/api/health`);
      if (data && (data.status === "ok" || data.ok === true)) return data;
    } catch {
      // retry
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`Backend failed to become healthy on http://127.0.0.1:${apiPort}/api/health within ${timeoutMs}ms`);
}

function openBrowser(url) {
  const cmd = process.platform === "darwin" ? "open" : process.platform === "win32" ? "cmd" : "xdg-open";
  const cmdArgs = process.platform === "win32" ? ["/c", "start", "", url] : [url];
  spawn(cmd, cmdArgs, { stdio: "ignore", detached: true }).unref();
}

async function main() {
  const py = findPython();
  if (!py) {
    console.error("AgentScope error: Python environment not found. Run ./scripts/bootstrap.sh first.");
    process.exit(1);
  }

  const nextBin = path.join(
    WEB_DIR,
    "node_modules",
    ".bin",
    process.platform === "win32" ? "next.cmd" : "next"
  );
  if (!fs.existsSync(nextBin)) {
    console.error("AgentScope error: Frontend dependencies not installed. Run ./scripts/bootstrap.sh first.");
    process.exit(1);
  }

  const preferredApi = Number(process.env.AGENTSCOPE_API_PORT || 4318);
  const preferredWeb = Number(process.env.AGENTSCOPE_WEB_PORT || 3000);

  let reuseApi = false;
  let apiPort = preferredApi;

  const apiFree = await checkPortFree(preferredApi);
  if (!apiFree) {
    try {
      const existing = await httpGetJson(`http://127.0.0.1:${preferredApi}/api/health`);
      if (existing && (existing.status === "ok" || existing.ok === true)) {
        reuseApi = true;
        console.log(`Reusing existing AgentScope engine at http://127.0.0.1:${apiPort}`);
      } else {
        apiPort = await findFreePort(preferredApi + 1);
      }
    } catch {
      apiPort = await findFreePort(preferredApi + 1);
      console.log(`Port ${preferredApi} is busy; using API port ${apiPort}.`);
    }
  }

  const webPort = (await checkPortFree(preferredWeb)) ? preferredWeb : await findFreePort(3100);
  if (webPort !== preferredWeb) {
    console.log(`Port ${preferredWeb} is busy; using Web port ${webPort}.`);
  }

  const children = [];
  let shuttingDown = false;

  const shutdown = (signal = "SIGTERM") => {
    if (shuttingDown) return;
    shuttingDown = true;
    console.log(`\nShutting down AgentScope (${signal})...`);
    for (const child of children) {
      if (child && !child.killed) {
        try {
          if (process.platform !== "win32" && child.pid) {
            process.kill(-child.pid, "SIGTERM");
          } else {
            child.kill("SIGTERM");
          }
        } catch {
          // already exited
        }
      }
    }
    setTimeout(() => {
      for (const child of children) {
        if (child && !child.killed) {
          try {
            if (process.platform !== "win32" && child.pid) {
              process.kill(-child.pid, "SIGKILL");
            } else {
              child.kill("SIGKILL");
            }
          } catch {
            // ignore
          }
        }
      }
      process.exit(0);
    }, 1500).unref();
  };

  process.on("SIGINT", () => shutdown("SIGINT"));
  process.on("SIGTERM", () => shutdown("SIGTERM"));

  if (!reuseApi) {
    const apiArgs = ["-m", "scanner.cli.main", "serve", "--host", "127.0.0.1", "--port", String(apiPort)];
    if (noWatcher) apiArgs.push("--no-watcher");
    console.log(`Starting AgentScope engine on http://127.0.0.1:${apiPort}...`);
    const apiProc = spawn(py, apiArgs, {
      cwd: ROOT,
      detached: process.platform !== "win32",
      stdio: ["ignore", "pipe", "pipe"],
      env: { ...process.env, PYTHONUNBUFFERED: "1" },
    });
    children.push(apiProc);
    let apiErrTail = "";
    apiProc.stdout.on("data", (d) => {
      const s = d.toString().trim();
      if (s && !s.includes("GET /api/health")) console.log(`[api] ${s}`);
    });
    apiProc.stderr.on("data", (d) => {
      const s = d.toString();
      apiErrTail = (apiErrTail + s).slice(-1500);
      const t = s.trim();
      if (t) console.error(`[api] ${t}`);
    });
    apiProc.on("exit", (code) => {
      if (!shuttingDown && code !== 0) {
        console.error(`[api] exited unexpectedly with code ${code}\n${apiErrTail}`);
        shutdown("API_EXIT");
      }
    });
    await waitForHealth(apiPort);
    console.log("Engine healthy.");
  }

  const webCmdArgs = [isProd ? "start" : "dev", "--hostname", "127.0.0.1", "--port", String(webPort)];
  console.log(`Starting AgentScope web app (${isProd ? "production" : "dev"}) on http://127.0.0.1:${webPort}...`);
  const webProc = spawn(nextBin, webCmdArgs, {
    cwd: WEB_DIR,
    detached: process.platform !== "win32",
    stdio: ["ignore", "pipe", "pipe"],
    env: {
      ...process.env,
      AGENTSCOPE_API_URL: `http://127.0.0.1:${apiPort}`,
      NEXT_TELEMETRY_DISABLED: "1",
    },
  });
  children.push(webProc);

  let printedBanner = false;
  const webUrl = `http://127.0.0.1:${webPort}`;
  webProc.stdout.on("data", (d) => {
    const text = d.toString();
    process.stdout.write(text);
    if (!printedBanner && /Ready in/i.test(text)) {
      printedBanner = true;
      console.log("\n========================================");
      console.log(`  AgentScope is ready: ${webUrl}`);
      console.log(`  Local API engine:    http://127.0.0.1:${apiPort}`);
      console.log("  Press Ctrl+C to stop both processes.");
      console.log("========================================\n");
      if (shouldOpen) openBrowser(webUrl);
    }
  });
  webProc.stderr.on("data", (d) => process.stderr.write(d));
  webProc.on("exit", (code) => {
    if (!shuttingDown) {
      if (code !== 0) console.error(`[web] exited with code ${code}`);
      shutdown("WEB_EXIT");
    }
  });
}

main().catch((err) => {
  console.error("AgentScope startup failed:", err.message || err);
  process.exit(1);
});
