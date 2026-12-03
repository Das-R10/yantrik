/**
 * electron/main.js
 * Yantrik Desktop — Main Process
 *
 * Responsibilities:
 *  1. Spawn the FastAPI backend as a child process
 *  2. Wait for it to be healthy (poll /api/health)
 *  3. Load the React frontend in a BrowserWindow
 *  4. Handle IPC for PTY (terminal) sessions
 *  5. Clean up backend on app quit
 */

'use strict'

const { app, BrowserWindow, ipcMain, shell, dialog, session, Menu } = require('electron')
const path = require('path')
const { spawn, execFile } = require('child_process')
const http = require('http')
const fs = require('fs')
const pty = require('node-pty')

// File sync — registers IPC handlers for local filesystem mirroring
const fileSync = require('./file-sync')

// ── Config ────────────────────────────────────────────────────────────────────

const BACKEND_PORT = 8000
const BACKEND_URL = `http://localhost:${BACKEND_PORT}`
const IS_DEV = process.env.NODE_ENV === 'development' || !app.isPackaged
const FRONTEND_URL = IS_DEV
  ? 'http://localhost:3000'          // Vite dev server
  : `${BACKEND_URL}`                 // FastAPI serves built dist

// ── State ─────────────────────────────────────────────────────────────────────

let mainWindow = null
let backendProc = null
let ptyProcesses = {}   // projectId → node-pty instance
let agentPtyProcs = {}  // execId → node-pty instance for autonomous agent commands

// ── Backend resolution ────────────────────────────────────────────────────────

/**
 * Returns the absolute path to the Python executable and the backend directory.
 * In dev: uses system python3 in the repo's backend/ folder.
 * In prod: uses the bundled Python inside resources/, or falls back to system Python.
 */
function resolveBackend() {
  if (IS_DEV) {
    const repoRoot = path.resolve(__dirname, '..')
    const backendDir = path.join(repoRoot, 'backend')
    const venvPython = process.platform === 'win32'
      ? path.join(backendDir, 'venv', 'Scripts', 'python.exe')
      : path.join(backendDir, 'venv', 'bin', 'python')
    const python = fs.existsSync(venvPython)
      ? venvPython
      : (process.platform === 'win32' ? 'python' : 'python3')
    return { python, backendDir }
  }

  // Packaged: resources/backend/ and resources/python/
  const resources = process.resourcesPath
  const backendDir = path.join(resources, 'backend')
  const bundledPython = process.platform === 'win32'
    ? path.join(resources, 'python', 'python.exe')
    : path.join(resources, 'python', 'bin', 'python3')

  // Use bundled Python if available, otherwise fall back to system Python
  const python = fs.existsSync(bundledPython) ? bundledPython : (process.platform === 'win32' ? 'python' : 'python3')
  return { python, backendDir }
}

// ── Backend lifecycle ─────────────────────────────────────────────────────────

function startBackend() {
  const { python, backendDir } = resolveBackend()

  console.log(`[backend] Starting with ${python} in ${backendDir}`)

  const env = {
    ...process.env,
    PYTHONUNBUFFERED: '1',
    // In packaged mode, point to the correct .env or use defaults
    PORT: String(BACKEND_PORT),
  }

  const useShell = process.platform === 'win32' && !path.isAbsolute(python)
  backendProc = spawn(python, ['-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', String(BACKEND_PORT)], {
    cwd: backendDir,
    env,
    shell: useShell,
  })

  backendProc.stdout.on('data', d => process.stdout.write(`[backend] ${d}`))
  backendProc.stderr.on('data', d => process.stderr.write(`[backend] ${d}`))

  backendProc.on('exit', (code, signal) => {
    console.log(`[backend] Exited — code=${code} signal=${signal}`)
    backendProc = null
    // If the window is still open, tell it the backend crashed
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send('backend:crashed', { code, signal })
    }
  })
}

