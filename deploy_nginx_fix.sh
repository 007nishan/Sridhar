#!/bin/bash
# Deploy nginx configuration fix for /rdr/ sub-path

set -e

echo "=== Deploying nginx configuration fix ==="

# 1. Update nginx configuration
echo "Updating nginx configuration..."
sudo tee /tmp/rdr_location.conf > /dev/null << 'EOF'
    location /rdr/ {
        rewrite ^/rdr/(.*)$ /$1 break;
        proxy_pass http://127.0.0.1:8001;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Prefix /rdr;
    }
EOF

echo ""
echo "Add the above location block to /etc/nginx/sites-available/resolve-app"
echo "Replace the existing 'location /rdr/ { ... }' block with the content from /tmp/rdr_location.conf"
echo ""
read -p "Press Enter after you've updated the nginx config..."

# 2. Test nginx configuration
echo "Testing nginx configuration..."
sudo nginx -t

# 3. Update .env file
echo "Updating .env file..."
cd /home/ubuntu/rdr-dashboard

# Backup existing .env
cp .env .env.backup.$(date +%Y%m%d_%H%M%S)

# Update .env with APPLICATION_ROOT
if grep -q "^APPLICATION_ROOT=" .env; then
    sed -i 's|^APPLICATION_ROOT=.*|APPLICATION_ROOT=/rdr|' .env
else
    echo "APPLICATION_ROOT=/rdr" >> .env
fi

# Remove SCRIPT_NAME if present
sed -i '/^SCRIPT_NAME=/d' .env

echo "Updated .env file:"
cat .env

# 4. Pull latest code changes
echo ""
echo "Pulling latest code changes..."
git pull origin _rdr_replan

# 5. Restart services
echo ""
echo "Restarting services..."
sudo systemctl reload nginx
sudo systemctl restart rdr-dashboard

# 6. Wait for service to start
echo "Waiting for service to start..."
sleep 3

# 7. Test the deployment
echo ""
echo "Testing deployment..."
echo "Direct backend test (should return 302):"
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8001/

echo "Auth endpoint test (should return 200):"
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8001/auth/login

echo ""
echo "=== Deployment complete ==="
echo "Test the application at: https://resolveit.rdr.amazon.dev/rdr/"
