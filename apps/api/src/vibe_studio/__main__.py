"""`python -m vibe_studio` — usa DATABRICKS_APP_PORT (Databricks Apps) ou 8000."""

import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run("vibe_studio.main:app", host="0.0.0.0", port=int(os.environ.get("DATABRICKS_APP_PORT", 8000)))
