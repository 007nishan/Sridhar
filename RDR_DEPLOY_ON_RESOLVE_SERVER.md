# Deploying RDR Dashboard on the Resolve App Server

## Overview

Both apps run as separate processes on the same EC2 instance.
nginx routes traffic based on URL path:

- `resolveit.rdr.amazon.dev/`     → resolve-app  (port 8000, already live)
- `resolveit.rdr.amazon.dev/rdr/` → RDR Dashboard (port 8001, new)

No code changes are needed in either app. This is purely a server configuration task.

---

## Step 1 — SSH into the EC2 instance

```bash
ssh -i "your-key.pem" ubuntu@your-ec2-ip
```

---

## Step 2 — Upload the RDR Dashboard code

From your **local machine**, copy the rdr-dashboard folder to the server:

```bash
# Run this on your local machine (not on EC2)
scp -i "your-key.pem" -r "C:\Users\nishanrh\Desktop\rdr-dashboard" ubuntu@your-ec2-ip:/home/ubuntu/rdr-dashboard
```

Or use git if the repo is on GitHub:

```bash
# On EC2
cd /home/ubuntu
git clone <your-rdr-dashboard-repo-url> rdr-dashboard
```

---

## Step 3 — Set up the Python environment

```bash
cd /home/ubuntu/rdr-dashboard
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

---

## Step 4 — Create the .env file

```bash
nano /home/ubuntu/rdr-dashboard/.env
```

Paste the following (adjust values as needed):

```ini
SECRET_KEY=<generate-a-strong-random-key>
FLASK_APP=run.py
APPLICATION_ROOT=/rdr
UPLOAD_FOLDER=/home/ubuntu/rdr-dashboard/uploads
BOT_API_SECRET=rdr-bot-secret-2026
SLACK_BOT_TOKEN=<your-slack-bot-token>
```

**CRITICAL**: `APPLICATION_ROOT=/rdr` tells Flask it's running under the `/rdr/` sub-path.

Save: `Ctrl+X` → `Y` → `Enter`

---

## Step 5 — Run database migrations

```bash
cd /home/ubuntu/rdr-dashboard
source venv/bin/activate
export FLASK_APP=run.py
flask db upgrade
```

---

## Step 6 — Configure RDR Dashboard to run on a sub-path

The configuration is already in place:

1. **`config.py`** reads `APPLICATION_ROOT` from `.env` (already added in Step 4)
2. **`app/__init__.py`** has `ProxyFix` middleware to handle `X-Forwarded-Prefix` header

No additional changes needed — the code is ready for sub-path deployment.

---

## Step 7 — Create the systemd service for RDR Dashboard

```bash
sudo nano /etc/systemd/system/rdr-dashboard.service
```

Paste:

```ini
[Unit]
Description=RDR Dashboard Flask App
After=network.target

[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/rdr-dashboard
Environment="PATH=/home/ubuntu/rdr-dashboard/venv/bin"
EnvironmentFile=/home/ubuntu/rdr-dashboard/.env
ExecStart=/home/ubuntu/rdr-dashboard/venv/bin/gunicorn \
    --workers 2 \
    --bind 127.0.0.1:8001 \
    --timeout 120 \
    run:app
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Enable and start it:

```bash
sudo systemctl daemon-reload
sudo systemctl enable rdr-dashboard
sudo systemctl start rdr-dashboard
sudo systemctl status rdr-dashboard   # should show "active (running)"
```

---

## Step 8 — Update nginx to add the /rdr/ route

Find the existing nginx config for the resolve-app:

```bash
sudo nano /etc/nginx/sites-available/resolve-app
# or
sudo nano /etc/nginx/conf.d/resolve-app.conf
```

Add this `location` block **inside the existing `server {}` block**,
alongside the existing `location /` block:

```nginx
# RDR Dashboard — served at /rdr/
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

**CRITICAL**: The `X-Forwarded-Prefix /rdr` header tells Flask it's running under `/rdr/` so it can generate correct redirect URLs.

Test and reload nginx:

```bash
sudo nginx -t          # must say "syntax is ok"
sudo systemctl reload nginx
```

---

## Step 9 — Verify

Open in your browser:
- `https://resolveit.rdr.amazon.dev/rdr/` → should show the RDR Dashboard login page
- `https://resolveit.rdr.amazon.dev/` → resolve-app should still work unchanged

---

## Ongoing: Updating RDR Dashboard

```bash
cd /home/ubuntu/rdr-dashboard
git pull origin main
source venv/bin/activate
pip install -r requirements.txt
flask db upgrade
sudo systemctl restart rdr-dashboard
```

---

## Troubleshooting

| Problem | Command |
|---|---|
| Check RDR Dashboard logs | `sudo journalctl -u rdr-dashboard -f` |
| Check nginx errors | `sudo tail -f /var/log/nginx/error.log` |
| Restart RDR Dashboard | `sudo systemctl restart rdr-dashboard` |
| Check if port 8001 is listening | `ss -tlnp \| grep 8001` |
