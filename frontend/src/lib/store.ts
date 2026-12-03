import { create } from 'zustand'

export interface AuthUser {
  id: string
  email: string
  username: string
  avatar_color: string
  uid?: string
}

interface AuthState {
  user: AuthUser | null
  token: string | null
  setAuth: (user: AuthUser, token: string) => void
  logout: () => void
}

function readStoredUser(): AuthUser | null {
  try {
    const raw = localStorage.getItem('yantrik_user')
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

export const useAuthStore = create<AuthState>((set) => ({
  user: typeof window !== 'undefined' ? readStoredUser() : null,
  token: typeof window !== 'undefined' ? localStorage.getItem('yantrik_token') : null,
  setAuth: (user, token) => {
    localStorage.setItem('yantrik_token', token)
    localStorage.setItem('yantrik_user', JSON.stringify(user))
    set({ user, token })
  },
  logout: () => {
    localStorage.removeItem('yantrik_token')
    localStorage.removeItem('yantrik_user')
    set({ user: null, token: null })
  },
}))
