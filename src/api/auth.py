import hmac
import json
import os
from typing import Annotated

import boto3
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer


def _load_api_key() -> bytes:
    """Require a usable credential at startup. Never fall back after an AWS error."""
    param = os.environ.get("API_KEY_PARAM_NAME")
    if param:
        response = boto3.client("ssm").get_parameter(Name=param, WithDecryption=True)
        key = response["Parameter"]["Value"]
    elif arn := os.environ.get("API_KEY_SECRET_ARN"):
        response = boto3.client("secretsmanager").get_secret_value(SecretId=arn)
        try:
            key = json.loads(response["SecretString"])["api_key"]
        except (KeyError, TypeError, ValueError):
            raise RuntimeError("Expected a Secrets Manager JSON object with an api_key field") from None
    else:
        key = os.environ.get("API_KEY")

    if not isinstance(key, str) or not key or any(c.isspace() for c in key):
        raise RuntimeError("Configure a non-empty API key without whitespace before starting the gateway")
    return key.encode("utf-8")


api_key = _load_api_key()
security = HTTPBearer()


def api_key_auth(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(security)],
):
    if not hmac.compare_digest(credentials.credentials.encode("utf-8"), api_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API Key"
        )