function stopBackend() {
  if (!backendProc) return
  console.log('[backend] Stopping...')
  const proc = backendProc
  backendProc = null
  if (process.platform === 'win32' && proc.pid) {
    try {
      spawn('taskkill', ['/pid', String(proc.pid), '/T', '/F'], { stdio: 'ignore' })
      return
    } catch { }
  }
  try { proc.kill('SIGTERM') } catch { }
}

// ── Health polling ────────────────────────────────────────────────────────────

function waitForBackend(maxAttempts = 30, intervalMs = 1000) {
  return new Promise((resolve, reject) => {
    let attempts = 0
    let settled = false

    const check = () => {
      if (settled) return
      attempts++
      const req = http.get(`${BACKEND_URL}/api/health`, res => {
        res.resume()
        if (res.statusCode === 200) {
          if (!settled) {
            settled = true
            console.log(`[backend] Healthy after ${attempts} attempts`)
            resolve()
          }
        } else {
          retry()
        }
      })
      req.on('error', () => { if (!settled) retry() })
      req.setTimeout(800, () => {
        req.destroy()
        if (!settled) retry()
      })
    }

    const retry = () => {
      if (settled) return
      if (attempts >= maxAttempts) {
        settled = true
        reject(new Error(`Backend did not start after ${maxAttempts} attempts`))
        return
      }
      setTimeout(check, intervalMs)
    }

    check()
  })
}

// ── Window ────────────────────────────────────────────────────────────────────

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 900,
    minHeight: 600,
    titleBarStyle: process.platform === 'darwin' ? 'hiddenInset' : 'default',
    backgroundColor: '#0d1117',
    show: false,   // shown after backend is ready
    icon: path.join(__dirname, '..', 'public', 'logo.png'),
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      preload: path.join(__dirname, 'preload.js'),
      devTools: true,  // Enable DevTools for debugging (disable in production)
    },
  })

  // Pass main window reference to file-sync for sending watcher events
  fileSync.setMainWindow(mainWindow)

  // Setup debug logging
  setupDevToolsLogging()

  // Set security headers (CSP disabled for packaged app - backend serves content)
  // Note: CSP is handled by the backend in production
  mainWindow.webContents.session.webRequest.onHeadersReceived((details, callback) => {
    callback({
      responseHeaders: {
        ...details.responseHeaders,
        'X-Content-Type-Options': ['nosniff'],
        'X-Frame-Options': ['DENY'],
        'X-XSS-Protection': ['1; mode=block'],
        'Referrer-Policy': ['strict-origin-when-cross-origin']
      }
    })
  })

  // Open external links in the system browser
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url)
    return { action: 'deny' }
  })

  // Open DevTools with F12 for debugging
  mainWindow.webContents.on('before-input-event', (event, input) => {
    if (input.key === 'F12' && !input.control && !input.meta && !input.shift && !input.alt) {
      mainWindow.webContents.toggleDevTools()
    }
  })

  mainWindow.webContents.on('did-finish-load', () => {
    mainWindow.show()
  })

  mainWindow.on('closed', () => {
    mainWindow = null
    fileSync.setMainWindow(null)
  })
}

// ── Native menu ───────────────────────────────────────────────────────────────

