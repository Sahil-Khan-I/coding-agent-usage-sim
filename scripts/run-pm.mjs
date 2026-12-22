#!/usr/bin/env node
import { spawnSync } from "node:child_process";

const forwardArgs = process.argv.slice(2);
const hasGlobalPnpm = spawnSync("pnpm", ["--version"], { stdio: "ignore", shell: process.platform === "win32" }).status === 0;
const cmd = hasGlobalPnpm ? "pnpm" : "corepack";
const args = hasGlobalPnpm ? forwardArgs : ["pnpm", ...forwardArgs];

const res = spawnSync(cmd, args, {
  stdio: "inherit",
  shell: process.platform === "win32",
});
process.exit(res.status ?? 1);
