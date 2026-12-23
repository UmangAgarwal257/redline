import "server-only";

import { env } from "./env";

const API = "https://api.github.com";

export type GitHubAccount = { login: string; type: "User" | "Organization"; avatar_url: string };
export type Installation = { id: number; account: GitHubAccount; repository_selection: "all" | "selected" };

export class GitHubError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function call<T>(token: string, path: string): Promise<T> {
  const resp = await fetch(`${API}${path}`, {
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
    },
    cache: "no-store",
  });
  if (!resp.ok) throw new GitHubError(`GitHub ${path} returned ${resp.status}`, resp.status);
  return resp.json() as Promise<T>;
}

export function authorizeUrl(state: string): string {
  const params = new URLSearchParams({
    client_id: env.githubClientId(),
    redirect_uri: `${env.appUrl()}/auth/callback`,
    state,
  });
  return `https://github.com/login/oauth/authorize?${params}`;
}

/** Swap the code GitHub sent back for a user token (expires after 8 hours for GitHub Apps). */
export async function exchangeCode(code: string): Promise<{ token: string; expiresIn: number }> {
  const resp = await fetch("https://github.com/login/oauth/access_token", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({
      client_id: env.githubClientId(),
      client_secret: env.githubClientSecret(),
      code,
      redirect_uri: `${env.appUrl()}/auth/callback`,
    }),
    cache: "no-store",
  });
  const data = (await resp.json()) as { access_token?: string; expires_in?: number; error_description?: string };
  if (!data.access_token) throw new GitHubError(data.error_description ?? "GitHub sign-in failed", resp.status);
  return { token: data.access_token, expiresIn: data.expires_in ?? 8 * 60 * 60 };
}

export function getUser(token: string) {
  return call<{ id: number; login: string; avatar_url: string }>(token, "/user");
}

/** Accounts where this person can see Redline: GitHub only lists installations they have access to. */
export async function listInstallations(token: string): Promise<Installation[]> {
  const data = await call<{ installations: Installation[] }>(token, "/user/installations?per_page=100");
  return data.installations;
}

/** Full names of the repositories in this installation that this person can access. */
export async function listAccessibleRepos(token: string, installationId: number): Promise<string[]> {
  const names: string[] = [];
  for (let page = 1; page <= 10; page++) {
    const data = await call<{ repositories: { full_name: string }[] }>(
      token,
      `/user/installations/${installationId}/repositories?per_page=100&page=${page}`,
    );
    names.push(...data.repositories.map((r) => r.full_name));
    if (data.repositories.length < 100) break;
  }
  return names;
}

/**
 * Who may change an account's AI key: the owner of a personal account, or an admin of an organization.
 * Fails closed: if GitHub won't tell us the person's org role, they can't change it.
 */
export async function canManage(token: string, login: string, account: GitHubAccount): Promise<boolean> {
  if (account.type === "User") return account.login.toLowerCase() === login.toLowerCase();
  try {
    const m = await call<{ role: string; state: string }>(token, `/user/memberships/orgs/${account.login}`);
    return m.role === "admin" && m.state === "active";
  } catch {
    return false;
  }
}
