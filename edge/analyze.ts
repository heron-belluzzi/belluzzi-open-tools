import { analyzeSite } from "../src/lib/site-check/analyzer";
import { toSiteCheckError } from "../src/lib/site-check/errors";

import { createInterface } from "node:readline";

async function analyze(url: string) {
  try {
    return await analyzeSite(url);
  } catch (error) {
    return { error: { code: toSiteCheckError(error).code } };
  }
}

async function run() {
  if (process.argv[2] === "--prepare") {
    // Exercise the real parser before admission, without DNS, sockets or customer data.
    await analyzeSite("https://warmup.invalid/", async (url) => ({
      url: url.href,
      status: url.pathname === "/" ? 200 : 404,
      headers: { "content-type": "text/html" },
      body: Buffer.from("<html><title>Ready</title></html>"),
      durationMs: 0,
      redirects: [],
      tls: { enabled: true, authorized: true },
    }));
    process.stdout.write("ready\n");
  }
  const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
  for await (const line of input) {
    const { id, url } = JSON.parse(line) as { id: number; url: string };
    const result = await analyze(url);
    process.stdout.write(JSON.stringify({ id, result }) + "\n");
  }
}

void run();
