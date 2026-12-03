import React, { useState } from 'react'
import {
  Activity,
  AlertTriangle,
  CheckCircle,
  ChevronDown,
  ChevronRight,
  Eye,
  FileCode,
  FileEdit,
  FilePlus,
  FlaskConical,
  Loader,
  ShieldAlert,
  Square,
  Terminal as TerminalIcon,
  Wrench,
  XCircle,
} from 'lucide-react'

export interface ActivityEvent {
  id: string
  type: string
  timestamp: string
  label: string
  detail?: string
  path?: string
  command?: string
  output?: string
  ok?: boolean
}

export interface PendingApproval {
  approval_id: string
  action_type: string
  tool: string
  arguments: Record<string, any>
  reason: string
  risk_level: string
}

export interface AgentPlanStep {
  step_number: number
  action: string
  target_file?: string
  description?: string
  status?: string
}

export interface AgentRun {
  job_id: string
  goal: string
  mode: 'agent' | 'ask'
  status: 'running' | 'awaiting_approval' | 'done' | 'failed' | 'cancelled'
  thinkingText?: string
  planSteps: AgentPlanStep[]
  events: ActivityEvent[]
  createdFiles: string[]
  modifiedFiles: string[]
  pendingApproval?: PendingApproval | null
  summary?: string
  error?: string
}

interface Props {
  run: AgentRun
  onOpenFile: (path: string) => void
  onCancel?: (jobId: string) => void
  onResolveApproval?: (approvalId: string, approved: boolean) => void
  onOpenDiffs?: () => void
}

