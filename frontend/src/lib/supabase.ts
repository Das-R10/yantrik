import { createClient, type SupabaseClient, type AuthChangeEvent, type Session } from '@supabase/supabase-js'

const supabaseUrl = (import.meta.env.VITE_SUPABASE_URL || '').trim()
const supabaseAnonKey = (import.meta.env.VITE_SUPABASE_ANON_KEY || '').trim()

export const isSupabaseConfigured = Boolean(
  supabaseUrl &&
  supabaseAnonKey &&
  !supabaseUrl.includes('your-project') &&
  !supabaseAnonKey.includes('your-anon-key')
)

export const supabase: SupabaseClient | null = isSupabaseConfigured
  ? createClient(supabaseUrl, supabaseAnonKey)
  : null

export async function signUpWithEmail(email: string, password: string, username: string) {
  if (!supabase) {
    return { data: { user: null, session: null }, error: new Error('Supabase is not configured') }
  }
  return supabase.auth.signUp({
    email,
    password,
    options: {
      data: { username },
      emailRedirectTo: `${window.location.origin}/auth`,
    },
  })
}

export async function signInWithEmail(email: string, password: string) {
  if (!supabase) {
    return { data: { user: null, session: null }, error: new Error('Supabase is not configured') }
  }
  return supabase.auth.signInWithPassword({ email, password })
}

export async function sendPasswordResetEmail(email: string) {
  if (!supabase) {
    return { data: null, error: new Error('Supabase is not configured') }
  }
  return supabase.auth.resetPasswordForEmail(email, {
    redirectTo: `${window.location.origin}/auth`,
  })
}

export async function resendConfirmationEmail(email: string) {
  if (!supabase) {
    return { data: null, error: new Error('Supabase is not configured') }
  }
  return supabase.auth.resend({
    type: 'signup',
    email,
    options: {
      emailRedirectTo: `${window.location.origin}/auth`,
    },
  })
}

export function onAuthStateChange(
  callback: (event: AuthChangeEvent, session: Session | null) => void
) {
  if (!supabase) {
    return { unsubscribe: () => {} }
  }
  const { data } = supabase.auth.onAuthStateChange(callback)
  return data.subscription
}

export async function getAccessToken(): Promise<string | null> {
  if (!supabase) return null
  const { data } = await supabase.auth.getSession()
  return data.session?.access_token ?? null
}
