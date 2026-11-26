import { ensureFixtures } from "./fixtures";
/** The capture is made once (or reused from the cache) and shared read-only with every worker. */
export default async function setup() { process.env.TR_P18_BROWSER_FIXTURE = ensureFixtures(); }
