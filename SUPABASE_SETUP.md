# Supabase Auth Setup Guide

This guide walks you through setting up optional **Supabase Auth** (email/password signup with **email confirmation** and password reset). If you skip Supabase configuration, Yantrik automatically uses its built-in local email/password JWT authentication.

---

## Step 1: Create Supabase Project

1. Go to [https://supabase.com](https://supabase.com) and sign up/login
2. Click **"New Project"**
3. Enter your project name and set a database password
4. Choose a region close to your users
5. Click **"Create new project"** (takes 1-2 minutes)

---

## Step 2: Get Your API Keys

1. In your Supabase dashboard, go to **Project Settings** (gear icon)
2. Click **"API"** in the left sidebar
3. Copy the following values:
   - **URL** (e.g., `https://abcdefgh12345678.supabase.co`)
   - **anon public** key (starts with `eyJhbGci...`)
   - **service_role secret** key (keep this secret!)

---

## Step 3: Configure Frontend Environment

Create `frontend/.env` file:

```bash
cd frontend
cp .env.example .env
```

Edit `.env` with your Supabase credentials:

```env
VITE_SUPABASE_URL=https://your-project.supabase.co
VITE_SUPABASE_ANON_KEY=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...
```

---

## Step 4: Configure Backend Environment

Create `backend/.env` file:

```bash
cd backend
cp .env.example .env
```

Edit `.env` with your Supabase credentials:

```env
JWT_SECRET=your-super-secret-jwt-key-change-this
ENCRYPTION_SECRET=another-secret-for-encryption
DB_PATH=hive.db

SUPABASE_URL=https://your-project.supabase.co
SUPABASE_SERVICE_KEY=your-service-role-key-here

ALLOWED_ORIGINS=http://localhost:3000
FRONTEND_URL=http://localhost:3000
```

---

## Step 5: Enable Email Auth with Confirmation

### Configure Email Provider

1. In Supabase dashboard, go to **Authentication → Providers**
2. Find **Email** and make sure it's enabled
3. Click on **Email** to configure:
   - **Confirm email**: ✓ Enable (checked)
   - **Secure email change**: ✓ Enable (checked)
   - **Mailer**: Use the default or configure your own SMTP

### Customize Confirmation Email (Optional)

1. Go to **Authentication → Email Templates**
2. Edit the **Confirm signup** template
3. The default template sends a link like: `{{ .ConfirmationURL }}`
4. This redirects back to your app automatically

---

---

## Step 6: Install Dependencies & Run

### Backend Setup

```bash
cd backend
python -m venv venv
venv\Scripts\activate  # Windows
# or: source venv/bin/activate  # Mac/Linux

pip install -r requirements.txt
python migrate.py  # Adds new supabase_uid column
python run.py
```

### Frontend Setup

```bash
cd frontend
npm install --legacy-peer-deps  # Installs @supabase/supabase-js
npm run dev
```

### Run Desktop App (Electron)

```bash
# From the repository root:
npm install
npm run dev
```

---

## How It Works

### Email/Password Sign Up Flow

1. User fills out signup form (email, password, username)
2. Frontend calls `supabase.auth.signUp()`
3. Supabase sends confirmation email to user
4. User clicks confirmation link in email
5. User is redirected back to the app
6. User can now sign in with email/password

### Password Reset Flow

1. User clicks "Forgot password?"
2. Frontend calls `supabase.auth.resetPasswordForEmail()`
3. Supabase sends reset email
4. User clicks link and enters new password
5. Password is updated in Supabase
6. User can sign in with new password

---

## Troubleshooting

### "Email not confirmed" Error

- User needs to check email inbox and click confirmation link
- Check spam folder
- Can resend confirmation from the UI

### "Invalid Supabase token" Error

- Check `SUPABASE_SERVICE_KEY` is set correctly in backend `.env`
- Service role key is different from anon key!

### Email-Confirmed Accounts Without Local Passwords

- Users authenticating via Supabase are linked via the `supabase_uid` column (created by `python migrate.py`).

---

## Database Schema Changes

The migration adds a `supabase_uid` column to track Supabase user IDs:

```sql
ALTER TABLE users ADD COLUMN supabase_uid TEXT UNIQUE;
```

This allows linking between your local user records and Supabase Auth users.

---

## Security Notes

- **Never commit** `.env` files with real credentials
- Keep `SUPABASE_SERVICE_KEY` secret (backend only)
- Use `VITE_SUPABASE_ANON_KEY` on frontend (safe for public)
- Enable Row Level Security (RLS) in Supabase if using Supabase database
- Always use HTTPS in production

---

## Next Steps

After setup is working:
1. Test email signup with confirmation
2. Test password reset
3. Configure production domains and Redirect URLs in Supabase
4. Set up custom SMTP for production emails (SendGrid, AWS SES, etc.)
