#!/usr/bin/env bash
# Update Taskbot on the AWS server to the code on GitHub (main), in one command.
# Run it on your Mac, from the project folder:   ./deploy.sh
#
# It does the same steps as by hand: log in to the server, pull the code, build a
# new image, swap the container, and check the app answers. The old app keeps
# running until the new image is built, and if the build fails nothing changes.
# Secrets stay on the server (.env, .streamlit/secrets.toml); this script has none.
#
# Which server to use is read from deploy.env (not in git), for example:
#   SERVER="ec2-user@203.0.113.10"
#   KEY="$HOME/.ssh/your-key.pem"
#   APP_URL="https://your-app.example.com"

set -euo pipefail  # stop at the first error

if [ ! -f deploy.env ]; then
  echo "deploy.env is missing. Create it with SERVER, KEY and APP_URL (see the top of this script)."
  exit 1
fi
source deploy.env

# The server builds what's on GitHub, so first make sure GitHub has this Mac's commits
git fetch --quiet origin main
if [ -n "$(git log --oneline origin/main..HEAD)" ]; then
  echo "This Mac has commits that aren't on GitHub yet. Run 'git push' first."
  exit 1
fi

echo "==> Updating the server to $(git rev-parse --short origin/main)"

# Everything between the two REMOTE lines runs on the server
ssh -i "$KEY" "$SERVER" 'bash -s' <<'REMOTE'
set -euo pipefail
cd ~/taskbot

echo "==> Getting the new code"
git pull --ff-only

echo "==> Building the new image (a few minutes; the old app keeps running meanwhile)"
docker build --quiet -t taskbot .

echo "==> Updating the database tables (safe to repeat; uses the admin user from .env)"
docker run --rm --env-file .env taskbot python -m sql_agent.setup_db

echo "==> Swapping the container"
mkdir -p logs  # logs live on the server's disk, so they survive updates
docker rm -f taskbot >/dev/null
docker run -d --name taskbot --restart unless-stopped \
  -p 127.0.0.1:8501:8501 \
  --env-file .env \
  -v "$PWD/.streamlit/secrets.toml:/app/.streamlit/secrets.toml:ro" \
  -v "$PWD/logs:/app/logs" \
  taskbot >/dev/null

echo "==> Waiting for the app to start"
for attempt in $(seq 1 30); do
  if curl -fs localhost:8501/_stcore/health >/dev/null; then
    break
  fi
  if [ "$attempt" = 30 ]; then
    echo "The app didn't start. Its last log lines:"
    docker logs --tail 30 taskbot
    exit 1
  fi
  sleep 2
done

# Old images lose their name after a build; remove them so the disk doesn't fill up
docker image prune -f >/dev/null
REMOTE

# Last check from the outside, through Caddy and HTTPS, like a visitor
if curl -fs "$APP_URL/_stcore/health" >/dev/null; then
  echo "==> Done: $APP_URL is up"
else
  echo "The server says the app runs, but $APP_URL doesn't answer. Check the caddy container."
  exit 1
fi
