import assert from "node:assert/strict";
import http from "node:http";
import { once } from "node:events";
import { gateway } from "./mobile-preview.mjs";
const received = [];
const fixture = http.createServer((req, res) => {
  received.push({ url: req.url, headers: req.headers });
  res.end("ok");
});
fixture.listen(0, "127.0.0.1");
await once(fixture, "listening");
const g = gateway(fixture.address().port, fixture.address().port);
g.listen(0, "127.0.0.1");
await once(g, "listening");
const url = "http://127.0.0.1:" + g.address().port;
try {
  const headers = {
    "x-parkroute-preview": "dispatch",
    authorization: "Bearer fake",
    "x-parkroute-session": "cookie",
    cookie: "other=admin; parkroute_phone=demo",
  };
  for (const path of [
    "/api/admin/live",
    "/api/admin/live/pair",
    "/api/admin/version",
    "/api/simulation/state",
    "/docs",
    "/driver",
    "/api/driver/me",
    "/_next/image",
    "/_next/static/file.js.map",
    "/api/driver/live/me/extra",
    "/api/driver%2Flive/me",
  ]) {
    assert.equal((await fetch(url + path, { headers })).status, 404);
  }
  assert.equal((await fetch(url + "/api/driver/live/me")).status, 403);
  assert.equal(
    (
      await fetch(url + "/api/driver/live/action", {
        headers,
        method: "POST",
        body: "x".repeat(8193),
      })
    ).status,
    413,
  );
  assert.equal(received.length, 0);
  assert.equal((await fetch(url + "/", { headers })).status, 200);
  assert.equal(received[0].url, "/driver/live");
  assert(!received[0].headers.cookie);
  assert.equal(
    (await fetch(url + "/api/driver/live/me?since=3", { headers })).status,
    200,
  );
  assert.equal(received[1].url, "/api/driver/live/me?since=3");
  assert.equal(received[1].headers.cookie, "parkroute_phone=demo");
  assert.equal(received[1].headers["x-forwarded-proto"], "https");
  assert(
    received.every(
      (x) => !x.headers.authorization && !x.headers["x-parkroute-preview"],
    ),
  );
  console.log("Driver-only gateway checks passed");
} finally {
  g.close();
  fixture.close();
}
