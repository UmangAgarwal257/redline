import "server-only";

/** Server settings, read when used so a missing one fails the request that needs it, not the build. */
function required(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`Set ${name} in web/.env.local (see web/.env.example).`);
  return value;
}

export const env = {
  /**
   * The dashboard's own address, for GitHub's sign-in redirect and secure cookies.
   * APP_URL wins when set (and not empty). On Vercel it's otherwise the production address
   * Vercel provides (its shortest custom domain, or the vercel.app one); locally, localhost.
   */
  appUrl: () => {
    const vercel = process.env.VERCEL_PROJECT_PRODUCTION_URL;
    return (process.env.APP_URL || (vercel ? `https://${vercel}` : "") || "http://localhost:3000").replace(/\/$/, "");
  },
  githubAppSlug: () => required("GITHUB_APP_SLUG"),
  githubClientId: () => required("GITHUB_CLIENT_ID"),
  githubClientSecret: () => required("GITHUB_CLIENT_SECRET"),
  sessionSecret: () => required("SESSION_SECRET"),
  databaseUrl: () => required("DATABASE_URL"),
  // Same secret as the worker's, so both can read the keys people store.
  redlineSecretKey: () => required("REDLINE_SECRET_KEY"),
};

/** The public install link. Safe to show without signing in. */
export function installUrl(): string | null {
  const slug = process.env.GITHUB_APP_SLUG;
  return slug ? `https://github.com/apps/${slug}/installations/new` : null;
}
