import React, { useEffect, useRef, useState, useCallback } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import {
  ArrowLeft, Send, Bot, Users, Copy, Check, Zap,
  FilePlus, FolderPlus, File, Trash2, RotateCcw, ChevronDown, X, History, Download
} from 'lucide-react'
import Editor from '@monaco-editor/react'
import api, { API_BASE_URL, getWsUrl } from '../lib/api'
import { useAuthStore } from '../lib/store'
import DiffViewer from '../components/DiffViewer'
import AgentSteps, { Step } from '../components/AgentSteps'
import AgentActivityPanel, { AgentRun } from '../components/AgentActivityPanel'
import Terminal from '../components/Terminal'
import ResizeHandle from '../components/ResizeHandle'
import { useResize } from '../hooks/useResize'
import { FileTree } from '../components/FileTree'

// ─── Types ───────────────────────────────────────────────────────────────────

interface Message {
  id: string; author_name: string; author_id?: string; avatar_color?: string
  content: string; is_agent: boolean; agent_model?: string
  triggered_by?: string; timestamp: string; type?: string
  created_files?: string[]; modified_files?: string[]
  _activityJobId?: string
  _planMsg?: { job_id: string; goal: string; steps: Step[]; username: string; avatarColor: string }
}

interface WorkspaceFile { id: string; filename: string; language: string; content?: string }
interface PendingDiff   { id: string; job_id: string; filename: string; diff_text: string; old_content: string; new_content: string; lines_added: number; lines_removed: number; risk_level: string }
interface Member        { id: string; username: string; avatar_color: string; model: string }
interface Project       { id: string; name: string; description: string; invite_code: string; members: Member[]; my_model: string }
interface ModelDef      { id: string; name: string; provider: string; tier: string; available: boolean }

type Panel = 'chat' | 'members'

// ─── Helpers ─────────────────────────────────────────────────────────────────

function modelName(id: string, models: ModelDef[]) { return models.find(m => m.id === id)?.name || id }
function formatTime(ts: string) { return new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) }

function langIcon(lang: string): string {
  const m: Record<string, string> = { python: '🐍', typescript: '🔷', javascript: '🟨', html: '🌐', css: '🎨', json: '{}', markdown: '📝', bash: '⚡', sql: '🗃️', rust: '🦀', go: '🐹' }
  return m[lang] || '📄'
}

