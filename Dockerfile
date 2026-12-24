# The recipe for Taskbot's "lunchbox" (image). Build it with:
#   docker build -t taskbot .
# Secrets are never put inside the image: .env and .streamlit/secrets.toml
# are given to the container when it starts (see README).

# Start from a small Linux with Python 3.13 already installed.
FROM python:3.13-slim

# Bring in uv, the same tool we use on the Mac, at the same version.
COPY --from=ghcr.io/astral-sh/uv:0.12.17 /uv /usr/local/bin/uv

WORKDIR /app

# Install the libraries first, using the exact versions in uv.lock.
# Docker remembers this step, so changing our code later doesn't reinstall them.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

# Then copy our code and install it.
COPY src ./src
RUN uv sync --frozen --no-dev


# The app's look (colors, fonts). Only this file: secrets.toml is mounted at run time.
COPY .streamlit/config.toml ./.streamlit/config.toml

# Run as a normal user, not root, so a bug in the app can't change the system.
RUN useradd --create-home taskbot && mkdir logs && chown taskbot logs
USER taskbot

# Use the Python in .venv, so the app also starts the MCP server with it.
ENV PATH="/app/.venv/bin:$PATH"

# Streamlit listens on port 8501. 0.0.0.0 means "accept visitors from outside the box".
EXPOSE 8501
CMD ["streamlit", "run", "src/sql_agent/app.py", "--server.address=0.0.0.0", "--server.port=8501"]
