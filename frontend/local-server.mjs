/** P20 local-only listener: socket identity is checked before Next/proxy. */
import { createServer } from "node:http";
import { randomBytes } from "node:crypto";
import next from "next";
import { canonicalLegacyDataUrl } from "./local-path.mjs";

// Next's rewrite proxy logs its destination even with logging:false. Runtime
// errors/warnings must never serialize request URLs, queries or exception data.
// Before the listener is up there is no request data to protect, so startup failures (e.g. another dev server holding the lock) are shown, redacted of URLs/paths;
// once listening, everything is suppressed again.
let listening = false;
const redact = value => (value instanceof Error ? `${value.name}: ${value.message}` : typeof value === "string" ? value : "").replace(/\b[a-z]+:\/\/\S+/gi, "<url>").replace(/(?:\/[\w.@%+~-]+){2,}/g, "<path>").slice(0, 300);
const safeDiagnostic = (...parts) => process.stderr.write(listening ? "Local frontend diagnostic: request details suppressed.\n" : `Local frontend startup diagnostic: ${parts.map(redact).filter(Boolean).join(" ") || "(no message)"}\n`);
console.error = safeDiagnostic;
console.warn = safeDiagnostic;

const args = process.argv.slice(2);
const dev = args.shift() === "dev";
let port = Number(process.env.PORT || 3000);
while (args.length) {
  const name = args.shift();
  const value = args.shift();
  if (name === "--port" || name === "-p") port = Number(value);
  else if ((name === "--hostname" || name === "-H") && value === "127.0.0.1") continue;
  else throw new Error("P20_LOCAL_LISTENER_ARGUMENT_REFUSED");
}
if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error("P20_INVALID_LOCAL_PORT");
process.env.TR_OPS_LISTENER_PROOF = randomBytes(32).toString("hex");
const proof = process.env.TR_OPS_LISTENER_PROOF;
const local = socket => ["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(socket.remoteAddress);
// DNS-rebinding guard: a web page on another site can make the browser send requests to 127.0.0.1 under ITS OWN host name. The socket is loopback, so the peer
// check above cannot see it; the Host header can. Only this listener's own loopback authority is served (pages, static files and the API proxy alike).
const hostAllowed = host => typeof host === "string" && new RegExp(`^(?:127\\.0\\.0\\.1|localhost|\\[::1\\])(?::${port})?$`, "i").test(host);
const authorize = (req, socket) => {
  delete req.headers["x-tr-local-listener-proof"];
  if (!local(socket) || !hostAllowed(req.headers.host)) return false;
  req.headers["x-tr-local-listener-proof"] = proof;
  return true;
};
const app = next({ dev, hostname: "127.0.0.1", port });
await app.prepare();
const handle = app.getRequestHandler();
const server = createServer((req, res) => {
  if (!authorize(req, req.socket)) { res.writeHead(403); res.end(); return; }
  const canonical = canonicalLegacyDataUrl(req.url);
  if (canonical) req.url = canonical;
  handle(req, res).catch(() => { if (!res.headersSent) res.writeHead(503); res.end(); });
});
server.headersTimeout = 10_000;
server.requestTimeout = 15_000;
server.on("upgrade", (req, socket, head) => {
  if (!authorize(req, socket)) { socket.destroy(); return; }
  const canonical = canonicalLegacyDataUrl(req.url);
  if (canonical) req.url = canonical;
  app.getUpgradeHandler()(req, socket, head);
});
server.listen(port, "127.0.0.1", () => { listening = true; console.log(`Local fixture server http://127.0.0.1:${port}`); });
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => {
  server.close();
  app.close().finally(() => process.exit(0));
  setTimeout(() => process.exit(0), 5000).unref();
});
