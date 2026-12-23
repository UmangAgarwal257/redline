import "server-only";

import { drizzle } from "drizzle-orm/node-postgres";
import { Pool } from "pg";

import { env } from "./env";
import * as schema from "./schema";

// One pool per server process, kept across hot reloads in development.
const globalForDb = globalThis as unknown as { redlinePool?: Pool };

export function db() {
  globalForDb.redlinePool ??= new Pool({ connectionString: env.databaseUrl(), max: 5 });
  return drizzle(globalForDb.redlinePool, { schema });
}
