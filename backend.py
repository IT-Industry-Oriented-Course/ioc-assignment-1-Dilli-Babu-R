from __future__ import annotations

from backend.mock_fhir_api import app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8001)
