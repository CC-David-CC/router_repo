"""Authenticate clients of the fleet's OpenAI-compatible chat endpoint."""
import hmac
import os
from pathlib import Path

from fastapi import HTTPException, Request
from litellm.proxy._types import LitellmUserRoles, UserAPIKeyAuth


async def authenticate(request: Request, api_key: str) -> UserAPIKeyAuth:
    key_path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "fleet-client-key"
    expected = key_path.read_bytes().strip()
    if not expected or not api_key or not hmac.compare_digest(api_key.encode(), expected):
        raise HTTPException(status_code=401, detail="Invalid fleet API key")
    if (request.method, request.url.path.rstrip("/")) not in {
        ("GET", "/v1/models"),
        ("POST", "/v1/chat/completions"),
    }:
        raise HTTPException(status_code=403, detail="Fleet key is for model discovery and chat")
    return UserAPIKeyAuth(user_id="fleet-client", user_role=LitellmUserRoles.INTERNAL_USER)