function buildMenu() {
  const isMac = process.platform === 'darwin'

  const template = [
    // ── File ────────────────────────────────────────────────────────────────
    {
      label: 'File',
      submenu: [
        {
          label: 'New Project',
          accelerator: 'CmdOrCtrl+Shift+N',
          click: () => { mainWindow?.webContents.send('menu:new-project') }
        },
        { type: 'separator' },
        {
          label: 'Open Project Folder',
          accelerator: 'CmdOrCtrl+Shift+O',
          click: async () => {
            const result = await dialog.showOpenDialog(mainWindow, {
              title: 'Open Project Folder',
              properties: ['openDirectory'],
              buttonLabel: 'Select Folder'
            })
            if (!result.canceled && result.filePaths.length > 0) {
              const folderPath = result.filePaths[0]
              const folderName = path.basename(folderPath)

              // Show choice dialog
              const choice = await dialog.showMessageBox(mainWindow, {
                type: 'question',
                title: 'Open Folder',
                message: `Open "${folderName}"`,
                detail: 'How would you like to open this folder?',
                buttons: [
                  'Create New Project from Folder',
                  'Import Files into Current Project',
                  'Cancel'
                ],
                defaultId: 0,
                cancelId: 2,
              })

              if (choice.response === 0) {
                // New project — send to renderer to navigate to dashboard with prefill
                mainWindow?.webContents.send('menu:open-folder', {
                  action: 'new-project',
                  path: folderPath,
                  name: folderName
                })
              } else if (choice.response === 1) {
                // Import all files from folder into current project
                const importedFiles = []
                function readDirRecursive(dir, base = '') {
                  const entries = fs.readdirSync(dir, { withFileTypes: true })
                  for (const entry of entries) {
                    if (entry.name.startsWith('.') || entry.name === 'node_modules' || entry.name === '__pycache__') continue
                    const rel = base ? `${base}/${entry.name}` : entry.name
                    const abs = path.join(dir, entry.name)
                    if (entry.isDirectory()) {
                      readDirRecursive(abs, rel)
                    } else {
                      try {
                        const content = fs.readFileSync(abs, 'utf-8')
                        importedFiles.push({ filename: rel, content })
                      } catch { }  // skip binary files
                    }
                  }
                }
                readDirRecursive(folderPath)
                mainWindow?.webContents.send('menu:open-folder', {
                  action: 'import-files',
                  path: folderPath,
                  name: folderName,
                  files: importedFiles
                })
              }
              // response === 2: Cancel — do nothing
            }
          }
        },
        {
          label: 'Open File',
          accelerator: 'CmdOrCtrl+O',
          click: async () => {
            const result = await dialog.showOpenDialog(mainWindow, {
              title: 'Open File',
              properties: ['openFile'],
              filters: [
                { name: 'Code Files', extensions: ['py', 'js', 'ts', 'tsx', 'jsx', 'html', 'css', 'json', 'md', 'txt', 'yaml', 'yml', 'sh', 'rs', 'go', 'sql'] },
                { name: 'All Files', extensions: ['*'] }
              ]
            })
            if (!result.canceled && result.filePaths.length > 0) {
              const content = fs.readFileSync(result.filePaths[0], 'utf-8')
              mainWindow?.webContents.send('menu:open-file', {
                path: result.filePaths[0],
                filename: path.basename(result.filePaths[0]),
                content
              })
            }
          }
        },
        { type: 'separator' },
        {
          label: 'Save',
          accelerator: 'CmdOrCtrl+S',
          click: () => { mainWindow?.webContents.send('menu:save') }
        },
        {
          label: 'Save All',
          accelerator: 'CmdOrCtrl+Shift+S',
          click: () => { mainWindow?.webContents.send('menu:save-all') }
        },
        { type: 'separator' },
        {
          label: 'Export Project as ZIP',
          accelerator: 'CmdOrCtrl+E',
          click: async () => {
            const result = await dialog.showSaveDialog(mainWindow, {
              title: 'Export Project as ZIP',
              defaultPath: 'project.zip',
              filters: [{ name: 'ZIP Archive', extensions: ['zip'] }]
            })
            if (!result.canceled && result.filePath) {
              mainWindow?.webContents.send('menu:export-zip', { savePath: result.filePath })
            }
          }
        },
        { type: 'separator' },
        isMac ? { role: 'close' } : { label: 'Exit', accelerator: 'Alt+F4', role: 'quit' }
      ]
    },

    // ── Edit ────────────────────────────────────────────────────────────────
    {
      label: 'Edit',
      submenu: [
        { role: 'undo', accelerator: 'CmdOrCtrl+Z' },
        { role: 'redo', accelerator: 'CmdOrCtrl+Y' },
        { type: 'separator' },
        { role: 'cut', accelerator: 'CmdOrCtrl+X' },
        { role: 'copy', accelerator: 'CmdOrCtrl+C' },
        { role: 'paste', accelerator: 'CmdOrCtrl+V' },
        { role: 'selectAll', accelerator: 'CmdOrCtrl+A' },
        { type: 'separator' },
        {
          label: 'Find in File',
          accelerator: 'CmdOrCtrl+F',
          click: () => { mainWindow?.webContents.send('menu:find') }
        },
        {
          label: 'Find in Project',
          accelerator: 'CmdOrCtrl+Shift+F',
          click: () => { mainWindow?.webContents.send('menu:find-in-project') }
        },
      ]
    },

    // ── View ────────────────────────────────────────────────────────────────
    {
      label: 'View',
      submenu: [
        {
          label: 'Toggle Terminal',
          accelerator: 'CmdOrCtrl+`',
          click: () => { mainWindow?.webContents.send('menu:toggle-terminal') }
        },
        {
          label: 'Toggle Sidebar',
          accelerator: 'CmdOrCtrl+B',
          click: () => { mainWindow?.webContents.send('menu:toggle-sidebar') }
        },
        {
          label: 'Toggle Chat Panel',
          accelerator: 'CmdOrCtrl+Shift+C',
          click: () => { mainWindow?.webContents.send('menu:toggle-chat') }
        },
        { type: 'separator' },
        { role: 'zoomIn', accelerator: 'CmdOrCtrl+=' },
        { role: 'zoomOut', accelerator: 'CmdOrCtrl+-' },
        { role: 'resetZoom', accelerator: 'CmdOrCtrl+0' },
        { type: 'separator' },
        { role: 'togglefullscreen', accelerator: 'F11' },
        { type: 'separator' },
        {
          label: 'Developer Tools',
          accelerator: 'F12',
          click: () => { mainWindow?.webContents.toggleDevTools() }
        },
        {
          label: 'Reload',
          accelerator: 'CmdOrCtrl+R',
          click: () => { mainWindow?.webContents.reload() }
        }
      ]
    },

    // ── Window ──────────────────────────────────────────────────────────────
    {
      label: 'Window',
      submenu: [
        { role: 'minimize', accelerator: 'CmdOrCtrl+M' },
        { role: 'maximize' },
        { type: 'separator' },
        {
          label: 'Settings',
          accelerator: 'CmdOrCtrl+,',
          click: () => { mainWindow?.webContents.send('menu:open-settings') }
        },
        {
          label: 'Profile',
          accelerator: 'CmdOrCtrl+Shift+P',
          click: () => { mainWindow?.webContents.send('menu:open-profile') }
        },
        { type: 'separator' },
        isMac ? { role: 'front' } : { role: 'togglefullscreen' },
      ]
    },

    // ── Help ────────────────────────────────────────────────────────────────
    {
      label: 'Help',
      submenu: [
        {
          label: 'Documentation',
          click: () => { shell.openExternal('https://yantrik.com/docs') }
        },
        {
          label: 'Report a Bug',
          click: () => { shell.openExternal('https://github.com/yantrik/yantrik/issues') }
        },
        { type: 'separator' },
        {
          label: 'About Yantrik',
          click: () => {
            let version = '1.0.0'
            try { version = require('../package.json').version } catch { }
            dialog.showMessageBox(mainWindow, {
              type: 'info',
              title: 'About Yantrik',
              message: 'Yantrik',
              detail: `Version: ${version}\nA collaborative AI-powered IDE.\n\nBuilt with Electron + FastAPI + React.`,
              buttons: ['OK'],
              icon: path.join(__dirname, '..', 'public', 'logo.png')
            })
          }
        }
      ]
    }
  ]

  // On macOS, prepend the app menu
  if (isMac) {
    template.unshift({
      label: app.name,
      submenu: [
        { role: 'about' },
        { type: 'separator' },
        { role: 'services' },
        { type: 'separator' },
        { role: 'hide' },
        { role: 'hideOthers' },
        { role: 'unhide' },
        { type: 'separator' },
        { role: 'quit' }
      ]
    })
  }

  Menu.setApplicationMenu(Menu.buildFromTemplate(template))
}

