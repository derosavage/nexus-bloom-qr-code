"""Start the Nexus Bloom card server.

Usage:
    python run.py                 # http://0.0.0.0:5050
    set NEXUS_BASE_URL=https://cards.nexusbloom.com   # public URL baked into QRs
"""
import os

import uvicorn

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5050"))
    print(f"Nexus Bloom cards  ->  http://localhost:{port}")
    uvicorn.run("app:app", host="0.0.0.0", port=port, reload=False)
