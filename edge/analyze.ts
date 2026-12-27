import { analyzeSite } from "../src/lib/site-check/analyzer";
import { toSiteCheckError } from "../src/lib/site-check/errors";

import { createInterface } from "node:readline";

async function analyze(line: string) {
  try {
    return await analyzeSite(JSON.parse(line));
  } catch (error) {
    return { error: { code: toSiteCheckError(error).code } };
  }
}

async function run() {
  const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
  for await (const line of input) {
    const result = await analyze(line);
    process.stdout.write(JSON.stringify(result) + "\n");
  }
}

void run();