async function loadApp() {
  try {
    console.log(`[main] Loading app from ${FRONTEND_URL}`)
    await mainWindow.loadURL(FRONTEND_URL)
    console.log('[main] App loaded successfully')
  } catch (err) {
    console.error('[main] Failed to load app:', err)
    dialog.showErrorBox('Failed to Load', `Could not load the application:\n\n${err.message}`)
  }
}

// Debug: Log console messages from the renderer
function setupDevToolsLogging() {
  mainWindow.webContents.on('console-message', (event, level, message, line, sourceId) => {
    const levels = ['debug', 'info', 'warn', 'error']
    console.log(`[renderer:${levels[level] || 'log'}] ${message}`)
  })

  mainWindow.webContents.on('did-fail-load', (event, errorCode, errorDescription) => {
    console.error('[main] Failed to load:', errorCode, errorDescription)
  })
}

// ── PTY / Terminal IPC ────────────────────────────────────────────────────────

/**
 * Each project gets one persistent PTY.
 * The renderer requests a session via ipcMain, sends input, and receives output.
 */

ipcMain.handle('pty:create', (event, { projectId, cwd }) => {
  if (ptyProcesses[projectId]) {
    // Already exists — just re-attach (renderer reconnected)
    return { ok: true, existed: true }
  }

  const shell = process.platform === 'win32' ? 'powershell.exe' : (process.env.SHELL || 'bash')
  const workDir = cwd || app.getPath('home')

  try {
    const ptyProc = pty.spawn(shell, [], {
      name: 'xterm-256color',
      cols: 80,
      rows: 24,
      cwd: workDir,
      env: { ...process.env, TERM: 'xterm-256color' },
    })

    ptyProcesses[projectId] = ptyProc

    ptyProc.onData(data => {
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.webContents.send(`pty:data:${projectId}`, data)
      }
    })

    ptyProc.onExit(({ exitCode }) => {
      console.log(`[pty] Project ${projectId} shell exited with code ${exitCode}`)
      delete ptyProcesses[projectId]
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.webContents.send(`pty:exit:${projectId}`, { exitCode })
      }
    })

    return { ok: true, existed: false }
  } catch (err) {
    console.error('[pty] Failed to spawn:', err)
    return { ok: false, error: err.message }
  }
})

