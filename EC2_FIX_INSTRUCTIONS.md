# Quick Fix Instructions for EC2

## Problem
Flask redirects to `/auth/login` without the `/rdr/` prefix, causing 404 errors.

## Root Cause
nginx strips the `/rdr/` prefix with `rewrite`, but Flask doesn't know it's running under `/rdr/`, so it generates URLs without the prefix.

## Solution
Add `X-Forwarded-Prefix` header in nginx and `APPLICATION_ROOT` in Flask config.

---

## Step 1: Update nginx configuration

SSH into EC2 and edit the nginx config:

```bash
sudo nano /etc/nginx/sites-available/resolve-app
```

Find the `location /rdr/ { ... }` block and **replace it** with:

```nginx
location /rdr/ {
    rewrite ^/rdr/(.*)$ /$1 break;
    proxy_pass http://127.0.0.1:8001;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Prefix /rdr;
    proxy_read_timeout 120s;
}
```

**Key change**: Added `proxy_set_header X-Forwarded-Prefix /rdr;`

Test and reload:

```bash
sudo nginx -t
sudo systemctl reload nginx
```

---

## Step 2: Update .env file

```bash
cd /home/ubuntu/rdr-dashboard
nano .env
```

Add this line (or update if it exists):

```ini
APPLICATION_ROOT=/rdr
```

Remove `SCRIPT_NAME` if present (it's not needed).

Your `.env` should look like:

```ini
SECRET_KEY=change-this-to-a-random-string-32chars
FLASK_APP=run.py
APPLICATION_ROOT=/rdr
BOT_API_SECRET=rdr-bot-secret-2026
SLACK_BOT_TOKEN=<your-token>
```

---

## Step 3: Pull latest code

```bash
cd /home/ubuntu/rdr-dashboard
git pull origin master
```

This will update `config.py` to read `APPLICATION_ROOT` from `.env`.

---

## Step 4: Restart RDR Dashboard

```bash
sudo systemctl restart rdr-dashboard
```

Wait 3 seconds for the service to start, then test:

```bash
# Direct backend test (should return 302)
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8001/

# Auth endpoint test (should return 200)
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8001/auth/login

# Full redirect test (should follow redirect and return 200)
curl -L -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8001/
```

All three should return `200` or `302`.

---

## Step 5: Test in browser

Open: `https://resolveit.rdr.amazon.dev/rdr/`

You should see the login page without 404 errors.

---

## Troubleshooting

If still getting 404:

1. Check nginx logs:
   ```bash
   sudo tail -f /var/log/nginx/error.log
   ```

2. Check RDR Dashboard logs:
   ```bash
   sudo journalctl -u rdr-dashboard -f
   ```

3. Verify `APPLICATION_ROOT` is loaded:
   ```bash
   cd /home/ubuntu/rdr-dashboard
   source venv/bin/activate
   python3 -c "from config import Config; print(Config.APPLICATION_ROOT)"
   ```
   Should print: `/rdr`

4. Verify ProxyFix is active:
   ```bash
   grep -A 2 "ProxyFix" app/__init__.py
   ```
   Should show the ProxyFix middleware configuration.
