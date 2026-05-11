# EC2 Deployment Instructions for RDR Dashboard

## Architecture Overview

The RDR Dashboard runs on EC2 behind an AWS Application Load Balancer (ALB):
- **ALB**: Routes `/rdr/*` requests to port 8001 (RDR Dashboard)
- **EC2 Port 8001**: RDR Dashboard (Flask app with gunicorn)
- **EC2 Port 8000**: Another application (default route)

## Current Status Check

Before proceeding, run these commands on your EC2 instance:

```bash
# 1. Check if .env has APPLICATION_ROOT
grep APPLICATION_ROOT /home/ubuntu/rdr-dashboard/.env

# 2. Check if service is running
sudo systemctl status rdr-dashboard | grep Active

# 3. Check if app is listening on port 8001
sudo ss -tlnp | grep :8001
```

**Expected results:**
1. Should show: `APPLICATION_ROOT=/rdr`
2. Should show: `Active: active (running)`
3. Should show gunicorn listening on `0.0.0.0:8001`

---

## Deployment Steps

### Step 1: Update .env file on EC2

```bash
cd /home/ubuntu/rdr-dashboard
nano .env
```

Add this line at the end of the file:

```ini
APPLICATION_ROOT=/rdr
```

**Important notes:**
- Make sure there are no extra spaces around the `=` sign
- The line should be exactly: `APPLICATION_ROOT=/rdr`

After editing, your `.env` should contain at minimum:

```ini
SECRET_KEY=change-this-to-a-random-string-32chars
FLASK_APP=run.py
BOT_API_SECRET=rdr-bot-secret-2026
APPLICATION_ROOT=/rdr
```

Save the file (Ctrl+X, Y, Enter) and verify:

```bash
cat /home/ubuntu/rdr-dashboard/.env | grep APPLICATION_ROOT
```

Should output: `APPLICATION_ROOT=/rdr`

---

### Step 2: Deploy updated code to EC2

From your local machine, push the updated code:

```bash
cd c:\Users\nishanrh\Desktop\rdr-dashboard
git add app/__init__.py
git commit -m "Support APPLICATION_ROOT prefix for ALB deployment"
git push origin master
```

Then on EC2, pull the latest code:

```bash
cd /home/ubuntu/rdr-dashboard
git pull origin master
```

---

### Step 3: Restart RDR Dashboard service

```bash
sudo systemctl restart rdr-dashboard
```

Wait 3 seconds for the service to start, then test:

```bash
# Test the /rdr/ prefixed route (should return 200)
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8001/rdr/auth/login

# Test root redirect (should return 302)
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8001/rdr/
```

Both should return `200` or `302`.

---

### Step 4: Configure ALB Listener Rule

**From AWS Console:**

1. Go to **EC2 → Load Balancers**
2. Select **resolve-app-alb**
3. Go to the **Listeners** tab
4. Click on **HTTPS:443** listener
5. Click **Manage rules** (or **View/edit rules**)
6. Click **Add rule** (the + icon)
7. Configure the rule:
   - **IF**: Path is `/rdr/*`
   - **THEN**: Forward to target group `resolve-app-tg`
   - **Priority**: 10 (or any number lower than the default rule)
8. Click **Save**

---

### Step 5: Test in browser

Open: `https://resolveit.rdr.amazon.dev/rdr/`

You should see the login page without 404 errors.

---

## Troubleshooting

If still getting 404:

1. **Check if APPLICATION_ROOT is loaded:**
   ```bash
   cd /home/ubuntu/rdr-dashboard
   source venv/bin/activate
   python3 -c "from config import Config; print(Config.APPLICATION_ROOT)"
   ```
   Should print: `/rdr`

2. **Check RDR Dashboard logs:**
   ```bash
   sudo journalctl -u rdr-dashboard -f
   ```

3. **Verify the service is listening on 0.0.0.0:8001:**
   ```bash
   sudo ss -tlnp | grep :8001
   ```
   Should show gunicorn listening on `0.0.0.0:8001`

4. **Test the /rdr/ route directly:**
   ```bash
   curl -v http://127.0.0.1:8001/rdr/auth/login
   ```
   Should return 200 OK with HTML content

5. **Check ALB target group health:**
   - Go to EC2 → Target Groups → resolve-app-tg
   - Verify the target is "healthy"
   - Health check path should be `/auth/login` (NOT `/rdr/auth/login`)

6. **Verify ALB listener rule:**
   - Go to EC2 → Load Balancers → resolve-app-alb
   - Click Listeners → HTTPS:443 → View/edit rules
   - Verify rule exists: IF path is `/rdr/*` THEN forward to `resolve-app-tg`
   - Priority should be lower than default rule (e.g., 10)

---

## Architecture Notes

**Traffic Flow:**
1. User requests `https://resolveit.rdr.amazon.dev/rdr/`
2. ALB receives request on HTTPS:443
3. ALB matches listener rule: path `/rdr/*` → forward to `resolve-app-tg` (port 8001)
4. ALB sends request to EC2 instance port 8001 WITH `/rdr/` prefix intact
5. Flask app (gunicorn) receives request at `/rdr/` and routes it correctly
6. Flask returns response → ALB → User

**Key Points:**
- ALB does NOT strip the `/rdr/` prefix
- Flask app must handle routes under `/rdr/` prefix
- `APPLICATION_ROOT=/rdr` tells Flask to register all blueprints under `/rdr/`
- No nginx rewriting needed (ALB talks directly to gunicorn on port 8001)
