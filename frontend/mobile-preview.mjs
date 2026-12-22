// Only the allowlisted gateway is exposed to Cloudflare. The dashboard stays on loopback.
import http from "node:http";
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { writeFileSync, rmSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const routes = new Set([
  "POST /api/driver/live/pair",
  "GET /api/driver/live/me",
  "POST /api/driver/live/action",
  "POST /api/driver/location",
  "DELETE /api/driver/location",
]);
export function gateway(frontend = 3378, backend = 8378) {
  return http.createServer(async (req, res) => {
    const fail = (status) => {
      res.writeHead(status, { "cache-control": "no-store" });
      res.end();
    };
    const [path, query] = req.url.split("?", 2);
    if (req.method === "GET" && path === "/") {
      res.writeHead(302, { location: "/driver/live" });
      res.end();
      return;
    }
    const isAPI = routes.has(req.method + " " + path);
    const asset =
      /^\/_next\/static\/[a-zA-Z0-9_.%/\[\]-]+$/.test(path) &&
      !path.includes("..") &&
      !/%(?!5[BbDd])/i.test(path) &&
      !path.endsWith(".map");
    if (
      !isAPI &&
      !(
        req.method === "GET" &&
        (path === "/driver/live" || path === "/icon.svg" || asset)
      )
    )
      return fail(404);
    const since =
      path === "/api/driver/live/me" && /^since=-?\d+$/.test(query || "")
        ? "?" + query
        : "";
    const headers = {};
    let data;
    if (isAPI) {
      if (req.headers["x-parkroute-session"] !== "cookie") return fail(403);
      headers["x-parkroute-session"] = "cookie";
      headers["x-forwarded-proto"] = "https";
      const cookie = req.headers.cookie?.match(
        /(?:^|;\s*)(parkroute_phone=[a-zA-Z0-9_-]+)/,
      );
      if (cookie) headers.cookie = cookie[1];
      if (req.method === "POST") {
        let length = 0;
        const chunks = [];
        try {
          for await (const part of req) {
            length += part.length;
            if (length > 8192) return fail(413);
            chunks.push(part);
          }
        } catch {
          return fail(400);
        }
        data = Buffer.concat(chunks);
        headers["content-type"] = "application/json";
        headers["content-length"] = data.length;
      }
    }
    const upstream = http.request(
      {
        hostname: "127.0.0.1",
        port: isAPI ? backend : frontend,
        method: req.method,
        path: path + since,
        headers,
        timeout: 45000,
      },
      (reply) => {
        const out = {
          "x-content-type-options": "nosniff",
          "referrer-policy": "strict-origin-when-cross-origin",
          "x-frame-options": "DENY",
          "cache-control": asset ? "public, max-age=3600" : "private, no-store",
        };
        if (reply.headers["content-type"])
          out["content-type"] = reply.headers["content-type"];
        if (isAPI && reply.headers["set-cookie"])
          out["set-cookie"] = reply.headers["set-cookie"];
        res.writeHead(reply.statusCode, out);
        reply.pipe(res);
      },
    );
    upstream.on("timeout", () => upstream.destroy());
    upstream.on("error", () => {
      if (!res.headersSent) fail(502);
      else res.destroy();
    });
    upstream.end(data);
  });
}

function launch() {
  const file = resolve("..", "mobile-origin.txt");
  rmSync(file, { force: true });
  const next = spawn(
    process.execPath,
    [
      "node_modules/next/dist/bin/next",
      "start",
      "-H",
      "127.0.0.1",
      "-p",
      "3378",
    ],
    { stdio: "inherit", windowsHide: true },
  );
  const proxy = gateway();
  let tunnel,
    stopping = false;
  function close(code = 0) {
    if (stopping) return;
    stopping = true;
    rmSync(file, { force: true });
    proxy.close();
    proxy.closeAllConnections();
    tunnel?.kill();
    next.kill();
    process.exitCode = code;
  }
  for (const sig of ["SIGINT", "SIGTERM"]) process.on(sig, () => close());
  next.on("exit", (code) => close(code ?? 1));
  proxy.on("error", () => {
    console.error("Driver gateway unavailable on port 8382");
    close(1);
  });
  let attempts = 0;
  proxy.listen(8382, "127.0.0.1", startTunnel);
  function startTunnel() {
    attempts++;
    const bin = resolve("..", "..", "cloudflared.exe");
    tunnel = spawn(
      bin,
      [
        "tunnel",
        "--no-autoupdate",
        "--protocol",
        "http2",
        "--url",
        "http://127.0.0.1:8382",
      ],
      {
        stdio: ["ignore", "ignore", "pipe"],
        windowsHide: true,
        env: {
          SystemRoot: process.env.SystemRoot,
          USERPROFILE: process.env.USERPROFILE,
          TEMP: process.env.TEMP,
          PATH: process.env.PATH,
        },
      },
    );
    let origin,
      checking = false;
    const child = tunnel;
    async function verify() {
      checking = true;
      for (const delay of [2000, 5000, 10000, 15000, 30000, 30000, 30000]) {
        await new Promise((resolve) => setTimeout(resolve, delay).unref());
        if (stopping || child !== tunnel || child.exitCode !== null) return;
        try {
          const response = await fetch(origin + "/driver/live", {
            redirect: "error",
            signal: AbortSignal.timeout(8000),
          });
          if (
            response.ok &&
            (await response.text()).includes("Connect to Dispatch")
          ) {
            if (stopping || child !== tunnel || child.exitCode !== null) return;
            writeFileSync(file, origin);
            console.log("Driver HTTPS link", origin + "/driver/live");
            return;
          }
          console.warn("Driver link returned", response.status);
        } catch (error) {
          console.warn("Checking driver link", error.cause?.code || error.name);
        }
      }
      if (!stopping && child === tunnel) child.kill();
    }
    createInterface({ input: tunnel.stderr }).on("line", (line) => {
      const url = line.match(/https:\/\/[a-z0-9-]+\.trycloudflare\.com\b/)?.[0];
      if (url) origin = url;
      if (
        origin &&
        line.includes("Registered tunnel connection") &&
        !stopping
      ) {
        if (!checking) void verify();
      }
      if (/ERR |error starting|failed to request/i.test(line))
        console.error(line.replace(/https?:\/\/\S+/g, "[url]").slice(0, 200));
    });
    tunnel.on("error", () => {
      console.error("Could not start cloudflared");
      close(1);
    });
    tunnel.on("exit", () => {
      if (!stopping) {
        rmSync(file, { force: true });
        if (attempts < 2)
          setTimeout(() => {
            if (!stopping) startTunnel();
          }, 2500);
        else
          console.error("Tunnel stopped. Local dashboard remains available.");
      }
    });
  }
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href)
  launch();
