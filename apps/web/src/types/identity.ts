export type UserRole = "admin" | "analyst" | "viewer";

export interface IdentityUser {
  user_id: string;
  username: string;
  display_name: string;
  email: string | null;
  department: string | null;
  phone: string | null;
  position: string | null;
  timezone: string;
  language: string;
  role: UserRole;
  is_active: boolean;
  must_change_password: boolean;
  failed_login_count: number;
  locked_until: string | null;
  last_login_at: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface CreateUserInput {
  username: string;
  display_name: string;
  password: string;
  role: UserRole;
  email?: string | null;
  department?: string | null;
}

export interface UserActivity {
  activity_id: number;
  action: string;
  module: string;
  outcome: string;
  detail: string;
  ip_address: string | null;
  created_at: string;
}

export interface UserPreferences {
  default_kb_id: string | null;
  page_size: number;
  streaming_output: boolean;
  updated_at: string | null;
}

export interface UpdatePreferencesInput {
  default_kb_id?: string | null;
  page_size?: number;
  streaming_output?: boolean;
}

export interface IdentitySession {
  session_id: string;
  created_at: string;
  expires_at: string;
  last_seen_at: string | null;
  is_current: boolean;
}

/** Self-service subset. `role`/`is_active` are absent by design — privilege
 * changes go through the administrator routes in UpdateUserInput. */
export interface UpdateOwnProfileInput {
  display_name?: string;
  email?: string | null;
  department?: string | null;
  phone?: string | null;
  position?: string | null;
  timezone?: string;
  language?: string;
}

export interface UpdateUserInput {
  display_name?: string;
  role?: UserRole;
  email?: string | null;
  department?: string | null;
  phone?: string | null;
  position?: string | null;
  is_active?: boolean;
}
