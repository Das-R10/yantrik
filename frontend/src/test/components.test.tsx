import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import DiffViewer from '../components/DiffViewer'
import AgentSteps from '../components/AgentSteps'
import AgentActivityPanel from '../components/AgentActivityPanel'
import { useAuthStore } from '../lib/store'
import { isSupabaseConfigured } from '../lib/supabase'
import { getApiBaseUrl, getWsUrl } from '../lib/api'

describe('useAuthStore', () => {
  it('stores and clears user auth state', () => {
    const user = { id: 'u1', email: 'a@b.com', username: 'alice', avatar_color: '#2dd4bf', uid: 'ABC12345' }
    useAuthStore.getState().setAuth(user, 'tok_123')
    expect(useAuthStore.getState().token).toBe('tok_123')
    expect(useAuthStore.getState().user?.username).toBe('alice')
    expect(localStorage.getItem('yantrik_token')).toBe('tok_123')

    useAuthStore.getState().logout()
    expect(useAuthStore.getState().token).toBeNull()
    expect(useAuthStore.getState().user).toBeNull()
  })
})

describe('DiffViewer', () => {
  it('renders diff stats and fires Accept/Reject callbacks', () => {
    const onAccept = vi.fn()
    const onReject = vi.fn()
    render(
      <DiffViewer
        diffText={'--- a/app.py\n+++ b/app.py\n+print("hi")'}
        filename="app.py"
        linesAdded={1}
        linesRemoved={0}
        riskLevel="low"
        onAccept={onAccept}
        onReject={onReject}
      />
    )
    expect(screen.getByText('app.py')).toBeInTheDocument()
    expect(screen.getByText('low risk')).toBeInTheDocument()
    fireEvent.click(screen.getByText(/Accept/))
    fireEvent.click(screen.getByText(/Reject/))
    expect(onAccept).toHaveBeenCalledTimes(1)
    expect(onReject).toHaveBeenCalledTimes(1)
  })
})

describe('AgentSteps', () => {
  it('renders pending_review steps with Review diff button', () => {
    const onReviewDiff = vi.fn()
    render(
      <AgentSteps
        goal="Create hello.py"
        username="alice"
        avatarColor="#2dd4bf"
        onReviewDiff={onReviewDiff}
        steps={[
          { step_number: 1, action: 'create_file', target_file: 'hello.py', status: 'pending_review', diff_id: 'd1', lines_added: 2, lines_removed: 0, risk_level: 'low' }
        ]}
      />
    )
    expect(screen.getByText('hello.py')).toBeInTheDocument()
    fireEvent.click(screen.getByText(/Review diff/))
    expect(onReviewDiff).toHaveBeenCalledWith('d1')
  })
})

describe('AgentActivityPanel', () => {
  it('renders plan, clickable files, approval controls, and cancel action', () => {
    const onOpenFile = vi.fn()
    const onCancel = vi.fn()
    const onResolveApproval = vi.fn()
    render(
      <AgentActivityPanel
        onOpenFile={onOpenFile}
        onCancel={onCancel}
        onResolveApproval={onResolveApproval}
        run={{
          job_id: 'job-1',
          goal: 'Build digital clock',
          mode: 'agent',
          status: 'awaiting_approval',
          thinkingText: 'Waiting for approval...',
          planSteps: [{ step_number: 1, action: 'create_file', target_file: 'clock.py', description: 'Create clock.py' }],
          events: [{ id: 'e1', type: 'file_created', timestamp: new Date().toISOString(), label: 'Created clock.py', path: 'clock.py' }],
          createdFiles: ['clock.py'],
          modifiedFiles: [],
          pendingApproval: {
            approval_id: 'appr-1',
            action_type: 'install_dependency',
            tool: 'run_command',
            arguments: { command: 'pip install colorama' },
            reason: 'Command installs packages',
            risk_level: 'medium',
          },
        }}
      />
    )
    expect(screen.getByText('Build digital clock')).toBeInTheDocument()
    fireEvent.click(screen.getAllByText('clock.py')[0])
    expect(onOpenFile).toHaveBeenCalledWith('clock.py')
    fireEvent.click(screen.getByText(/Approve & Continue/))
    expect(onResolveApproval).toHaveBeenCalledWith('appr-1', true)
    fireEvent.click(screen.getByText(/Cancel/))
    expect(onCancel).toHaveBeenCalledWith('job-1')
  })
})

describe('Supabase config detection', () => {
  it('treats missing or placeholder VITE_SUPABASE_URL as unconfigured (uses local JWT auth)', () => {
    expect(isSupabaseConfigured).toBe(false)
  })
})

describe('Staging split-origin API and WebSocket URL resolution', () => {
  it('defaults to same-origin /api and location host WebSocket when env vars are unset', () => {
    expect(getApiBaseUrl('')).toBe('/api')
    expect(getApiBaseUrl(undefined)).toBe('/api')
    const defaultWs = getWsUrl('/chat/ws/p1?token=abc', '', '')
    expect(defaultWs).toMatch(/^wss?:\/\/.+\/api\/chat\/ws\/p1\?token=abc$/)
  })

  it('resolves explicit VITE_API_URL and VITE_WS_URL for Netlify + Azure staging', () => {
    expect(getApiBaseUrl('https://api-staging.yantrik.codes')).toBe('https://api-staging.yantrik.codes/api')
    expect(getApiBaseUrl('https://api-staging.yantrik.codes/')).toBe('https://api-staging.yantrik.codes/api')
    expect(getApiBaseUrl('https://api-staging.yantrik.codes/api')).toBe('https://api-staging.yantrik.codes/api')

    expect(getWsUrl('/chat/ws/p1?token=abc', 'wss://api-staging.yantrik.codes', '')).toBe(
      'wss://api-staging.yantrik.codes/api/chat/ws/p1?token=abc'
    )
    expect(getWsUrl('/chat/ws/p1?token=abc', '', 'https://api-staging.yantrik.codes')).toBe(
      'wss://api-staging.yantrik.codes/api/chat/ws/p1?token=abc'
    )
  })
})