ipcMain.on('pty:write', (event, { projectId, data }) => {
  const proc = ptyProcesses[projectId]
  if (proc) proc.write(data)
})

ipcMain.on('pty:resize', (event, { projectId, cols, rows }) => {
  const proc = ptyProcesses[projectId]
  if (proc) proc.resize(cols, rows)
})

ipcMain.on('pty:kill', (event, { projectId }) => {
  const proc = ptyProcesses[projectId]
  if (proc) {
    proc.kill()
    delete ptyProcesses[projectId]
  }
})

// Execute a single agent command inside the project's local directory using node-pty
ipcMain.handle('pty:exec', (event, { execId, projectId, projectName, command, workingDirectory, timeoutSeconds }) => {
  return new Promise((resolve) => {
    const baseDir = projectName ? fileSync.getProjectDir(projectName) : app.getPath('home')
    let cwd = baseDir
    if (workingDirectory && String(workingDirectory).trim()) {
      const candidate = path.resolve(baseDir, String(workingDirectory))
      if (!candidate.startsWith(baseDir + path.sep) && candidate !== baseDir) {
        resolve({ exit_code: 1, stdout: '', stderr: 'Working directory escapes project workspace', timed_out: false })
        return
      }
      cwd = candidate
    }
    fs.mkdirSync(cwd, { recursive: true })

    const isWin = process.platform === 'win32'
    const shell = isWin ? 'powershell.exe' : (process.env.SHELL || 'bash')
    const args = isWin ? ['-NoProfile', '-Command', String(command)] : ['-lc', String(command)]

    let stdout = ''
    let timedOut = false
    let settled = false

    const finish = (exitCode, extraErr = '') => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      delete agentPtyProcs[execId]
      resolve({
        exit_code: typeof exitCode === 'number' ? exitCode : 1,
        stdout: stdout.slice(-12000),
        stderr: extraErr,
        timed_out: timedOut,
      })
    }

    try {
      const safeEnv = { ...process.env, TERM: 'xterm-256color' }
      delete safeEnv.JWT_SECRET
      delete safeEnv.ENCRYPTION_SECRET
      delete safeEnv.SUPABASE_SERVICE_KEY

      const p = pty.spawn(shell, args, {
        name: 'xterm-256color',
        cols: 100,
        rows: 30,
        cwd,
        env: safeEnv,
      })
      agentPtyProcs[execId] = p

      if (mainWindow && !mainWindow.isDestroyed() && projectId) {
        mainWindow.webContents.send(`pty:data:${projectId}`, `\r\n\x1b[36m[agent]$ ${command}\x1b[0m\r\n`)
      }

      p.onData(data => {
        stdout = (stdout + data).slice(-16000)
        if (mainWindow && !mainWindow.isDestroyed()) {
          mainWindow.webContents.send('pty:exec-chunk', { execId, chunk: data })
          if (projectId) {
            mainWindow.webContents.send(`pty:data:${projectId}`, data)
          }
        }
      })

      p.onExit(({ exitCode }) => {
        finish(exitCode)
      })

      const ms = Math.max(5000, (Number(timeoutSeconds) || 25) * 1000)
      var timer = setTimeout(() => {
        timedOut = true
        try { p.kill() } catch { }
        finish(124, `Command timed out after ${Math.round(ms / 1000)}s`)
      }, ms)
    } catch (err) {
      finish(1, err.message || 'Failed to spawn desktop PTY command')
    }
  })
})

