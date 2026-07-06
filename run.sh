#!/usr/bin/env bash
# Convenience script to set up and run the app.
set -e

cd "$(dirname "$0")"

if [ ! -d "venv" ]; then
  echo "Creating virtual environment..."
  python3 -m venv venv
fi

source venv/bin/activate
echo "Installing dependencies..."
pip install -q -r backend/requirements.txt

if [ ! -f ".env" ]; then
  echo "No .env found — copying .env.example. Add your GROQ_API_KEY before using the app!"
  cp .env.example .env
fi

echo "Starting server at http://localhost:8000"
cd backend
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
