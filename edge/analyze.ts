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
  const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
  for await (const line of input) {
    const { id, url } = JSON.parse(line) as { id: number; url: string };
    const result = await analyze(url);
    process.stdout.write(JSON.stringify({ id, result }) + "\n");
  }
}

void run();
