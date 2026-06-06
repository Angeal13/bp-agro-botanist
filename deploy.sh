#!/bin/bash
# BP-Agro-Botanist — Deploy Script
# Installs: bpagro-botanist (Flask API, port 5002) + serves dashboard HTML
set -e
DEPLOY_DIR="/home/ubuntu/bp-agro-botanist"
VENV="$DEPLOY_DIR/venv"
FRONTEND_DIR="/var/www/bpagro-botanist"
echo "=============================="
echo "  BP Agro Botanist — Deploy v3"
echo "=============================="

echo "[1/5] System packages..."
sudo apt-get update -q
sudo apt-get install -y python3.11 python3.11-venv nginx mysql-client curl

echo "[2/5] Virtual environment..."
[ ! -d "$VENV" ] && python3.11 -m venv "$VENV"
"$VENV/bin/pip" install --upgrade pip -q
"$VENV/bin/pip" install -r "$DEPLOY_DIR/requirements.txt" -q

echo "[3/5] Checking .env..."
[ ! -f "$DEPLOY_DIR/.env" ] && { cp "$DEPLOY_DIR/.env.example" "$DEPLOY_DIR/.env"
  echo "  WARNING: .env created — fill in AURORA credentials (botanist_api user)"; read -rp "  Press Enter when done: " _; }

echo "[4/5] Systemd service..."
sudo cp "$DEPLOY_DIR/services/bpagro-botanist.service" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable bpagro-botanist
sudo systemctl restart bpagro-botanist
sleep 2
STATUS=$(systemctl is-active bpagro-botanist)
[ "$STATUS" = "active" ] && echo "  OK  bpagro-botanist" || { echo "  FAIL  bpagro-botanist — $STATUS"; sudo journalctl -u bpagro-botanist -n 20 --no-pager; }

echo "[5/5] Frontend + Nginx..."
sudo mkdir -p "$FRONTEND_DIR"
sudo cp "$DEPLOY_DIR/frontend/index.html" "$FRONTEND_DIR/"
sudo tee /etc/nginx/sites-available/bpagro-botanist > /dev/null << 'NGINX'
server {
    listen 80;
    server_name _;
    location / {
        root /var/www/bpagro-botanist;
        try_files $uri /index.html;
    }
    location /api/botanist/ {
        proxy_pass http://127.0.0.1:5002;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_read_timeout 60s;
    }
    location /api/weather/ {
        proxy_pass http://127.0.0.1:5002;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_read_timeout 60s;
    }
}
NGINX
sudo ln -sf /etc/nginx/sites-available/bpagro-botanist /etc/nginx/sites-enabled/bpagro-botanist
sudo nginx -t && sudo systemctl reload nginx

echo ""
echo "=============================="
echo "  Done. Dashboard: http://<EC2-IP>/"
echo "  API:  port 5002"
echo "  Logs: journalctl -u bpagro-botanist -f"
echo "=============================="
