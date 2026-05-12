# Quick Version Check: Local vs AWS

## The Issue
Your local RDR Dashboard (accessed via `start_rdr_dashboard.bat`) looks different from the AWS version at `https://resolveit.rdr.amazon.dev/rdr/`

## Most Likely Cause
**AWS is running an older version of the code.** Your local `master` branch has the latest features, but AWS may not have been updated.

---

## Quick Visual Checks

Open both versions side-by-side and compare:

### 1. **Login Page**
- **Local:** http://127.0.0.1:5000/auth/login
- **AWS:** https://resolveit.rdr.amazon.dev/rdr/auth/login

### 2. **Manager Dashboard Features**
After logging in, check if these features exist:

| Feature | What to Look For | Local Should Have | AWS Might Be Missing |
|---------|------------------|-------------------|---------------------|
| **SLA Tabs** | Tabs at top: "All Cases", "Pending", "Needs Review", "Appealed", etc. | ✅ Yes | ❓ Check |
| **SLA Countdown Timers** | Live countdown timers in table (updates every second) | ✅ Yes | ❓ Check |
| **Manager View Tab** | Second tab "👔 Manager View" with manager cards | ✅ Yes | ❓ Check |
| **Cell Content Viewer** | Click any table cell to see full content in popup | ✅ Yes | ❓ Check |
| **Take Action Modal** | "Take Action" button for auditors | ✅ Yes | ❓ Check |
| **Review Modal** | "Review" button for managers | ✅ Yes | ❓ Check |
| **Span Filter** | Multi-select dropdown for span filtering | ✅ Yes | ❓ Check |
| **Alias Search** | Search box to find users by alias | ✅ Yes | ❓ Check |

### 3. **Check Page Source**
Right-click → View Page Source on both versions:
- **Look for:** `APPLICATION_ROOT` or `/rdr/` in the HTML
- **Local:** Should work fine at root path `/`
- **AWS:** Should have `/rdr/` prefix in all URLs

---

## How to Fix AWS (If It's Outdated)

### Step 1: SSH into AWS EC2
```bash
ssh ubuntu@<your-ec2-ip>
```

### Step 2: Check Current Version
```bash
cd /home/ubuntu/rdr-dashboard

# Check current branch
git branch --show-current

# Check latest commit
git log --oneline -1

# Expected on local: a0feae5 - "Fix: Only apply APPLICATION_ROOT when explicitly set in env"
```

### Step 3: Update to Latest Master
```bash
cd /home/ubuntu/rdr-dashboard

# Backup current state
git branch backup-before-update-$(date +%Y%m%d)

# Pull latest from master
git checkout master
git pull origin master

# Verify you got the latest commit
git log --oneline -1
# Should show: a0feae5 Fix: Only apply APPLICATION_ROOT when explicitly set in env
```

### Step 4: Update .env File
```bash
# Check if APPLICATION_ROOT is set
grep APPLICATION_ROOT /home/ubuntu/rdr-dashboard/.env

# If not found, add it:
echo "APPLICATION_ROOT=/rdr" >> /home/ubuntu/rdr-dashboard/.env

# Verify
cat /home/ubuntu/rdr-dashboard/.env
```

### Step 5: Restart Service
```bash
sudo systemctl restart rdr-dashboard

# Wait 3 seconds
sleep 3

# Test it works
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8001/rdr/auth/login
# Should return: 200
```

### Step 6: Test in Browser
Open: https://resolveit.rdr.amazon.dev/rdr/

You should now see the same features as your local version!

---

## If You Don't Have SSH Access

Ask your DevOps/Infrastructure team to:
1. SSH into the EC2 instance running RDR Dashboard
2. Run the commands in "Step 2" above to check the current version
3. If outdated, run Steps 3-5 to update to latest `master` branch
4. Provide you with the current commit hash so you can verify it matches your local version

---

## Key Differences to Expect

### Local Version (via BAT file):
- Runs on: `http://127.0.0.1:5000`
- No URL prefix (root path `/`)
- Uses Flask development server
- OneDrive watcher runs in background

### AWS Version (via ALB):
- Runs on: `https://resolveit.rdr.amazon.dev/rdr/`
- URL prefix: `/rdr/` (configured via APPLICATION_ROOT)
- Uses Gunicorn production server
- No OneDrive watcher (not needed on server)

**Both should have the SAME features and UI** if they're on the same git commit!

---

## Still Not Sure?

Take screenshots of both versions and compare:
1. **Login page** - Should look identical
2. **Manager dashboard** - Count the number of tabs, buttons, and features
3. **Table columns** - Should have same columns in same order
4. **SLA tabs** - Should have same tabs at top

If AWS is missing features that local has, **AWS needs to be updated to latest master branch**.
