// Minimal type for the one Node API the design-token tests use (Vitest runs on Node).
// Avoids adding @types/node as a dependency for a single test helper.
declare module "node:fs" {
  export function readFileSync(path: URL | string, encoding: "utf8"): string;
}
