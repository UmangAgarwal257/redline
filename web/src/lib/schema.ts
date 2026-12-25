/**
 * The tables the Python worker creates (agent/src/redline/db.py). The worker owns the schema;
 * the dashboard reads reviews and feedback and writes only `installations`.
 */
import { bigint, bigserial, boolean, doublePrecision, integer, jsonb, pgTable, text, timestamp } from "drizzle-orm/pg-core";

export const jobs = pgTable("jobs", {
  id: bigserial("id", { mode: "number" }).primaryKey(),
  installationId: bigint("installation_id", { mode: "number" }).notNull(),
  repo: text("repo").notNull(),
  prNumber: integer("pr_number").notNull(),
  kind: text("kind").notNull(),
  status: text("status").notNull(),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull(),
});

export const reviews = pgTable("reviews", {
  id: bigserial("id", { mode: "number" }).primaryKey(),
  jobId: bigint("job_id", { mode: "number" }).notNull(),
  repo: text("repo").notNull(),
  prNumber: integer("pr_number").notNull(),
  headSha: text("head_sha").notNull(),
  model: text("model").notNull(),
  comments: jsonb("comments").notNull(),
  calls: integer("calls").notNull(),
  costUsd: doublePrecision("cost_usd").notNull(),
  latencyS: doublePrecision("latency_s").notNull(),
  tool: text("tool").notNull(),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull(),
});

/** What every job's model calls cost: descriptions, reviews, /ask, /test and the rest. */
export const modelUsage = pgTable("model_usage", {
  id: bigserial("id", { mode: "number" }).primaryKey(),
  jobId: bigint("job_id", { mode: "number" }).notNull(),
  installationId: bigint("installation_id", { mode: "number" }).notNull(),
  repo: text("repo").notNull(),
  prNumber: integer("pr_number").notNull(),
  what: text("what").notNull(),
  model: text("model").notNull(),
  calls: integer("calls").notNull(),
  costUsd: doublePrecision("cost_usd").notNull(),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull(),
});

export const installations = pgTable("installations", {
  installationId: bigint("installation_id", { mode: "number" }).primaryKey(),
  account: text("account").notNull(),
  model: text("model"),
  apiKeyEncrypted: text("api_key_encrypted"),
  /** Most to spend per calendar month (UTC); null for no limit. The worker enforces it. */
  monthlyLimitUsd: doublePrecision("monthly_limit_usd"),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
});

export const commentFeedback = pgTable("comment_feedback", {
  githubCommentId: bigint("github_comment_id", { mode: "number" }).primaryKey(),
  installationId: bigint("installation_id", { mode: "number" }).notNull(),
  repo: text("repo").notNull(),
  prNumber: integer("pr_number").notNull(),
  model: text("model"),
  kind: text("kind").notNull(),
  thumbsUp: integer("thumbs_up").notNull(),
  thumbsDown: integer("thumbs_down").notNull(),
  hasSuggestion: boolean("has_suggestion").notNull(),
  suggestionApplied: boolean("suggestion_applied"),
});
