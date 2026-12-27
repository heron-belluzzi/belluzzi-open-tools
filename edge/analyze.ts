import { analyzeSite } from "../src/lib/site-check/analyzer";
import { toSiteCheckError } from "../src/lib/site-check/errors";

async function run() {
  let input = "";
  for await (const chunk of process.stdin) input += chunk;
  try {
    return await analyzeSite(JSON.parse(input));
  } catch (error) {
    return { error: { code: toSiteCheckError(error).code } };
  }
}

run().then(result => process.stdout.write(JSON.stringify(result), () => process.exit(0)));
