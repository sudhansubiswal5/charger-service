"""Entry point: `python main.py` starts the API on port 8000 (or $PORT).

State is in memory, so every start is an empty store.
"""

import os

import uvicorn

from app import create_app

app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    host = os.environ.get("HOST", "0.0.0.0")
    uvicorn.run(app, host=host, port=port)