function stripAnsi(text: string): string {
  // eslint-disable-next-line no-control-regex
  return text.replace(/\x1B\[[0-9;]*[A-Za-z]/g, '')
}

function eventIcon(type: string) {
  switch (type) {
    case 'file_read':
      return <Eye size={12} color="var(--text-dim)" />
    case 'file_created':
      return <FilePlus size={12} color="var(--green)" />
    case 'file_modified':
      return <FileEdit size={12} color="var(--teal)" />
    case 'command_started':
    case 'command_output':
      return <TerminalIcon size={12} color="var(--blue)" />
    case 'test_started':
    case 'test_completed':
      return <FlaskConical size={12} color="var(--purple)" />
    case 'error_detected':
    case 'task_failed':
      return <AlertTriangle size={12} color="var(--red)" />
    case 'correction_started':
      return <Wrench size={12} color="var(--amber)" />
    case 'approval_required':
      return <ShieldAlert size={12} color="var(--amber)" />
    case 'task_completed':
      return <CheckCircle size={12} color="var(--green)" />
    default:
      return <Activity size={12} color="var(--teal)" />
  }
}

export default function AgentActivityPanel({
  run,
  onOpenFile,
  onCancel,
  onResolveApproval,
  onOpenDiffs,
}: Props) {
  const [expanded, setExpanded] = useState(true)
  const [expandedOutputs, setExpandedOutputs] = useState<Record<string, boolean>>({})

  const isActive = run.status === 'running' || run.status === 'awaiting_approval'
  const statusBadge = {
    running: { label: 'Running', color: 'var(--teal)', bg: 'rgba(45,212,191,0.12)' },
    awaiting_approval: { label: 'Approval Needed', color: 'var(--amber)', bg: 'rgba(240,165,0,0.14)' },
    done: { label: 'Completed', color: 'var(--green)', bg: 'rgba(63,185,80,0.12)' },
    failed: { label: 'Failed', color: 'var(--red)', bg: 'rgba(248,81,73,0.12)' },
    cancelled: { label: 'Cancelled', color: 'var(--text-dim)', bg: 'var(--bg3)' },
  }[run.status]

  const allTouchedFiles = Array.from(new Set([...run.createdFiles, ...run.modifiedFiles]))

  return (
    <div
      style={{
        background: 'var(--bg2)',
        border: `1px solid ${isActive ? 'rgba(45,212,191,0.28)' : 'var(--border)'}`,
        borderRadius: 10,
        padding: 12,
        display: 'flex',
        flexDirection: 'column',
        gap: 10,
      }}
    >
      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <button
          onClick={() => setExpanded(e => !e)}
          style={{
            background: 'none',
            border: 'none',
            cursor: 'pointer',
            color: 'var(--text-dim)',
            padding: 0,
            display: 'flex',
            alignItems: 'center',
          }}
          title={expanded ? 'Collapse activity' : 'Expand activity'}
        >
          {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        </button>

        {isActive ? (
          <Loader size={13} color="var(--teal)" style={{ animation: 'spin 1s linear infinite', flexShrink: 0 }} />
        ) : run.status === 'done' ? (
          <CheckCircle size={13} color="var(--green)" style={{ flexShrink: 0 }} />
        ) : (
          <XCircle size={13} color={run.status === 'failed' ? 'var(--red)' : 'var(--text-dim)'} style={{ flexShrink: 0 }} />
        )}

        <span
          style={{
            fontSize: 12,
            fontWeight: 700,
            color: 'var(--text)',
            flex: 1,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
          title={run.goal}
        >
          {run.goal}
        </span>

        <span
          style={{
            fontSize: 10,
            fontFamily: 'var(--font-mono)',
            padding: '2px 6px',
            borderRadius: 4,
            background: 'var(--bg3)',
            color: 'var(--text-muted)',
            textTransform: 'uppercase',
          }}
        >
          {run.mode}
        </span>

        <span
          style={{
            fontSize: 10,
            fontFamily: 'var(--font-mono)',
            fontWeight: 700,
            padding: '2px 7px',
            borderRadius: 4,
            background: statusBadge.bg,
            color: statusBadge.color,
          }}
        >
          {statusBadge.label}
        </span>

        {isActive && onCancel && (
          <button
            onClick={() => onCancel(run.job_id)}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
              background: 'rgba(248,81,73,0.12)',
              border: '1px solid rgba(248,81,73,0.3)',
              color: 'var(--red)',
              borderRadius: 5,
              padding: '2px 7px',
              fontSize: 10,
              fontWeight: 700,
              cursor: 'pointer',
              fontFamily: 'var(--font-mono)',
            }}
            title="Cancel running task"
          >
            <Square size={9} fill="currentColor" /> Cancel
          </button>
        )}
      </div>

      {/* Live thinking status */}
      {isActive && run.thinkingText && (
        <div
          style={{
            fontSize: 11,
            fontFamily: 'var(--font-mono)',
            color: 'var(--teal)',
            background: 'rgba(45,212,191,0.06)',
            border: '1px solid rgba(45,212,191,0.16)',
            borderRadius: 6,
            padding: '5px 8px',
          }}
        >
          {run.thinkingText}
        </div>
      )}

      {/* Inline Approval Prompt (Category B) */}
      {run.pendingApproval && (
        <div
          style={{
            background: 'rgba(240,165,0,0.08)',
            border: '1px solid rgba(240,165,0,0.35)',
            borderRadius: 8,
            padding: 10,
            display: 'flex',
            flexDirection: 'column',
            gap: 8,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, fontWeight: 700, color: 'var(--amber)' }}>
            <ShieldAlert size={14} />
            Approval Required ({run.pendingApproval.action_type})
          </div>
          <div style={{ fontSize: 12, color: 'var(--text-muted)', lineHeight: 1.45 }}>
            {run.pendingApproval.reason}
          </div>
          <code
            style={{
              fontSize: 11,
              fontFamily: 'var(--font-mono)',
              background: 'var(--bg1)',
              border: '1px solid var(--border)',
              borderRadius: 5,
              padding: '5px 8px',
              color: 'var(--text)',
              wordBreak: 'break-word',
            }}
          >
            {run.pendingApproval.tool}({JSON.stringify(run.pendingApproval.arguments)})
          </code>
          {onResolveApproval && (
            <div style={{ display: 'flex', gap: 8 }}>
              <button
                className="btn btn-success btn-sm"
                onClick={() => onResolveApproval(run.pendingApproval!.approval_id, true)}
              >
                ✓ Approve & Continue
              </button>
              <button
                className="btn btn-danger btn-sm"
                onClick={() => onResolveApproval(run.pendingApproval!.approval_id, false)}
              >
                ✕ Reject
              </button>
            </div>
          )}
        </div>
      )}

      {expanded && (
        <>
          {/* Task Plan */}
          {run.planSteps.length > 0 && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
              <div style={{ fontSize: 10, fontFamily: 'var(--font-mono)', fontWeight: 700, color: 'var(--text-dim)', textTransform: 'uppercase' }}>
                Plan
              </div>
              {run.planSteps.map(step => (
                <div
                  key={step.step_number}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 6,
                    fontSize: 11,
                    color: 'var(--text-muted)',
                    padding: '3px 6px',
                    background: 'var(--bg1)',
                    borderRadius: 5,
                  }}
                >
                  <span style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--text-dim)' }}>
                    {String(step.step_number).padStart(2, '0')}
                  </span>
                  <span style={{ fontWeight: 600, color: 'var(--text)' }}>{step.description || step.action}</span>
                  {step.target_file && (
                    <button
                      onClick={() => onOpenFile(step.target_file!)}
                      style={{
                        marginLeft: 'auto',
                        background: 'rgba(45,212,191,0.08)',
                        border: '1px solid rgba(45,212,191,0.2)',
                        borderRadius: 4,
                        padding: '1px 5px',
                        fontSize: 10,
                        fontFamily: 'var(--font-mono)',
                        color: 'var(--teal)',
                        cursor: 'pointer',
                      }}
                    >
                      {step.target_file}
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}

          {/* Real-time Activity Timeline */}
          {run.events.length > 0 && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 4, maxHeight: 240, overflowY: 'auto' }}>
              <div style={{ fontSize: 10, fontFamily: 'var(--font-mono)', fontWeight: 700, color: 'var(--text-dim)', textTransform: 'uppercase' }}>
                Activity ({run.events.length})
              </div>
              {run.events.map(ev => {
                const cleanOut = ev.output ? stripAnsi(ev.output).trim() : ''
                const showOut = !!expandedOutputs[ev.id]
                return (
                  <div
                    key={ev.id}
                    style={{
                      background: 'var(--bg1)',
                      border: '1px solid var(--border)',
                      borderRadius: 6,
                      padding: '5px 8px',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 4,
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11 }}>
                      {eventIcon(ev.type)}
                      <span style={{ color: 'var(--text)', fontWeight: 500, flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {ev.label}
                      </span>
                      {ev.path && (
                        <button
                          onClick={() => onOpenFile(ev.path!)}
                          style={{
                            background: 'rgba(45,212,191,0.08)',
                            border: '1px solid rgba(45,212,191,0.2)',
                            borderRadius: 4,
                            padding: '1px 5px',
                            fontSize: 10,
                            fontFamily: 'var(--font-mono)',
                            color: 'var(--teal)',
                            cursor: 'pointer',
                            flexShrink: 0,
                          }}
                          title={`Open ${ev.path} in editor`}
                        >
                          {ev.path}
                        </button>
                      )}
                      {cleanOut && (
                        <button
                          onClick={() => setExpandedOutputs(prev => ({ ...prev, [ev.id]: !prev[ev.id] }))}
                          style={{
                            background: 'none',
                            border: 'none',
                            color: 'var(--blue)',
                            fontSize: 10,
                            fontFamily: 'var(--font-mono)',
                            cursor: 'pointer',
                            padding: 0,
                            flexShrink: 0,
                          }}
                        >
                          {showOut ? 'Hide output' : 'View output'}
                        </button>
                      )}
                    </div>
                    {ev.detail && (
                      <div style={{ fontSize: 10, color: 'var(--text-dim)', fontFamily: 'var(--font-mono)' }}>
                        {ev.detail}
                      </div>
                    )}
                    {cleanOut && showOut && (
                      <pre
                        style={{
                          margin: 0,
                          padding: '6px 8px',
                          background: '#0d1117',
                          color: '#e6edf3',
                          borderRadius: 5,
                          fontSize: 10,
                          fontFamily: 'var(--font-mono)',
                          maxHeight: 140,
                          overflow: 'auto',
                          whiteSpace: 'pre-wrap',
                          wordBreak: 'break-word',
                        }}
                      >
                        {cleanOut}
                      </pre>
                    )}
                  </div>
                )
              })}
            </div>
          )}

          {/* Created & Modified Files (clickable navigation into Monaco) */}
          {allTouchedFiles.length > 0 && (
            <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6, paddingTop: 4, borderTop: '1px solid var(--border)' }}>
              <span style={{ fontSize: 10, fontFamily: 'var(--font-mono)', color: 'var(--text-dim)', fontWeight: 700 }}>
                FILES:
              </span>
              {allTouchedFiles.map(fp => {
                const isNew = run.createdFiles.includes(fp)
                return (
                  <button
                    key={fp}
                    onClick={() => onOpenFile(fp)}
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 4,
                      background: isNew ? 'rgba(63,185,80,0.1)' : 'rgba(45,212,191,0.1)',
                      border: `1px solid ${isNew ? 'rgba(63,185,80,0.3)' : 'rgba(45,212,191,0.3)'}`,
                      color: isNew ? 'var(--green)' : 'var(--teal)',
                      borderRadius: 5,
                      padding: '2px 7px',
                      fontSize: 11,
                      fontFamily: 'var(--font-mono)',
                      cursor: 'pointer',
                    }}
                    title={`Open ${fp} in editor`}
                  >
                    <FileCode size={11} />
                    {fp}
                  </button>
                )
              })}
              {onOpenDiffs && (
                <button
                  onClick={onOpenDiffs}
                  style={{
                    marginLeft: 'auto',
                    background: 'rgba(96,165,250,0.1)',
                    border: '1px solid rgba(96,165,250,0.25)',
                    color: 'var(--blue)',
                    borderRadius: 5,
                    padding: '2px 8px',
                    fontSize: 10,
                    fontWeight: 600,
                    cursor: 'pointer',
                  }}
                >
                  Review Diffs
                </button>
              )}
            </div>
          )}

          {/* Error banner */}
          {run.status === 'failed' && run.error && (
            <div
              style={{
                fontSize: 11,
                fontFamily: 'var(--font-mono)',
                color: 'var(--red)',
                background: 'rgba(248,81,73,0.08)',
                border: '1px solid rgba(248,81,73,0.2)',
                borderRadius: 6,
                padding: '6px 8px',
              }}
            >
              {run.error}
            </div>
          )}
        </>
      )}
    </div>
  )
}
