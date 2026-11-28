// Test data: the contract fixture (read from the repository's contract folder, the single source of
// truth) and a second synthetic run covering the schema cases the fixture does not exercise.
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import type { Run } from "../types";

const here = dirname(fileURLToPath(import.meta.url));

export const fixtureText = readFileSync(resolve(here, "../../../contract/fixture.json"), "utf8");
export const publicRunText = readFileSync(resolve(here, "../../public/run.json"), "utf8");

export function loadFixture(): Run {
  return JSON.parse(fixtureText) as Run;
}

export function loadEdgeRun(): Run {
  return JSON.parse(readFileSync(resolve(here, "edge-run.json"), "utf8")) as Run;
}
