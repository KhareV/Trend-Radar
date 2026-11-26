/** Import only from server code. Explicit static Node imports survive RSC bundling. */
import { readFile, realpath } from "node:fs/promises";
import { resolve, sep } from "node:path";
import type { SnapshotTransport } from "./contracts";

export function privateSnapshotTransport(root: string): SnapshotTransport {
  return async relative => {
    const base = await realpath(root);
    const candidate = await realpath(resolve(base, relative));
    if (!candidate.startsWith(`${base}${sep}`)) throw new Error("Snapshot path outside private root");
    return readFile(candidate, "utf8");
  };
}