ipcMain.on('pty:cancel-exec', (event, { execId }) => {
  const proc = agentPtyProcs[execId]
  if (proc) {
    try { proc.kill() } catch { }
    delete agentPtyProcs[execId]
  }
})

// ── File write IPC (for ZIP export etc.) ──────────────────────────────────────

ipcMain.handle('file:write-raw', (event, { filePath, buffer }) => {
  try {
    fs.writeFileSync(filePath, Buffer.from(buffer))
    return { ok: true }
  } catch (err) {
    return { ok: false, error: err.message }
  }
})

// ── App events ────────────────────────────────────────────────────────────────

app.whenReady().then(async () => {
  buildMenu()
  createWindow()

  // Show a splash/loading state in the window while backend starts
  mainWindow.loadFile(path.join(__dirname, 'loading.html'))
  mainWindow.show()

  try {
    startBackend()
    await waitForBackend(40, 750)
    await loadApp()
  } catch (err) {
    console.error('[main] Backend failed to start:', err)
    dialog.showErrorBox('Yantrik failed to start', `The backend server did not start:\n\n${err.message}\n\nCheck the console for details.`)
    app.quit()
  }
})

app.on('window-all-closed', () => {
  // Kill all PTYs
  for (const [id, proc] of Object.entries(ptyProcesses)) {
    try { proc.kill() } catch { }
  }
  ptyProcesses = {}
  for (const [id, proc] of Object.entries(agentPtyProcs)) {
    try { proc.kill() } catch { }
  }
  agentPtyProcs = {}

  stopBackend()

  if (process.platform !== 'darwin') app.quit()
})

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) createWindow()
})

app.on('before-quit', () => {
  stopBackend()
})