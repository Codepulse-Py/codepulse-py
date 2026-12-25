// The connection to Supabase. What each person may read or do is decided there, not here
// (supabase/migrations).

import { createClient } from "@supabase/supabase-js";
import type { Candidate, Detection } from "./python.ts";

// Both are public by design: the key only opens what the database's rules allow.
// scripts/platform.sh writes them to .env.local for the Supabase on this computer.
const URL_ = import.meta.env.VITE_SUPABASE_URL;
const KEY = import.meta.env.VITE_SUPABASE_KEY;
if (!URL_ || !KEY) throw new Error("Set VITE_SUPABASE_URL and VITE_SUPABASE_KEY (docs/platform.md)");
export const FUNCTIONS = `${URL_}/functions/v1`;

export const supabase = createClient(URL_, KEY, { auth: { flowType: "pkce" } });

export type Role = "student" | "instructor" | "admin";
export interface Profile {
  id: string;
  full_name: string;
  role: Role;
  wants_instructor: boolean;
  institution: string;
  about: string;
  created_at: string;
}
export interface Course {
  id: string;
  owner: string;
  name: string;
  description: string;
  join_code: string;
  archived: boolean;
}
export interface Assignment {
  id: string;
  course_id: string;
  title: string;
  instructions: string;
  starter_code: string;
  due_at: string | null;
  published: boolean;
}
export interface Progress {
  label: string;
  detections: number;
  sessions: number;
  last_seen: string;
  level: number; // 0: nothing open
  hints: number;
  since: string | null;
}

// Codes of the database functions and of Supabase, in words.
const WORDS: Record<string, string> = {
  no_such_course: "There is no open course with this code. Check it with your instructor.",
  own_course: "This is your own course.",
  not_open: "This assignment is not open any more.",
  own_role: "You cannot change your own role.",
  in_use: "This model is in use. Activate another one first.",
  unauthorized: "You do not have access to this.",
  invalid_credentials: "The e-mail address or the password is not correct.",
  email_not_confirmed: "Confirm your e-mail address first. Look for our message in your inbox.",
  user_already_exists: "There is already an account with this e-mail address.",
  weak_password: "This password is too weak. Use at least 8 characters.",
  same_password: "The new password must be different from the old one.",
  over_email_send_rate_limit: "Too many e-mails were sent. Try again in an hour.",
  over_request_rate_limit: "Too many attempts. Try again in a few minutes.",
  email_address_not_authorized: "The server cannot send e-mail to this address yet.",
  "23503": "Students have already worked on this, so it cannot be deleted. You can hide it instead.",
  "23505": "This name is already used.",
  "23514": "One of the fields has a value that is not allowed.",
};

export class ApiError extends Error {
  readonly code: string;
  constructor(code: string, message?: string) {
    super(WORDS[code] ?? message ?? "Something went wrong. Try again.");
    this.code = code;
  }
}

interface Failure {
  message: string;
  code?: string;
  status?: number;
}

/** The data of an answer, or an ApiError whose message can be shown. */
export function good<R extends { data: unknown; error: Failure | null }>(answer: R): NonNullable<R["data"]> {
  const { data, error } = answer;
  if (!error) return data as NonNullable<R["data"]>;
  if (/fetch|network/i.test(error.message) && !error.code)
    throw new ApiError("offline", "The server cannot be reached. Check your connection.");
  // P0001: refused by one of our functions; the message is its code.
  throw new ApiError(error.code === "P0001" ? error.message : (error.code ?? ""));
}

export async function call<T>(name: string, args: object = {}): Promise<T> {
  return good(await supabase.rpc(name, args)) as T;
}

async function gateway<T>(body: object): Promise<T> {
  const token = (await supabase.auth.getSession()).data.session?.access_token;
  let r: Response;
  try {
    r = await fetch(`${FUNCTIONS}/gateway`, {
      method: "POST",
      headers: { "Content-Type": "application/json", apikey: KEY, Authorization: `Bearer ${token}` },
      body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError("offline", "The server cannot be reached.");
  }
  const answer = await r.json().catch(() => ({ error: "server_error" }));
  if (!r.ok) throw new ApiError(answer.error);
  return answer;
}

export const classify = async (session_id: string, candidates: Candidate[]): Promise<Detection[]> =>
  (await gateway<{ detections: Detection[] }>({ session_id, candidates })).detections;

export type TestResult =
  | { ok: true; label: string; probs: Record<string, number>; latency_ms: number }
  | { ok: false; error: string };
export const testModel = (id: string) => gateway<TestResult>({ test_model: id });
