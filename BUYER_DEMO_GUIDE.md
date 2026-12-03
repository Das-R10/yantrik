# Yantrik — Buyer Demonstration Guide

This repeatable walkthrough demonstrates Yantrik's autonomous AI coding agent, real-time workspace updates, safety approvals, diff review, and terminal execution in ~10 minutes.

---

## 0. Pre-Demo Launch (Local Machine)

### Web Mode (Two Terminals)
1. **Terminal 1 — Backend (`http://localhost:8000`):**
   ```powershell
   cd backend
   .\venv\Scripts\python.exe migrate.py
   .\venv\Scripts\python.exe run.py
   ```
2. **Terminal 2 — Frontend (`http://localhost:3000`):**
   ```powershell
   cd frontend
   npm run dev
   ```
3. Open `http://localhost:3000` in your browser.

*(Or run **`npm run dev`** from the repository root to launch **Yantrik Desktop (Electron)** with real `node-pty` terminal integration.)*

---

## 1. Authentication & Workspace Setup (Local JWT Auth)

1. Click **Get Started →** on the landing page.
2. On `/auth`, click **Sign up** and create a demo account (e.g. `buyer_demo`, `buyer@example.com`, password `password123`).
   - Built-in local JWT authentication logs you directly into `/dashboard`.
3. Click **Profile → API Keys**, paste your **Groq** (or OpenAI / Anthropic / Gemini) API key, and click **Save** (encrypted at rest via Fernet).
4. Return to **Dashboard**, click **+ New Project**, name it `ClockDemo`, and open it.
5. In the left sidebar under **MY MODEL**, verify your live model (e.g. `GPT-OSS 120B (Groq)` or `Llama 3.3 70B`) is selected.

---

## 2. Demo Part A — Autonomous Multi-File Build + Approval Flow

1. Confirm the mode toggle at the bottom right is set to **⚡ Agent**.
2. Paste this prompt and press **Enter**:
   > `Create a complete responsive digital clock React application (package.json, index.html, vite.config.ts, src/main.tsx, src/App.tsx, src/styles.css) with a working live clock, start/stop toggle, and 3 customizable themes. Install dependencies and run the production build to verify.`
3. **What to point out to the buyer:**
   - **Plan & Live Activity:** `AgentActivityPanel` shows `Inspecting workspace...`, `plan_created` steps, and each `Creating <file>...` event in real time.
   - **No Copy-Paste:** Files appear in the left **Explorer** and open in the **Monaco Editor** automatically.
   - **Category B Safety Approval:** When the agent invokes `npm install`, execution pauses and displays an inline **Approval Required (`install_dependency`)** card showing the exact command (`run_command({"command": "npm install"})`). Click **✓ Approve & Continue**.
   - **Command Execution & Output:** Expand **View output** on the `command_output` row to inspect `npm install` and `npm run build` (`vite build`) logs.
   - **Clickable Files:** Click any file chip (`src/App.tsx`, `src/styles.css`) in `AgentActivityPanel` to jump straight to it in Monaco.

---

## 3. Demo Part B — Autonomous Error Detection & Self-Correction

1. In the **Explorer**, click **+ New File** and create `calc.py` with a deliberate syntax error:
   ```python
   def add(a, b):
       return a + b

   def divide(a, b):
       if b == 0
           raise ValueError("zero")
       return a / b
   ```
2. Create `test_calc.py`:
   ```python
   import unittest
   from calc import add, divide

   class TestCalc(unittest.TestCase):
       def test_add(self):
           self.assertEqual(add(2, 3), 5)
       def test_div(self):
           self.assertEqual(divide(10, 2), 5)

   if __name__ == "__main__":
       unittest.main()
   ```
3. In **⚡ Agent** mode, send:
   > `Find and fix the bug in calc.py and run the unit tests to verify.`
4. **What to point out:**
   - Agent reads `calc.py` and `test_calc.py`, edits `calc.py` (`if b == 0:`), runs `python -m unittest discover -v` via `run_tests`, and reports `Ran 2 tests - OK`.

---

## 4. Demo Part C — Diff Review, Persistence, Ask Mode & Cancellation

1. **DiffViewer Accept / Reject:**
   - Click **Pending Diffs** in the bottom/middle panel.
   - Show the unified diff, risk badge (`low`/`medium`/`high`), and line stats (`+`/`-`).
   - Click **✕ Reject** on a test change to demonstrate live workspace rollback, or **✓ Accept** to finalize the revision (also saved in **History / Versions**).
2. **Persistence Across Refresh:**
   - Press `F5` / refresh the browser page — confirm all workspace files, chat history, and **History** (recent agent runs button in chat header) persist from SQLite.
3. **Ask Mode (Read-Only):**
   - Switch the mode pill from **⚡ Agent** to **💬 Ask** and ask:
     > `Explain how src/App.tsx manages the clock interval and themes.`
   - Confirm the agent reads the file and explains it without modifying workspace files.
4. **Task Cancellation:**
   - Switch back to **⚡ Agent**, start a multi-step prompt, and click **Cancel** on the running `AgentActivityPanel` header to show immediate cancellation.
