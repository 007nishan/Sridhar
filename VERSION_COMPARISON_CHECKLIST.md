# RDR Dashboard Version Comparison Checklist

## Problem Statement
Local version (accessed via `start_rdr_dashboard.bat`) appears different from AWS-hosted version.
Suspected cause: AWS may be running an older git branch.

---

## Local Version Status ✅

**Current Branch:** `master`
**Latest Commit:** `a0feae5` - "Fix: Only apply APPLICATION_ROOT when explicitly set in env"

**Recent Features (last 10 commits):**
1. ✅ APPLICATION_ROOT support for ALB deployment
2. ✅ Dashboard hardening (CSV export fix, APScheduler isolation, trace logging)
3. ✅ Security improvements (removed hardcoded Slack token)
4. ✅ Gunicorn deployment support
5. ✅ ProxyFix middleware for reverse proxy support
6. ✅ SLA fixes and archiving features
7. ✅ Export job functionality

**Local Access:** `http://127.0.0.1:5000` (via start_rdr_dashboard.bat)

---

## AWS Version - NEEDS VERIFICATION ⚠️

**Suspected Issue:** Deployment script (`deploy_nginx_fix.sh`) references branch `_rdr_replan` which no longer exists.

**AWS Access:** `https://resolveit.rdr.amazon.dev/rdr/`

### To Check on AWS EC2:

```bash
# SSH into your EC2 instance first, then run:

# 1. Check current branch
cd /home/ubuntu/rdr-dashboard
git branch --show-current

# 2. Check latest commit
git log --oneline -1

# 3. Check if code is up to date with origin/master
git fetch origin
git status

# 4. Check APPLICATION_ROOT in .env
grep APPLICATION_ROOT /home/ubuntu/rdr-dashboard/.env

# 5. Check service status
sudo systemctl status rdr-dashboard
```

---

## Feature Comparison Checklist

Test these features on BOTH local and AWS to identify differences:

### Core Features
- [ ] **Login page** - Does it load without errors?
- [ ] **Dashboard layout** - Same UI/styling?
- [ ] **Manager dashboard** - All columns present?
- [ ] **Auditor dashboard** - All functionality working?

### Recent Features (may be missing on AWS)
- [ ] **CSV Export** - Working correctly?
- [ ] **SLA Reminders** - Scheduled jobs running?
- [ ] **Trace Logging** - Request IDs in logs?
- [ ] **Archiving** - 1-year data archiving warnings?
- [ ] **Holiday Calendar** - SLA calculations respect holidays?
- [ ] **Remarks Excel Poster** - Auto-posting to SharePoint?

### Security Features
- [ ] **Slack Token** - Not hardcoded (should be in .env)?
- [ ] **BOT_API_SECRET** - Configured in .env?

---

## Recommended Actions

### Option 1: Update AWS to Latest Master (RECOMMENDED)

```bash
# On EC2 instance:
cd /home/ubuntu/rdr-dashboard

# Backup current state
git branch backup-$(date +%Y%m%d) 

# Switch to master and pull latest
git checkout master
git pull origin master

# Verify .env has APPLICATION_ROOT
grep APPLICATION_ROOT .env || echo "APPLICATION_ROOT=/rdr" >> .env

# Restart service
sudo systemctl restart rdr-dashboard

# Test
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8001/rdr/auth/login
```

### Option 2: Verify Current AWS Branch

If AWS is intentionally on a different branch:

```bash
# On EC2:
cd /home/ubuntu/rdr-dashboard
git branch -a
git log --oneline -10
```

Then compare commit hashes with local to identify missing features.

---

## Quick Visual Comparison

### Local (start_rdr_dashboard.bat):
- **URL:** http://127.0.0.1:5000
- **Branch:** master
- **Commit:** a0feae5
- **Features:** All latest features ✅

### AWS (needs verification):
- **URL:** https://resolveit.rdr.amazon.dev/rdr/
- **Branch:** ??? (possibly old branch)
- **Commit:** ??? (needs checking)
- **Features:** ??? (needs testing)

---

## Next Steps

1. **SSH into AWS EC2** and run the verification commands above
2. **Document the current AWS branch and commit hash**
3. **Test key features** on both environments using the checklist
4. **Decide:** Update AWS to master OR identify why different branch is needed
5. **Deploy:** Follow EC2_FIX_INSTRUCTIONS.md if updating to master

---

## Notes

- The deployment script `deploy_nginx_fix.sh` references a non-existent branch `_rdr_replan`
- This suggests the script is outdated or AWS is on an old branch
- Local master branch has all recent fixes and features
- AWS should ideally be on master branch unless there's a specific reason for a different branch