/** Lightweight markdown renderer for agent chat responses */
function renderMarkdown(text: string): React.ReactNode {
  // Split into code blocks and non-code segments
  const parts = text.split(/(```[\s\S]*?```)/g)
  return parts.map((part, i) => {
    // Fenced code blocks
    const codeMatch = part.match(/^```(\w*)?\n?([\s\S]*?)```$/)
    if (codeMatch) {
      const lang = codeMatch[1] || ''
      const code = codeMatch[2].replace(/\n$/, '')
      return (
        <div key={i} style={{ margin: '6px 0', borderRadius: 8, overflow: 'hidden', border: '1px solid var(--border)' }}>
          {lang && (
            <div style={{ padding: '4px 10px', background: 'rgba(255,255,255,0.04)', fontSize: 10, color: 'var(--text-dim)', fontFamily: 'var(--font-mono)', textTransform: 'uppercase', letterSpacing: '0.06em', borderBottom: '1px solid var(--border)' }}>
              {lang}
            </div>
          )}
          <pre style={{ margin: 0, padding: '10px 12px', background: '#0d1117', color: '#e6edf3', fontSize: 12, fontFamily: "'JetBrains Mono', 'Fira Code', monospace", lineHeight: 1.6, overflowX: 'auto', whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
            {code}
          </pre>
        </div>
      )
    }
    // Inline formatting: bold, italic, inline code
    const segments = part.split(/(\*\*[^*]+\*\*|`[^`]+`|_[^_]+_)/g)
    return segments.map((seg, j) => {
      if (seg.startsWith('**') && seg.endsWith('**')) {
        return <strong key={`${i}-${j}`}>{seg.slice(2, -2)}</strong>
      }
      if (seg.startsWith('`') && seg.endsWith('`')) {
        return (
          <code key={`${i}-${j}`} style={{ background: 'rgba(45,212,191,0.1)', color: 'var(--teal)', padding: '1px 5px', borderRadius: 4, fontFamily: 'var(--font-mono)', fontSize: '0.9em' }}>
            {seg.slice(1, -1)}
          </code>
        )
      }
      if (seg.startsWith('_') && seg.endsWith('_') && seg.length > 2) {
        return <em key={`${i}-${j}`}>{seg.slice(1, -1)}</em>
      }
      return seg
    })
  })
}

// ─── Panel size constraints ───────────────────────────────────────────────────

const SIDEBAR_MIN  = 180
const SIDEBAR_MAX  = 400
const SIDEBAR_DEF  = 220

const FILETREE_MIN = 140
const FILETREE_MAX = 380
const FILETREE_DEF = 200

const CHAT_MIN     = 280
const CHAT_MAX     = 560
const CHAT_DEF     = 360

const TERMINAL_MIN = 100
const TERMINAL_MAX = 600
const TERMINAL_DEF = 220

const DIFF_MIN     = 120
const DIFF_MAX     = 500
const DIFF_DEF     = 300

// ─── Component ───────────────────────────────────────────────────────────────

export default function ProjectPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const { user, token } = useAuthStore()

  // Project state
  const [project, setProject]       = useState<Project | null>(null)
  const [myModel, setMyModel]       = useState('llama-3.3-70b-versatile')
  const [models, setModels]             = useState<ModelDef[]>([])
  const [modelsLoading, setModelsLoading] = useState(false)
  const [modelsSource, setModelsSource]   = useState<'live' | 'static'>('static')
  const [copied, setCopied]         = useState(false)
  const [connected, setConnected]   = useState(false)
  const [projectCwd, setProjectCwd] = useState<string | undefined>(undefined)

  // Chat & autonomous agent state
  const [messages, setMessages]         = useState<Message[]>([])
  const [input, setInput]               = useState('')
  const [agentMode, setAgentMode]       = useState<'agent' | 'ask' | 'chat'>('agent')
  const [agentTyping, setAgentTyping]   = useState<{ username: string; model: string } | null>(null)
  const [activePanel, setActivePanel]   = useState<Panel>('chat')
  const [activeJobs, setActiveJobs]     = useState<Record<string, { goal: string; steps: Step[] }>>({})
  const [agentRuns, setAgentRuns]       = useState<Record<string, AgentRun>>({})
  const [showJobHistory, setShowJobHistory] = useState(false)
  const [jobHistory, setJobHistory]     = useState<any[]>([])

  // File tree state
  const [files, setFiles]               = useState<WorkspaceFile[]>([])
  const [fileLimits, setFileLimits]     = useState<{tier:string;file_count:number;max_files:number;max_kb:number;remaining:number} | null>(null)
  const [runOutput, setRunOutput]       = useState<{stdout:string;stderr:string;exit_code:number} | null>(null)
  const [running, setRunning]           = useState(false)
  const [showTerminal, setShowTerminal] = useState(false)
  const [activeFile, setActiveFile]     = useState<WorkspaceFile | null>(null)
  const [activeContent, setActiveContent] = useState('')
  const [unsaved, setUnsaved]           = useState(false)
  const [showVersions, setShowVersions] = useState(false)
  const [triggerRootCreate, setTriggerRootCreate] = useState<{ type: 'file' | 'folder' } | null>(null)
  const [renamingFileId, setRenamingFileId] = useState<string | null>(null)
  const [versions, setVersions]         = useState<any[]>([])

  // Diff state
  const [pendingDiffs, setPendingDiffs]   = useState<PendingDiff[]>([])
  const [reviewDiffId, setReviewDiffId]   = useState<string | null>(null)
  const [diffLoading, setDiffLoading]     = useState<string | null>(null)
  const [showDiffPanel, setShowDiffPanel] = useState(false)

  // No-key banner
  const [noKeyBanner, setNoKeyBanner] = useState<{ provider: string; key_url: string; model: string } | null>(null)

  const wsRef     = useRef<WebSocket | null>(null)
  const bottomRef = useRef<HTMLDivElement>(null)
  const inputRef  = useRef<HTMLTextAreaElement>(null)
  const monacoRef = useRef<any>(null)
  const projectRef    = useRef<Project | null>(null)
  const filesRef      = useRef<WorkspaceFile[]>([])
  const activeFileRef = useRef<WorkspaceFile | null>(null)
  const unsavedRef    = useRef<boolean>(false)

  useEffect(() => { projectRef.current = project }, [project])
  useEffect(() => { filesRef.current = files }, [files])
  useEffect(() => { activeFileRef.current = activeFile }, [activeFile])
  useEffect(() => { unsavedRef.current = unsaved }, [unsaved])

  // ── Resizable panels ────────────────────────────────────────────────────────

  const sidebar  = useResize({ defaultSize: SIDEBAR_DEF,  min: SIDEBAR_MIN,  max: SIDEBAR_MAX,  direction: 'horizontal', storageKey: 'yantrik-sidebar-w'  })
  const filetree = useResize({ defaultSize: FILETREE_DEF, min: FILETREE_MIN, max: FILETREE_MAX, direction: 'horizontal', storageKey: 'yantrik-filetree-w',
    onResize: () => monacoRef.current?.layout()
  })
  const chat     = useResize({ defaultSize: CHAT_DEF,     min: CHAT_MIN,     max: CHAT_MAX,     direction: 'horizontal', storageKey: 'yantrik-chat-w',
    invert: true,  // chat panel is on the RIGHT, grows leftward
    onResize: () => monacoRef.current?.layout()
  })
  const terminal = useResize({ defaultSize: TERMINAL_DEF, min: TERMINAL_MIN, max: TERMINAL_MAX, direction: 'vertical',   storageKey: 'yantrik-terminal-h', invert: true  })
  const diffPanel = useResize({ defaultSize: DIFF_DEF,    min: DIFF_MIN,     max: DIFF_MAX,     direction: 'vertical',   storageKey: 'yantrik-diff-h'      })

  // ── Fetch models (live from provider APIs, fallback to static) ─────────────

  async function fetchModels() {
    setModelsLoading(true)
    try {
      const r = await api.get('/projects/models/live')
      setModels(r.data)
      const hasLive = r.data.some((m: any) => m.source === 'live')
      setModelsSource(hasLive ? 'live' : 'static')
    } catch {
      // fallback to static
      try {
        const r = await api.get('/projects/models')
        setModels(r.data)
        setModelsSource('static')
      } catch {}
    } finally {
      setModelsLoading(false)
    }
  }

  // ── Load project + files ────────────────────────────────────────────────────
  useEffect(() => {
    if (!id) return
    api.get(`/projects/${id}`).then(r => {
      setProject(r.data)
      setMyModel(r.data.my_model)
      const api2 = (window as any).electronAPI
      if (api2?.isDesktop) {
        api2.ensureProjectDir(r.data.name).then((res: any) => {
          if (res.ok) setProjectCwd(res.path)
        })
        api2.startFileWatcher(r.data.name, id).then((res: any) => {
          if (res.ok) console.log('[ProjectPage] File watcher started for', r.data.name)
        })
      }
    }).catch(() => navigate('/'))
    fetchModels()
    api.get(`/projects/${id}/messages`).then(r => setMessages(r.data.map((m: any) => ({ ...m, timestamp: m.created_at }))))
    loadFiles()
    loadPendingDiffs()

    return () => {
      const api2 = (window as any).electronAPI
      if (api2?.isDesktop && projectRef.current?.name) api2.stopFileWatcher(projectRef.current.name)
    }
  }, [id])

  // Sync to an available live model if the project's stored model is unavailable on the user's key
  useEffect(() => {
    if (!project || models.length === 0) return
    const available = models.filter(m => m.available)
    if (available.length > 0 && !available.some(m => m.id === myModel)) {
      const fallback = available[0]
      setMyModel(fallback.id)
      api.patch(`/projects/${id}/model`, { model: fallback.id }).catch(() => {})
    }
  }, [project, models])

  // Auto-open terminal in Electron Desktop mode
  useEffect(() => {
    if (projectCwd && (window as any).electronAPI?.isDesktop) {
      setShowTerminal(true)
    }
  }, [projectCwd])

  // ── Electron native menu event handlers ────────────────────────────────────
  useEffect(() => {
    const eApi = (window as any).electronAPI
    if (!eApi?.onMenuEvent) return

    const cleanups = [
      eApi.onMenuEvent('save',            () => { if (activeFile && id) saveFile() }),
      eApi.onMenuEvent('save-all',        () => { if (activeFile && id) saveFile() }),
      eApi.onMenuEvent('toggle-terminal', () => setShowTerminal((p: boolean) => !p)),
      eApi.onMenuEvent('open-settings',   () => navigate('/profile')),
      eApi.onMenuEvent('open-profile',    () => navigate('/profile')),
      eApi.onMenuEvent('new-project',     () => navigate('/dashboard')),
      eApi.onMenuEvent('open-file', (data: { filename: string; content: string; path: string }) => {
        if (!id) return
        api.post(`/projects/${id}/files`, { filename: data.filename, content: data.content })
          .then(() => loadFiles())
          .catch(() => {})
      }),
      eApi.onMenuEvent('export-zip', async (data: { savePath: string }) => {
        if (!id) return
        try {
          const response = await api.get(`/projects/${id}/download`, { responseType: 'arraybuffer' })
          await eApi.writeRawFile(data.savePath, new Uint8Array(response.data))
        } catch {}
      }),
      eApi.onMenuEvent('find', () => {
        monacoRef.current?.getAction?.('actions.find')?.run()
      }),
      eApi.onMenuEvent('open-folder', async (data: any) => {
        if (data.action === 'new-project') {
          navigate('/dashboard', { state: { prefillName: data.name, prefillPath: data.path } })
        } else if (data.action === 'import-files' && data.files?.length) {
          // Batch import all files
          for (const f of data.files) {
            try {
              await api.post(`/projects/${id}/files`, { filename: f.filename, content: f.content })
            } catch {}
          }
          loadFiles()
        }
      }),
    ]

    return () => cleanups.forEach(fn => fn?.())
  })

  // F2 keyboard shortcut for rename
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'F2' && activeFile) {
        setRenamingFileId(activeFile.id)
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [activeFile])

  async function runFile() {
    if (!activeFile || !id) return
    const RUNNABLE = ['python', 'javascript', 'bash']
    if (!RUNNABLE.includes(activeFile.language)) {
      setRunOutput({ stdout: '', stderr: `Cannot run ${activeFile.language} files in the browser.\n\nFull terminal execution is coming in the Yantrik Desktop.`, exit_code: 1 })
      setShowTerminal(true)
      return
    }
    setRunning(true); setShowTerminal(true); setRunOutput(null)
    try {
      const { data } = await api.post(`/projects/${id}/files/${activeFile.id}/run`)
      setRunOutput(data)
    } catch (err: any) {
      setRunOutput({ stdout: '', stderr: err.response?.data?.detail || 'Run failed', exit_code: 1 })
    } finally { setRunning(false) }
  }

  async function loadFiles() {
    if (!id) return
    const r = await api.get(`/projects/${id}/files`)
    const fileList = r.data.files ?? r.data
    if (r.data.files) {
      setFiles(fileList)
      setFileLimits({ tier: r.data.tier, file_count: r.data.file_count, max_files: r.data.max_files, max_kb: r.data.max_kb, remaining: r.data.max_files - r.data.file_count })
    } else { setFiles(fileList) }

    // ── Sync all files to disk so terminal can use them ──────────────
    const eAPI = (window as any).electronAPI
    const projName = projectRef.current?.name
    if (eAPI?.syncWriteAllFiles && projName) {
      // Need full content for each file — fetch individually for files missing content
      const filesWithContent = await Promise.all(
        fileList.map(async (f: any) => {
          if (f.content !== undefined) return f
          try {
            const fr = await api.get(`/projects/${id}/files/${f.id}`)
            return { ...f, content: fr.data.content }
          } catch { return f }
        })
      )
      eAPI.syncWriteAllFiles(projName, filesWithContent).catch(() => {})
    }
  }

  async function loadPendingDiffs() {
    if (!id) return
    try { const r = await api.get(`/projects/${id}/diffs`); setPendingDiffs(r.data) } catch {}
  }

  async function openFile(f: WorkspaceFile) {
    if (unsaved && activeFile) {
      if (!confirm(`Discard unsaved changes to ${activeFile.filename}?`)) return
    }
    const r = await api.get(`/projects/${id}/files/${f.id}`)
    setActiveFile({ ...f, content: r.data.content })
    setActiveContent(r.data.content)
    setUnsaved(false); setShowVersions(false)
  }

  async function openFileByPath(filename: string) {
    let target = filesRef.current.find(f => f.filename === filename)
    if (!target) {
      await loadFiles()
      target = filesRef.current.find(f => f.filename === filename)
    }
    if (target) {
      await openFile(target)
    }
  }

  async function saveFile() {
    if (!activeFile || !id) return
    await api.put(`/projects/${id}/files/${activeFile.id}`, { content: activeContent, message: 'Manual save' })
    setUnsaved(false)
    const eAPI = (window as any).electronAPI
    if (eAPI?.isDesktop && project?.name) {
      eAPI.writeFile(project.name, activeFile.filename, activeContent).catch((err: any) => {
        console.warn('[file-sync] Failed to write file to disk:', err)
      })
    }
  }


  async function deleteFile(f: WorkspaceFile) {
    if (!id || !confirm(`Delete ${f.filename}?`)) return
    await api.delete(`/projects/${id}/files/${f.id}`)
    if (activeFile?.id === f.id) { setActiveFile(null); setActiveContent('') }
    await loadFiles()
    const eAPI = (window as any).electronAPI
    if (eAPI?.isDesktop && project?.name) {
      eAPI.deleteFile(project.name, f.filename).catch((err: any) => {
        console.warn('[file-sync] Failed to delete file from disk:', err)
      })
    }
  }

  async function loadVersions() {
    if (!activeFile || !id) return
    const r = await api.get(`/projects/${id}/files/${activeFile.id}/versions`)
    setVersions(r.data); setShowVersions(true)
  }

  async function rollback(versionId: string) {
    if (!activeFile || !id || !confirm('Rollback to this version?')) return
    const r = await api.post(`/projects/${id}/files/${activeFile.id}/rollback/${versionId}`)
    setActiveContent(r.data.restored_content)
    setUnsaved(false); setShowVersions(false)
  }

  // ── WebSocket ──────────────────────────────────────────────────────────────
  useEffect(() => {
    if (!id || !token) return
    const wsUrl = getWsUrl(`/chat/ws/${id}?token=${token}`)
    const ws = new WebSocket(wsUrl)
    wsRef.current = ws
    ws.onopen  = () => setConnected(true)
    ws.onclose = () => setConnected(false)
    ws.onmessage = e => handleWsMessage(JSON.parse(e.data))
    return () => ws.close()
  }, [id, token])

  // ── File Watcher (Electron only) ────────────────────────────────────────────
  useEffect(() => {
    const eAPI = (window as any).electronAPI
    if (!eAPI?.isDesktop || !id) return

    const offCreated = eAPI.onFileCreated((data: { projectId: string; filename: string; content: string }) => {
      if (data.projectId !== id) return
      api.post(`/projects/${id}/sync-file`, { filename: data.filename, content: data.content })
        .then(() => {
          loadFiles()
          setMessages(prev => [...prev, {
            id: `fs-${Date.now()}`, author_name: 'System',
            content: `File created: ${data.filename}`, is_agent: false,
            timestamp: new Date().toISOString(), type: 'system'
          }])
        }).catch((err: any) => console.error('[FileWatcher] Failed to sync new file:', err))
    })

    const offChanged = eAPI.onFileChanged((data: { projectId: string; filename: string; content: string }) => {
      if (data.projectId !== id) return
      api.post(`/projects/${id}/sync-file`, { filename: data.filename, content: data.content })
        .then((r: any) => {
          if (r.data.action !== 'unchanged') {
            if (activeFile?.filename === data.filename && !unsaved) {
              loadFiles().then(() => {
                const updatedFile = filesRef.current.find(f => f.filename === data.filename)
                if (updatedFile) openFile(updatedFile)
              })
            } else { loadFiles() }
          }
        }).catch((err: any) => console.error('[FileWatcher] Failed to sync file change:', err))
    })

    const offDeleted = eAPI.onFileDeleted((data: { projectId: string; filename: string }) => {
      if (data.projectId !== id) return
      api.delete(`/projects/${id}/sync-file?filename=${encodeURIComponent(data.filename)}`)
        .then(() => {
          loadFiles()
          if (activeFile?.filename === data.filename) { setActiveFile(null); setActiveContent('') }
        }).catch((err: any) => console.error('[FileWatcher] Failed to sync file deletion:', err))
    })

    return () => { offCreated(); offChanged(); offDeleted() }
  }, [id, activeFile?.filename, unsaved])

  function upsertAgentRun(jobId: string, patch: Partial<AgentRun>, updater?: (prev: AgentRun) => AgentRun) {
    setAgentRuns(prev => {
      const existing: AgentRun = prev[jobId] || {
        job_id: jobId,
        goal: patch.goal || 'Autonomous task',
        mode: patch.mode || 'agent',
        status: 'running',
        planSteps: [],
        events: [],
        createdFiles: [],
        modifiedFiles: [],
      }
      const next = updater ? updater({ ...existing, ...patch }) : { ...existing, ...patch }
      return { ...prev, [jobId]: next }
    })
  }

  function ensureActivityMessage(jobId: string, username: string, ts: string) {
    setMessages(prev => {
      if (prev.some(m => m._activityJobId === jobId)) return prev
      return [
        ...prev,
        {
          id: `act-${jobId}`,
          author_name: `${username || 'Yantrik'}'s Agent`,
          content: '',
          is_agent: true,
          timestamp: ts,
          _activityJobId: jobId,
        },
      ]
    })
  }

  function handleWsMessage(data: any) {
    const ts = data.timestamp || new Date().toISOString()

    if (data.type === 'agent_typing') { setAgentTyping({ username: data.username, model: data.model }); return }
    if (data.type === 'message') { setAgentTyping(null); setMessages(prev => [...prev, { ...data, timestamp: ts }]); return }
    if (data.type === 'system') {
      setMessages(prev => [...prev, { id: Date.now().toString(), author_name: 'system', content: data.content, is_agent: false, timestamp: ts, type: 'system' }]); return
    }

    // ── Desktop PTY command bridge from backend autonomous agent ──────────
    if (data.type === 'terminal_exec_request') {
      const eAPI = (window as any).electronAPI
      const execId = data.exec_id
      const jobId = data.job_id
      setShowTerminal(true)
      if (!eAPI?.ptyExec) {
        wsRef.current?.send(JSON.stringify({
          type: 'terminal_exec_result',
          exec_id: execId,
          exit_code: 1,
          stdout: '',
          stderr: 'Desktop PTY execution API unavailable in this window.',
          timed_out: false,
        }))
        return
      }
      const offChunk = eAPI.onPtyExecChunk?.((chunkData: { execId: string; chunk: string }) => {
        if (chunkData.execId === execId && wsRef.current?.readyState === WebSocket.OPEN) {
          wsRef.current.send(JSON.stringify({
            type: 'terminal_exec_chunk',
            job_id: jobId,
            exec_id: execId,
            chunk: chunkData.chunk,
          }))
        }
      })
      eAPI.ptyExec({
        execId,
        projectId: id,
        projectName: projectRef.current?.name,
        command: data.command,
        workingDirectory: data.working_directory || '',
        timeoutSeconds: data.timeout_seconds || 25,
      }).then((res: any) => {
        offChunk?.()
        wsRef.current?.send(JSON.stringify({
          type: 'terminal_exec_result',
          exec_id: execId,
          exit_code: res.exit_code ?? 1,
          stdout: res.stdout || '',
          stderr: res.stderr || '',
          timed_out: Boolean(res.timed_out),
        }))
      }).catch((err: any) => {
        offChunk?.()
        wsRef.current?.send(JSON.stringify({
          type: 'terminal_exec_result',
          exec_id: execId,
          exit_code: 1,
          stdout: '',
          stderr: err?.message || 'Desktop PTY exec failed',
          timed_out: false,
        }))
      })
      return
    }

    // ── Autonomous Agent Activity Events ──────────────────────────────────
    if (data.job_id && [
      'agent_thinking', 'plan_created', 'tool_call_started',
      'file_read', 'file_created', 'file_modified',
      'command_started', 'command_output', 'test_started', 'test_completed',
      'error_detected', 'correction_started', 'approval_required', 'approval_resolved',
      'task_completed', 'task_failed',
    ].includes(data.type)) {
      const jobId = data.job_id as string
      ensureActivityMessage(jobId, data.username, ts)

      if (data.type === 'agent_thinking') {
        upsertAgentRun(jobId, { mode: data.mode || 'agent', status: 'running', thinkingText: data.message })
        return
      }
      if (data.type === 'plan_created') {
        upsertAgentRun(jobId, {
          goal: data.goal,
          mode: data.mode || 'agent',
          planSteps: data.steps || [],
          thinkingText: 'Executing plan...',
        })
        return
      }
      if (data.type === 'approval_required') {
        upsertAgentRun(jobId, {
          status: 'awaiting_approval',
          thinkingText: `Waiting for approval: ${data.action_type}`,
          pendingApproval: {
            approval_id: data.approval_id,
            action_type: data.action_type,
            tool: data.tool,
            arguments: data.arguments || {},
            reason: data.reason,
            risk_level: data.risk_level || 'high',
          },
        }, prev => ({
          ...prev,
          events: [...prev.events, {
            id: `${Date.now()}-${Math.random()}`,
            type: data.type,
            timestamp: ts,
            label: `Approval required: ${data.tool}`,
            detail: data.reason,
          }],
        }))
        return
      }
      if (data.type === 'approval_resolved') {
        upsertAgentRun(jobId, {
          status: 'running',
          pendingApproval: null,
          thinkingText: data.status === 'approved' ? 'Approval granted — continuing...' : 'Action rejected — adapting plan...',
        })
        return
      }
      if (data.type === 'file_created' || data.type === 'file_modified') {
        loadFiles()
        loadPendingDiffs()
        const eAPI = (window as any).electronAPI
        if (eAPI?.writeFile && projectRef.current?.name && data.path && typeof data.content === 'string' && !data.deleted) {
          eAPI.writeFile(projectRef.current.name, data.path, data.content).catch(() => {})
        }
        if (data.deleted && eAPI?.deleteFile && projectRef.current?.name && data.path) {
          eAPI.deleteFile(projectRef.current.name, data.path).catch(() => {})
        }
        if (!data.deleted && typeof data.content === 'string') {
          if (activeFileRef.current?.filename === data.path && !unsavedRef.current) {
            setActiveContent(data.content)
          } else if (!activeFileRef.current && data.file_id && data.path) {
            setActiveFile({ id: data.file_id, filename: data.path, language: data.language || 'plaintext', content: data.content })
            setActiveContent(data.content)
            setUnsaved(false)
          }
        } else if (data.deleted && activeFileRef.current?.filename === data.path) {
          setActiveFile(null); setActiveContent(''); setUnsaved(false)
        }
        upsertAgentRun(jobId, {}, prev => ({
          ...prev,
          createdFiles: data.type === 'file_created' && data.path && !prev.createdFiles.includes(data.path)
            ? [...prev.createdFiles, data.path] : prev.createdFiles,
          modifiedFiles: data.type === 'file_modified' && data.path && !prev.modifiedFiles.includes(data.path)
            ? [...prev.modifiedFiles, data.path] : prev.modifiedFiles,
          events: [...prev.events, {
            id: `${Date.now()}-${Math.random()}`,
            type: data.type,
            timestamp: ts,
            label: data.deleted ? `Deleted ${data.path}` : (data.type === 'file_created' ? `Created ${data.path}` : `Modified ${data.path}`),
            path: data.deleted ? undefined : data.path,
            detail: data.syntax_error ? `Syntax note: ${data.syntax_error}` : (data.lines_added !== undefined ? `+${data.lines_added} / -${data.lines_removed}` : undefined),
          }],
        }))
        return
      }
      if (data.type === 'command_output' && data.is_chunk) {
        return
      }
      if (data.type === 'task_completed') {
        loadFiles()
        loadPendingDiffs()
        upsertAgentRun(jobId, {
          status: 'done',
          thinkingText: undefined,
          pendingApproval: null,
          summary: data.summary,
          createdFiles: data.created_files || [],
          modifiedFiles: data.modified_files || [],
        }, prev => ({
          ...prev,
          planSteps: prev.planSteps.map(s => ({ ...s, status: 'done' })),
          events: [...prev.events, {
            id: `${Date.now()}-${Math.random()}`,
            type: 'task_completed',
            timestamp: ts,
            label: `Completed (${data.tool_calls_count || 0} tool actions)`,
          }],
        }))
        return
      }
      if (data.type === 'task_failed') {
        upsertAgentRun(jobId, {
          status: data.cancelled ? 'cancelled' : 'failed',
          thinkingText: undefined,
          pendingApproval: null,
          error: data.reason,
        }, prev => ({
          ...prev,
          events: [...prev.events, {
            id: `${Date.now()}-${Math.random()}`,
            type: 'task_failed',
            timestamp: ts,
            label: data.cancelled ? 'Task cancelled' : 'Task failed',
            detail: data.reason,
          }],
        }))
        return
      }

      const toolPath = data.arguments?.path || data.arguments?.working_directory || ''
      const toolLabelMap: Record<string, string> = {
        inspect_project: 'Inspecting project structure',
        list_files: `Listing files${toolPath ? ` in ${toolPath}` : ''}`,
        read_file: `Reading ${toolPath}`,
        create_file: `Creating ${toolPath}`,
        edit_file: `Editing ${toolPath}`,
        delete_file: `Preparing to delete ${toolPath}`,
        search_files: `Searching for "${data.arguments?.query || ''}"`,
        run_command: `Preparing command: ${data.arguments?.command || ''}`,
        run_tests: `Preparing tests${data.arguments?.command ? `: ${data.arguments.command}` : ''}`,
        get_terminal_output: `Checking terminal output (${data.arguments?.session_id || ''})`,
        get_file_diff: `Inspecting diff for ${toolPath}`,
      }
      const labelMap: Record<string, string> = {
        tool_call_started: toolLabelMap[data.tool] || `Running tool: ${data.tool}`,
        file_read: `Read ${data.path}`,
        command_started: `Executing: ${data.command}`,
        command_output: `Command exited (${data.exit_code ?? '?'})`,
        test_started: `Running tests: ${data.command}`,
        test_completed: data.passed ? `Tests passed (${data.command})` : `Tests failed (${data.command})`,
        error_detected: `Error detected`,
        correction_started: data.message || `Diagnosing & fixing ${data.path || ''}`,
      }
      upsertAgentRun(jobId, {}, prev => ({
        ...prev,
        events: [...prev.events, {
          id: `${Date.now()}-${Math.random()}`,
          type: data.type,
          timestamp: ts,
          label: labelMap[data.type] || data.type,
          path: data.path,
          command: data.command,
          output: data.output,
          detail: data.error || (data.tool === 'search_files' ? `Query: ${data.arguments?.query || ''}` : undefined),
          ok: data.ok,
        }],
      }))
      return
    }

    if (data.type === 'agent_plan') {
      const steps: Step[] = data.steps.map((s: any) => ({ step_number: s.step_number, action: s.action, target_file: s.target_file, status: 'pending' }))
      setActiveJobs(prev => ({ ...prev, [data.job_id]: { goal: data.goal, steps } }))
      const member = project?.members.find(m => m.username === data.username)
      setMessages(prev => [...prev, {
        id: `plan-${data.job_id}`, author_name: `${data.username}'s Agent`,
        content: '', is_agent: true, timestamp: ts,
        _planMsg: { job_id: data.job_id, goal: data.goal, steps, username: data.username, avatarColor: member?.avatar_color || '#6366f1' }
      }]); return
    }
    if (data.type === 'agent_step_start') {
      setActiveJobs(prev => {
        const job = prev[data.job_id]; if (!job) return prev
        return { ...prev, [data.job_id]: { ...job, steps: job.steps.map(s => s.step_number === data.step_number ? { ...s, status: 'running' } : s) } }
      }); return
    }
    if (data.type === 'agent_step_done') {
      setActiveJobs(prev => {
        const job = prev[data.job_id]; if (!job) return prev
        return { ...prev, [data.job_id]: { ...job, steps: job.steps.map(s => s.step_number === data.step_number ? { ...s, status: data.status, output: data.output, diff_id: data.diff_id, lines_added: data.lines_added, lines_removed: data.lines_removed, risk_level: data.risk_level, error: data.error } : s) } }
      })
      if (data.status === 'done' && data.action !== 'explain') {
        loadFiles()
        const eAPI = (window as any).electronAPI
        if (eAPI?.writeFile && project?.name && data.target_file && data.new_content) {
          eAPI.writeFile(project.name, data.target_file, data.new_content).catch(() => {})
        }
      }
      if (data.diff_id) { loadPendingDiffs(); setShowDiffPanel(true) }
      return
    }
    if (data.type === 'agent_job_done') {
      loadFiles()
      loadPendingDiffs()
      setTimeout(() => setActiveJobs(prev => { const n = { ...prev }; delete n[data.job_id]; return n }), 30000); return
    }
    if (data.type === 'file_accepted') {
      loadFiles(); loadPendingDiffs()
      if (activeFileRef.current?.filename === data.filename) { setActiveContent(data.content || ''); setUnsaved(false) }; return
    }
    if (data.type === 'file_rejected') {
      loadFiles(); loadPendingDiffs()
      if (data.reverted && activeFileRef.current?.filename === data.filename) {
        if (data.content) { setActiveContent(data.content); setUnsaved(false) }
        else { setActiveFile(null); setActiveContent(''); setUnsaved(false) }
      }
      return
    }
    if (data.type === 'memory_update') {
      setFiles(prev => {
        const exists = prev.find(f => f.filename === data.filename)
        if (exists) return prev.map(f => f.filename === data.filename ? { ...f, content: data.content } : f)
        return [...prev, { id: `memory-${Date.now()}`, filename: data.filename, content: data.content, language: 'markdown' }]
      })
      return
    }
    if (data.type === 'agent_no_key') { setNoKeyBanner({ provider: data.provider, key_url: data.key_url, model: data.model }); return }
    if (data.type === 'agent_error') {
      setMessages(prev => [...prev, { id: `err-${Date.now()}`, author_name: 'System', content: data.error, is_agent: false, timestamp: ts, type: 'agent_error' }]); return
    }
  }

  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: 'smooth' }) }, [messages, agentTyping, agentRuns])

  function sendMessage() {
    const content = input.trim()
    if (!content || !wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return
    const isDesktop = Boolean((window as any).electronAPI?.isDesktop)
    wsRef.current.send(JSON.stringify({
      type: 'message',
      content,
      mode: agentMode,
      invoke_agent: agentMode !== 'chat',
      client_context: { is_desktop: isDesktop },
    }))
    setInput(''); inputRef.current?.focus()
  }

  async function cancelAgentJob(jobId: string) {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'cancel_agent_job', job_id: jobId }))
    }
    if (id) {
      api.post(`/projects/${id}/jobs/${jobId}/cancel`).catch(() => {})
    }
  }

  async function resolveApproval(approvalId: string, approved: boolean) {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'agent_approval_response', approval_id: approvalId, approved }))
    } else if (id) {
      await api.post(`/projects/${id}/approvals/${approvalId}/resolve`, { approved }).catch(() => {})
    }
  }

  async function toggleJobHistory() {
    const next = !showJobHistory
    setShowJobHistory(next)
    if (next && id) {
      try {
        const r = await api.get(`/projects/${id}/jobs`)
        setJobHistory(r.data || [])
      } catch {}
    }
  }

  function handleKey(e: React.KeyboardEvent) {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMessage() }
  }

  async function updateModel(model: string) {
    setMyModel(model)
    await api.patch(`/projects/${id}/model`, { model })
  }

  function renderModelSelector(showIcon = false) {
    const availableModels = models.filter(m => m.available)
    const hasCurrentInList = availableModels.some(m => m.id === myModel)
    const labels: Record<string, string> = {
      groq: '⚡ Groq (Fast)',
      openai: '🟢 OpenAI',
      anthropic: '🟣 Anthropic',
      google: '🔵 Google',
      ollama: '🖥️ Ollama (Local)',
    }

    return (
      <>
        <div style={{
          display: 'flex', alignItems: 'center', justifyContent: 'space-between',
          fontFamily: 'var(--font-mono)', fontWeight: 700,
          color: 'var(--text-dim)', fontSize: 11, marginBottom: 6
        }}>
          <span>
            {showIcon && <Bot size={11} style={{ display: 'inline', marginRight: 4 }} />}
            MY MODEL
          </span>
          <button
            onClick={fetchModels}
            disabled={modelsLoading}
            title="Refresh available models"
            style={{
              background: 'none', border: 'none', cursor: 'pointer',
              color: 'var(--text-dim)', padding: 2, opacity: modelsLoading ? 0.5 : 1,
              fontSize: 11,
            }}
          >
            {modelsLoading ? '⏳' : '↻'}
          </button>
        </div>
        <select
          value={myModel}
          onChange={e => updateModel(e.target.value)}
          style={{
            width: '100%', background: 'var(--bg3)', border: '1px solid var(--border)',
            borderRadius: 6, padding: '6px 8px', color: 'var(--text)', fontSize: 12,
            fontFamily: 'var(--font-mono)', outline: 'none', cursor: 'pointer',
          }}
        >
          {!hasCurrentInList && (
            <option value={myModel}>{modelName(myModel, models)}</option>
          )}
          {(['groq', 'openai', 'anthropic', 'google', 'ollama'] as const).map(provider => {
            const providerModels = availableModels.filter(m => m.provider === provider)
            if (providerModels.length === 0) return null
            return (
              <optgroup key={provider} label={labels[provider]}>
                {providerModels.map(m => (
                  <option key={m.id} value={m.id}>
                    {m.name}{(m as any).source === 'live' ? ' ✓' : ''}
                  </option>
                ))}
              </optgroup>
            )
          })}
        </select>
        <div style={{ fontSize: 10, color: 'var(--text-dim)', marginTop: 4, fontFamily: 'var(--font-mono)' }}>
          {modelsLoading
            ? 'Fetching from APIs...'
            : modelsSource === 'live'
              ? `${availableModels.length} models available`
              : 'Add API keys in Profile to unlock more models'
          }
        </div>
      </>
    )
  }

  function copyInvite() {
    if (project) { navigator.clipboard.writeText(project.invite_code); setCopied(true); setTimeout(() => setCopied(false), 2000) }
  }

  async function downloadProject() {
    if (!project || !token) return
    const res = await fetch(`${API_BASE_URL}/projects/${id}/download`, { headers: { Authorization: `Bearer ${token}` } })
    if (!res.ok) return
    const blob = await res.blob()
    const url  = URL.createObjectURL(blob)
    const a    = document.createElement('a')
    a.href = url; a.download = `${project.name}.zip`; a.click()
    URL.revokeObjectURL(url)
  }

  async function acceptDiff(diffId: string) {
    if (!id) return
    setDiffLoading(diffId)
    try {
      const r = await api.post(`/projects/${id}/diffs/${diffId}/accept`)
      wsRef.current?.send(JSON.stringify({ type: 'diff_accepted', diff_id: diffId, file_id: r.data.file_id, filename: r.data.filename, content: r.data.content }))
      setPendingDiffs(prev => prev.filter(d => d.id !== diffId))
      await loadFiles()
      if (activeFile?.filename === r.data.filename) { setActiveContent(r.data.content); setUnsaved(false) }
      if (reviewDiffId === diffId) setReviewDiffId(null)
      const eAPI = (window as any).electronAPI
      if (eAPI?.isDesktop && project?.name) {
        eAPI.writeFile(project.name, r.data.filename, r.data.content).catch((err: any) => {
          console.warn('[file-sync] Failed to write file to disk:', err)
        })
      }
    } finally { setDiffLoading(null) }
  }

  async function rejectDiff(diffId: string) {
    if (!id) return
    setDiffLoading(diffId)
    try {
      const r = await api.post(`/projects/${id}/diffs/${diffId}/reject`)
      const targetFilename = pendingDiffs.find(d => d.id === diffId)?.filename
      wsRef.current?.send(JSON.stringify({
        type: 'diff_rejected',
        diff_id: diffId,
        filename: targetFilename,
        reverted: r.data?.reverted,
        content: r.data?.content || '',
      }))
      setPendingDiffs(prev => prev.filter(d => d.id !== diffId))
      if (r.data?.reverted) {
        await loadFiles()
        if (activeFile?.filename === targetFilename) {
          if (r.data.content) { setActiveContent(r.data.content); setUnsaved(false) }
          else { setActiveFile(null); setActiveContent(''); setUnsaved(false) }
        }
        const eAPI = (window as any).electronAPI
        if (eAPI?.isDesktop && project?.name && targetFilename) {
          if (r.data.content) eAPI.writeFile(project.name, targetFilename, r.data.content).catch(() => {})
          else eAPI.deleteFile(project.name, targetFilename).catch(() => {})
        }
      }
      if (reviewDiffId === diffId) setReviewDiffId(null)
    } finally { setDiffLoading(null) }
  }

  const reviewDiff = pendingDiffs.find(d => d.id === reviewDiffId)

  // ── Render ─────────────────────────────────────────────────────────────────
  return (
    <div style={{ display: 'flex', height: '100vh', overflow: 'hidden', background: 'var(--bg)' }}>

      {/* ── Left: Project sidebar ─────────────────────────────────────────── */}
      <div style={{ width: sidebar.size, background: 'var(--bg1)', borderRight: '1px solid var(--border)', display: 'flex', flexDirection: 'column', flexShrink: 0, overflow: 'hidden' }}>
        <div style={{ padding: '12px 12px 8px', borderBottom: '1px solid var(--border)' }}>
          <button className="btn btn-ghost btn-sm" onClick={() => navigate('/dashboard')}>
            <ArrowLeft size={13} /> Back
          </button>
          {project && (
            <div style={{ marginTop: 10 }}>
              <div style={{ fontWeight: 700, fontSize: 14, marginBottom: 2 }}>{project.name}</div>
              <div style={{ fontSize: 11, color: 'var(--text-dim)', marginBottom: 8 }}>{project.description}</div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <code style={{ flex: 1, fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--text-muted)', background: 'var(--bg2)', padding: '4px 7px', borderRadius: 4, border: '1px solid var(--border)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{project.invite_code}</code>
                <button style={{ background: 'var(--bg2)', border: '1px solid var(--border)', borderRadius: 4, padding: '4px 6px', cursor: 'pointer', color: 'var(--text-muted)' }} onClick={copyInvite}>
                  {copied ? <Check size={11} color="var(--green)" /> : <Copy size={11} />}
                </button>
                <button style={{ background: 'var(--bg2)', border: '1px solid var(--border)', borderRadius: 4, padding: '4px 6px', cursor: 'pointer', color: 'var(--text-muted)' }} onClick={downloadProject} title="Download project as ZIP">
                  <Download size={11} />
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Nav tabs */}
        <div style={{ display: 'flex', borderBottom: '1px solid var(--border)' }}>
          {(['chat', 'members'] as Panel[]).map(p => (
            <button key={p} onClick={() => setActivePanel(p)} style={{ flex: 1, padding: '8px 0', fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', background: 'none', border: 'none', cursor: 'pointer', color: activePanel === p ? 'var(--accent)' : 'var(--text-dim)', borderBottom: activePanel === p ? '2px solid var(--accent)' : '2px solid transparent', fontFamily: 'var(--font-mono)' }}>
              {p}
            </button>
          ))}
        </div>

        {activePanel === 'members' && project && (
          <div style={{ padding: 12, overflow: 'auto', flex: 1 }}>
            <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-dim)', textTransform: 'uppercase', letterSpacing: '0.07em', marginBottom: 8, fontFamily: 'var(--font-mono)' }}>
              <Users size={11} style={{ display: 'inline', marginRight: 4 }} /> {project.members.length} Members
            </div>
            {project.members.map(m => (
              <div key={m.id} style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
                <div style={{ width: 26, height: 26, borderRadius: '50%', background: m.avatar_color, display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 11, fontWeight: 700, color: '#fff', flexShrink: 0 }}>
                  {m.username[0].toUpperCase()}
                </div>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontSize: 12, fontWeight: 600 }}>{m.username}{m.id === user?.id && <span style={{ marginLeft: 4, fontSize: 10, background: 'var(--accent-dim)', color: 'var(--accent)', padding: '1px 4px', borderRadius: 3 }}>you</span>}</div>
                  <div style={{ fontSize: 10, color: 'var(--text-dim)', fontFamily: 'var(--font-mono)' }}>{modelName(m.model, models)}</div>
                </div>
              </div>
            ))}
            <div style={{ marginTop: 16, borderTop: '1px solid var(--border)', paddingTop: 12 }}>
              {renderModelSelector(true)}
            </div>
          </div>
        )}

        {activePanel === 'chat' && (
          <div style={{ padding: 12, fontSize: 11, color: 'var(--text-dim)', flex: 1, overflow: 'auto' }}>
            <div style={{ fontFamily: 'var(--font-mono)', marginBottom: 6 }}>Agent commands:</div>
            {['@agent create a new utils.py', '@agent modify main.py to add logging', '@agent explain how auth works'].map(ex => (
              <div key={ex} style={{ marginBottom: 4, padding: '4px 6px', background: 'var(--bg2)', borderRadius: 4, cursor: 'pointer', fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--text-muted)' }} onClick={() => { setInput(ex); inputRef.current?.focus() }}>
                {ex}
              </div>
            ))}
            <div style={{ marginTop: 14 }}>
              {renderModelSelector(false)}
            </div>
          </div>
        )}
      </div>

      {/* ── Resize handle: sidebar | middle ─────────────────────────────────── */}
      <ResizeHandle direction="horizontal" onMouseDown={sidebar.handleMouseDown} />

      {/* ── Middle: File tree + Editor ──────────────────────────────────────── */}
      <div style={{ flex: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden', minWidth: 0 }}>

        {/* File tree header */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '8px 12px', background: 'var(--bg1)', borderBottom: '1px solid var(--border)', flexShrink: 0 }}>
          <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-dim)', textTransform: 'uppercase', letterSpacing: '0.07em', fontFamily: 'var(--font-mono)', flex: 1 }}>
            Explorer
          </span>
          {pendingDiffs.length > 0 && (
            <button
              className="btn btn-sm"
              style={{ background: 'var(--amber-dim)', color: 'var(--amber)', border: '1px solid #fbbf2433', fontSize: 11 }}
              onClick={() => setShowDiffPanel(p => !p)}
            >
              {pendingDiffs.length} pending diff{pendingDiffs.length !== 1 ? 's' : ''}
            </button>
          )}
          <button className="btn btn-icon btn-ghost btn-sm" title="New file" onClick={() => setTriggerRootCreate({ type: 'file' })}><FilePlus size={13} /></button>
          <button className="btn btn-icon btn-ghost btn-sm" title="New folder" onClick={() => setTriggerRootCreate({ type: 'folder' })}><FolderPlus size={13} /></button>
        </div>

        {/* File limit bar */}
        {fileLimits && (
          <div style={{ padding: '6px 12px', background: 'var(--bg1)', borderBottom: '1px solid var(--border)', flexShrink: 0 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
              <span style={{ fontSize: 10, color: 'var(--text-dim)', fontFamily: 'var(--font-mono)' }}>
                {fileLimits.file_count}/{fileLimits.max_files} files · {fileLimits.max_kb}KB max · <span style={{ color: fileLimits.tier === 'free' ? 'var(--accent)' : 'var(--green)', fontWeight: 700 }}>{fileLimits.tier}</span>
              </span>
            </div>
            <div style={{ height: 3, background: 'var(--bg3)', borderRadius: 2, overflow: 'hidden' }}>
              <div style={{
                height: '100%', borderRadius: 2, transition: 'width 0.3s',
                width: `${Math.min(100, (fileLimits.file_count / fileLimits.max_files) * 100)}%`,
                background: fileLimits.file_count >= fileLimits.max_files ? 'var(--red)' :
                            fileLimits.file_count >= fileLimits.max_files * 0.8 ? 'var(--accent)' : 'var(--green)'
              }} />
            </div>
          </div>
        )}

        {/* File tree + Editor row */}
        <div style={{ flex: 1, display: 'flex', overflow: 'hidden', minHeight: 0 }}>

          {/* File tree */}
          <div style={{ width: filetree.size, background: 'var(--bg1)', borderRight: '1px solid var(--border)', overflow: 'auto', flexShrink: 0 }}>
            <FileTree
              files={files}
              activeFileId={activeFile?.id}
              pendingDiffFilenames={pendingDiffs.map(d => d.filename)}
              onOpenFile={openFile}
              onDeleteFile={deleteFile}
              onCreateFile={async (path) => {
                if (!id) return
                await api.post(`/projects/${id}/files`, { filename: path, content: '' })
                loadFiles()
              }}
              onCreateFolder={async (path) => {
                if (!id) return
                await api.post(`/projects/${id}/folders`, { folder_path: path })
                loadFiles()
              }}
              onRenameFile={async (file, newName) => {
                if (!id) return
                await api.patch(`/projects/${id}/files/${file.id}/rename`, { new_filename: newName })
                loadFiles()
                if (activeFile?.id === file.id) {
                  setActiveFile(prev => prev ? { ...prev, filename: newName } : prev)
                }
              }}
              triggerRootCreate={triggerRootCreate}
              onRootCreateDone={() => setTriggerRootCreate(null)}
              renamingFileId={renamingFileId}
              onRenameDone={() => setRenamingFileId(null)}
            />
          </div>

          {/* Resize handle: file tree | editor */}
          <ResizeHandle direction="horizontal" onMouseDown={filetree.handleMouseDown} />

          {/* Editor area */}
          <div style={{ flex: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden', minWidth: 0 }}>
            {activeFile ? (
              <>
                {/* Editor header */}
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '6px 10px', background: 'var(--bg2)', borderBottom: '1px solid var(--border)', flexShrink: 0, minWidth: 0 }}>
                  <span style={{ fontSize: 12, color: 'var(--text-muted)', fontFamily: 'var(--font-mono)', flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', minWidth: 0 }}>
                    {langIcon(activeFile.language)} {activeFile.filename}
                    {unsaved && <span style={{ marginLeft: 6, color: 'var(--amber)', fontSize: 11 }}>●</span>}
                  </span>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 4, flexShrink: 0 }}>
                    <button className="btn btn-icon btn-ghost btn-sm" title="Version history" onClick={loadVersions}><History size={13} /></button>
                    <button className="btn btn-sm btn-ghost" onClick={saveFile} disabled={!unsaved} style={{ opacity: unsaved ? 1 : 0.4, padding: '3px 8px', fontSize: 11 }}>Save</button>
                    <button
                      style={{ padding: '3px 8px', fontSize: 11, background: running ? 'var(--bg3)' : '#238636', color: running ? 'var(--text-dim)' : '#fff', border: 'none', borderRadius: 5, cursor: 'pointer', fontFamily: 'var(--font-display)', fontWeight: 600, display: 'flex', alignItems: 'center', gap: 4, whiteSpace: 'nowrap' }}
                      onClick={runFile} disabled={running} title="Run file"
                    >
                      {running ? '⏳' : '▶'} {running ? 'Running' : 'Run'}
                    </button>
                    <button
                      style={{ padding: '3px 8px', fontSize: 11, background: showTerminal ? 'var(--bg3)' : 'var(--bg)', color: 'var(--text-muted)', border: '1px solid var(--border)', borderRadius: 5, cursor: 'pointer', fontFamily: 'var(--font-display)', whiteSpace: 'nowrap' }}
                      onClick={() => setShowTerminal(p => !p)} title="Toggle terminal"
                    >⬛ Terminal</button>
                  </div>
                </div>

                {/* Version history panel */}
                {showVersions && (
                  <div style={{ background: 'var(--bg2)', borderBottom: '1px solid var(--border)', padding: 10, maxHeight: 180, overflow: 'auto', flexShrink: 0 }}>
                    <div style={{ display: 'flex', alignItems: 'center', marginBottom: 8 }}>
                      <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-dim)', fontFamily: 'var(--font-mono)', flex: 1 }}>VERSION HISTORY</span>
                      <button style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-dim)' }} onClick={() => setShowVersions(false)}><X size={12} /></button>
                    </div>
                    {versions.length === 0 ? (
                      <div style={{ fontSize: 12, color: 'var(--text-dim)' }}>No versions saved yet.</div>
                    ) : versions.map(v => (
                      <div key={v.id} style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
                        <span style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--text-muted)', flex: 1 }}>
                          {new Date(v.created_at).toLocaleString()} — {v.message || 'saved'} <span style={{ color: 'var(--text-dim)' }}>by {v.saved_by}</span>
                        </span>
                        <button className="btn btn-icon btn-ghost btn-sm" title="Restore" onClick={() => rollback(v.id)}><RotateCcw size={11} /></button>
                      </div>
                    ))}
                  </div>
                )}

                {/* Monaco Editor */}
                <div style={{ flex: 1, overflow: 'hidden', minHeight: 0 }}>
                  <Editor
                    height="100%"
                    language={activeFile.language}
                    value={activeContent}
                    theme="vs-dark"
                    onMount={(editor) => { monacoRef.current = editor }}
                    onChange={v => { setActiveContent(v || ''); setUnsaved(true) }}
                    options={{
                      fontSize: 13,
                      fontFamily: 'JetBrains Mono, monospace',
                      minimap: { enabled: false },
                      scrollBeyondLastLine: false,
                      lineNumbers: 'on',
                      wordWrap: 'on',
                      tabSize: 2,
                      padding: { top: 12 },
                    }}
                  />
                </div>
              </>
            ) : (
              <div style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', color: 'var(--text-dim)', gap: 12 }}>
                <span style={{ fontSize: 40 }}>⬡</span>
                <div style={{ textAlign: 'center', fontSize: 13 }}>
                  Select a file to edit, or ask<br />
                  <code style={{ color: 'var(--accent)', fontFamily: 'var(--font-mono)' }}>@agent create a new file</code> in chat
                </div>
                <button
                  style={{ marginTop: 8, padding: '6px 14px', fontSize: 11, background: showTerminal ? 'var(--bg3)' : 'var(--bg)', color: 'var(--text-muted)', border: '1px solid var(--border)', borderRadius: 5, cursor: 'pointer', fontFamily: 'var(--font-display)', whiteSpace: 'nowrap', display: 'flex', alignItems: 'center', gap: 5 }}
                  onClick={() => setShowTerminal(p => !p)} title="Toggle terminal"
                >⬛ {showTerminal ? 'Hide' : 'Open'} Terminal</button>
              </div>
            )}
          </div>
        </div>

        {/* Diff panel — resizable vertical */}
        {showDiffPanel && pendingDiffs.length > 0 && (
          <>
            <ResizeHandle direction="vertical" onMouseDown={diffPanel.handleMouseDown} />
            <div style={{ height: diffPanel.size, background: 'var(--bg1)', overflow: 'auto', flexShrink: 0 }}>
              <div style={{ display: 'flex', alignItems: 'center', padding: '8px 12px', borderBottom: '1px solid var(--border)', position: 'sticky', top: 0, background: 'var(--bg1)', zIndex: 1 }}>
                <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--amber)', textTransform: 'uppercase', letterSpacing: '0.07em', fontFamily: 'var(--font-mono)', flex: 1 }}>
                  Pending Diffs ({pendingDiffs.length})
                </span>
                <button style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-dim)' }} onClick={() => setShowDiffPanel(false)}><X size={13} /></button>
              </div>
              <div style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 10 }}>
                {pendingDiffs.map(d => (
                  <DiffViewer
                    key={d.id}
                    diffText={d.diff_text}
                    filename={d.filename}
                    linesAdded={d.lines_added}
                    linesRemoved={d.lines_removed}
                    riskLevel={d.risk_level as any}
                    onAccept={() => acceptDiff(d.id)}
                    onReject={() => rejectDiff(d.id)}
                    loading={diffLoading === d.id}
                  />
                ))}
              </div>
            </div>
          </>
        )}

        {/* Terminal panel — resizable vertical */}
        {showTerminal && (
          <>
            <ResizeHandle direction="vertical" onMouseDown={terminal.handleMouseDown} />
            <div style={{ height: terminal.size, flexShrink: 0, overflow: 'hidden' }}>
              <Terminal
                projectId={id!}
                projectName={project?.name}
                cwd={projectCwd}
                show={showTerminal}
                onClose={() => setShowTerminal(false)}
                runOutput={runOutput}
                running={running}
                activeFilename={activeFile?.filename}
              />
            </div>
          </>
        )}
      </div>

      {/* ── Resize handle: middle | chat ─────────────────────────────────────── */}
      <ResizeHandle direction="horizontal" onMouseDown={chat.handleMouseDown} />

      {/* ── Right: Chat panel ────────────────────────────────────────────────── */}
      <div style={{ width: chat.size, background: 'var(--bg1)', display: 'flex', flexDirection: 'column', flexShrink: 0, overflow: 'hidden' }}>

        {/* Chat header */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '10px 14px', borderBottom: '1px solid var(--border)', flexShrink: 0, gap: 8 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
            <div style={{ width: 7, height: 7, borderRadius: '50%', background: connected ? 'var(--green)' : 'var(--red)', flexShrink: 0 }} />
            <span style={{ fontWeight: 700, fontSize: 14, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}># {project?.name || '...'}</span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexShrink: 0 }}>
            <button
              onClick={toggleJobHistory}
              title="Execution History"
              style={{
                display: 'inline-flex', alignItems: 'center', gap: 4,
                background: showJobHistory ? 'var(--accent-dim)' : 'var(--bg2)',
                border: `1px solid ${showJobHistory ? 'var(--accent)' : 'var(--border)'}`,
                color: showJobHistory ? 'var(--accent)' : 'var(--text-muted)',
                borderRadius: 5, padding: '3px 7px', fontSize: 10, fontFamily: 'var(--font-mono)', cursor: 'pointer',
              }}
            >
              <History size={11} /> History
            </button>
            <span style={{ fontSize: 11, color: 'var(--text-dim)', fontFamily: 'var(--font-mono)' }}>{connected ? 'live' : 'offline'}</span>
          </div>
        </div>

        {/* Execution History Drawer */}
        {showJobHistory && (
          <div style={{ maxHeight: 200, overflowY: 'auto', borderBottom: '1px solid var(--border)', background: 'var(--bg2)', padding: '8px 12px', display: 'flex', flexDirection: 'column', gap: 6, flexShrink: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: 10, fontFamily: 'var(--font-mono)', fontWeight: 700, color: 'var(--text-dim)' }}>
              <span>RECENT AGENT RUNS ({jobHistory.length})</span>
              <button onClick={() => setShowJobHistory(false)} style={{ background: 'none', border: 'none', color: 'var(--text-dim)', cursor: 'pointer', padding: 0 }}><X size={12} /></button>
            </div>
            {jobHistory.length === 0 ? (
              <div style={{ fontSize: 11, color: 'var(--text-dim)' }}>No execution runs yet.</div>
            ) : (
              jobHistory.map(j => (
                <div key={j.id} style={{ background: 'var(--bg1)', border: '1px solid var(--border)', borderRadius: 6, padding: '6px 8px', fontSize: 11 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                    <span style={{ fontFamily: 'var(--font-mono)', fontSize: 9, padding: '1px 4px', borderRadius: 3, background: 'var(--bg3)', color: 'var(--text-muted)', textTransform: 'uppercase' }}>{j.mode || 'agent'}</span>
                    <span style={{ fontWeight: 600, color: 'var(--text)', flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{j.instruction}</span>
                    <span style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: j.status === 'done' ? 'var(--green)' : j.status === 'failed' ? 'var(--red)' : 'var(--amber)' }}>{j.status}</span>
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {/* No API key banner */}
        {noKeyBanner && (
          <div style={{ background: '#f0a50015', borderBottom: '1px solid #f0a50040', padding: '10px 14px', flexShrink: 0 }}>
            <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
              <span style={{ fontSize: 16, flexShrink: 0 }}>⚠️</span>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--amber)', marginBottom: 3 }}>
                  No {noKeyBanner.provider.charAt(0).toUpperCase() + noKeyBanner.provider.slice(1)} API key
                </div>
                <div style={{ fontSize: 12, color: 'var(--text-muted)', lineHeight: 1.5 }}>
                  The agent needs your API key to run. Get a free key at{' '}
                  <a href={noKeyBanner.key_url} target="_blank" rel="noopener noreferrer"
                     style={{ color: 'var(--accent)', textDecoration: 'none', fontWeight: 600 }}>
                    {noKeyBanner.key_url.replace('https://', '')}
                  </a>
                  {' '}then save it in{' '}
                  <button
                    onClick={() => navigate('/profile')}
                    style={{ background: 'none', border: 'none', padding: 0, color: 'var(--accent)', fontWeight: 600, fontSize: 12, cursor: 'pointer', fontFamily: 'inherit' }}
                  >
                    Profile → API Keys →
                  </button>
                </div>
              </div>
              <button onClick={() => setNoKeyBanner(null)} style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-dim)', padding: 0, flexShrink: 0 }}>
                <X size={13} />
              </button>
            </div>
          </div>
        )}

        {/* Messages */}
        <div style={{ flex: 1, overflow: 'auto', padding: '16px 12px', display: 'flex', flexDirection: 'column', gap: 14 }}>
          {messages.length === 0 && (
            <div style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 10, color: 'var(--text-dim)', textAlign: 'center', padding: 24 }}>
              <span style={{ fontSize: 36 }}>⬡</span>
              <p style={{ fontSize: 13 }}>Start coding together.<br />Use <code style={{ color: 'var(--accent)', fontFamily: 'var(--font-mono)' }}>@agent</code> to invoke AI.</p>
            </div>
          )}

          {messages.map(msg => {
            if (msg.type === 'system') {
              return <div key={msg.id} style={{ textAlign: 'center', fontSize: 11, color: 'var(--text-dim)', fontFamily: 'var(--font-mono)', padding: '2px 0' }}>{msg.content}</div>
            }
            if (msg.type === 'agent_error') {
              return (
                <div key={msg.id} style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}>
                  <div style={{ width: 26, height: 26, borderRadius: 7, background: '#ef444422', border: '1px solid #ef444444', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0, marginTop: 1 }}>
                    <Bot size={13} color="#ef4444" />
                  </div>
                  <div style={{ flex: 1, background: '#ef444411', border: '1px solid #ef444433', borderRadius: 7, padding: '8px 12px' }}>
                    <div style={{ fontSize: 11, fontWeight: 700, color: '#ef4444', marginBottom: 4 }}>Agent Error</div>
                    <div style={{ fontSize: 12, color: 'var(--text-muted)', lineHeight: 1.5 }}>{msg.content}</div>
                  </div>
                </div>
              )
            }
            if (msg._activityJobId) {
              const run = agentRuns[msg._activityJobId]
              if (!run) return null
              return (
                <AgentActivityPanel
                  key={msg.id}
                  run={run}
                  onOpenFile={openFileByPath}
                  onCancel={cancelAgentJob}
                  onResolveApproval={resolveApproval}
                  onOpenDiffs={() => setShowDiffPanel(true)}
                />
              )
            }
            if (msg._planMsg) {
              const { job_id, goal, username, avatarColor } = msg._planMsg
              const liveJob = activeJobs[job_id]
              const steps   = liveJob ? liveJob.steps : msg._planMsg.steps
              return (
                <AgentSteps
                  key={msg.id}
                  goal={goal}
                  steps={steps}
                  username={username}
                  avatarColor={avatarColor}
                  onReviewDiff={diffId => { setReviewDiffId(diffId); setShowDiffPanel(true) }}
                />
              )
            }

            const isMe   = msg.author_id === user?.id
            const member = project?.members.find(m => m.username === msg.author_name.replace("'s Agent", ''))
            const color  = msg.avatar_color || member?.avatar_color || '#6366f1'

            return (
              <div key={msg.id} style={{ display: 'flex', gap: 8 }}>
                {msg.is_agent ? (
                  <div style={{ width: 26, height: 26, borderRadius: 7, background: color + '22', border: `1px solid ${color}44`, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0, marginTop: 1 }}>
                    <Bot size={13} color={color} />
                  </div>
                ) : (
                  <div style={{ width: 26, height: 26, borderRadius: '50%', background: color, display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 11, fontWeight: 700, color: '#fff', flexShrink: 0, marginTop: 1 }}>
                    {msg.author_name[0]?.toUpperCase()}
                  </div>
                )}
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 3 }}>
                    <span style={{ fontSize: 12, fontWeight: 700, color: msg.is_agent ? 'var(--purple)' : color }}>{msg.author_name}</span>
                    {msg.is_agent && msg.agent_model && <span className="tag tag-purple" style={{ fontSize: 10 }}>{modelName(msg.agent_model, models)}</span>}
                    <span style={{ fontSize: 10, color: 'var(--text-dim)', fontFamily: 'var(--font-mono)', marginLeft: 'auto' }}>{formatTime(msg.timestamp)}</span>
                  </div>
                  <div style={{ fontSize: 13, lineHeight: 1.55, color: 'var(--text)', whiteSpace: 'pre-wrap', wordBreak: 'break-word', ...(msg.is_agent ? { background: 'var(--bg2)', border: '1px solid #bc8cff22', borderRadius: 7, padding: '8px 12px' } : {}) }}>
                    {msg.is_agent ? renderMarkdown(msg.content) : msg.content}
                    {msg.is_agent && ((msg.created_files?.length || 0) > 0 || (msg.modified_files?.length || 0) > 0) && (
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8, paddingTop: 8, borderTop: '1px solid var(--border)' }}>
                        {Array.from(new Set([...(msg.created_files || []), ...(msg.modified_files || [])])).map(fp => (
                          <button
                            key={fp}
                            onClick={() => openFileByPath(fp)}
                            style={{
                              background: 'rgba(45,212,191,0.1)',
                              border: '1px solid rgba(45,212,191,0.28)',
                              color: 'var(--teal)',
                              borderRadius: 5,
                              padding: '2px 7px',
                              fontSize: 11,
                              fontFamily: 'var(--font-mono)',
                              cursor: 'pointer',
                            }}
                          >
                            {fp}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )
          })}

          {agentTyping && (
            <div style={{ display: 'flex', gap: 8 }}>
              <div style={{ width: 26, height: 26, borderRadius: 7, background: 'var(--accent-dim)', border: '1px solid var(--accent)44', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                <Bot size={13} color="var(--purple)" />
              </div>
              <div>
                <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--purple)', marginBottom: 3 }}>{agentTyping.username}'s Agent</div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 3, padding: '6px 0' }}>
                  <span className="typing-dot" /><span className="typing-dot" /><span className="typing-dot" />
                </div>
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        {/* Chat input */}
        <div style={{ display: 'flex', flexDirection: 'column', borderTop: '1px solid var(--border)', background: 'var(--bg1)', flexShrink: 0 }}>
          {/* Prominent Agent / Ask / Team Chat Mode Switcher */}
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '7px 12px 0', gap: 6 }}>
            <div style={{ display: 'inline-flex', background: 'var(--bg2)', border: '1px solid var(--border)', borderRadius: 7, padding: 2, gap: 2 }}>
              {([
                { id: 'agent', label: '⚡ Agent', desc: 'Autonomous coding' },
                { id: 'ask', label: '💬 Ask', desc: 'Read-only Q&A' },
                { id: 'chat', label: '👥 Chat', desc: 'Team chat' },
              ] as const).map(m => {
                const active = agentMode === m.id
                return (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() => setAgentMode(m.id)}
                    title={m.desc}
                    style={{
                      background: active ? (m.id === 'agent' ? 'var(--accent)' : 'var(--bg3)') : 'transparent',
                      color: active ? (m.id === 'agent' ? '#000' : 'var(--text)') : 'var(--text-dim)',
                      border: 'none',
                      borderRadius: 5,
                      padding: '3px 9px',
                      fontSize: 11,
                      fontWeight: active ? 700 : 500,
                      fontFamily: 'var(--font-mono)',
                      cursor: 'pointer',
                    }}
                  >
                    {m.label}
                  </button>
                )
              })}
            </div>
            <span style={{ fontSize: 10, color: 'var(--text-dim)', fontFamily: 'var(--font-mono)' }}>
              {agentMode === 'agent' ? 'Can edit & run' : agentMode === 'ask' ? 'Read-only' : 'Team only'}
            </span>
          </div>
          {noKeyBanner && (
            <div style={{ padding: '6px 12px 0' }}>
              <button
                onClick={() => navigate('/profile')}
                style={{ width: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6, padding: '7px 12px', background: 'var(--accent)', border: 'none', borderRadius: 7, color: '#000', fontWeight: 700, fontSize: 12, cursor: 'pointer', fontFamily: 'var(--font-display)' }}
              >
                <Zap size={13} /> Add API Key in Profile →
              </button>
            </div>
          )}
          <div style={{ display: 'flex', alignItems: 'flex-end', gap: 8, padding: 12 }}>
            <button
              style={{ background: 'var(--accent-dim)', border: '1px solid var(--accent)44', borderRadius: 7, padding: '8px', cursor: 'pointer', flexShrink: 0, display: 'flex', alignItems: 'center', justifyContent: 'center' }}
              title="Switch to Agent Mode"
              onClick={() => { setAgentMode('agent'); inputRef.current?.focus() }}
            >
              <Zap size={14} color="var(--accent)" />
            </button>
            <textarea
              ref={inputRef}
              style={{ flex: 1, background: 'var(--bg2)', border: '1px solid var(--border)', borderRadius: 7, padding: '8px 12px', color: 'var(--text)', fontSize: 13, resize: 'none', outline: 'none', fontFamily: 'var(--font-display)', lineHeight: 1.5, maxHeight: 140, transition: 'border-color 0.15s' }}
              placeholder={
                agentMode === 'agent'
                  ? 'Describe a coding task (e.g. Build a digital clock app in Python)...'
                  : agentMode === 'ask'
                    ? 'Ask a question about this codebase (read-only)...'
                    : 'Message teammates (or type @agent ...)'
              }
              value={input}
              onChange={e => setInput(e.target.value)}
              onKeyDown={handleKey}
              rows={1}
            />
            <button
              style={{ background: 'var(--accent)', border: 'none', borderRadius: 7, padding: '8px 10px', cursor: 'pointer', color: '#000', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0, opacity: input.trim() ? 1 : 0.4 }}
              onClick={sendMessage}
              disabled={!input.trim() || !connected}
            >
              <Send size={14} />
            </button>
          </div>
        </div>
      </div>

    </div>
  )
}
