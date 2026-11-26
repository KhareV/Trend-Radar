import { ensureFixtures } from "./fixtures";
/** The capture is made once (or reused from the cache) and shared read-only with the tests. */
export default async function setup() { process.env.TR_P19_BROWSER_FIXTURE = ensureFixtures(); }
