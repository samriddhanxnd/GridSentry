"""Amazon Bedrock client. The only module that knows about boto3."""
import logging
import os
from typing import Protocol

log = logging.getLogger("gridsentry.ai")


class AIUnavailable(Exception):
    """Carries a message that is safe to show to the user (no ARNs, keys or stack traces)."""


class TextModel(Protocol):
    model_id: str

    def complete(self, system: str, prompt: str) -> str: ...


class BedrockModel:
    def __init__(self, model_id: str, region: str):
        self.model_id, self.region = model_id, region
        self._client = None

    def _get_client(self):
        if self._client is None:
            import boto3
            from botocore.config import Config
            # Credentials come from boto3's default chain: environment variables,
            # AWS profile, Bedrock API key, or the IAM role of the host.
            self._client = boto3.client("bedrock-runtime", region_name=self.region, config=Config(
                connect_timeout=4, read_timeout=int(os.getenv("BEDROCK_READ_TIMEOUT_S", "25")),
                retries={"total_max_attempts": int(os.getenv("BEDROCK_MAX_ATTEMPTS", "2")), "mode": "standard"}))
        return self._client

    def complete(self, system: str, prompt: str) -> str:
        try:
            response = self._get_client().converse(
                modelId=self.model_id,
                system=[{"text": system}],
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 1200, "temperature": 0.2},
            )
            blocks = response["output"]["message"]["content"]
            text = "".join(b.get("text", "") for b in blocks).strip()
            if response.get("stopReason") == "max_tokens" or not text:
                raise AIUnavailable("Bedrock returned an incomplete response.")
            return text
        except AIUnavailable:
            raise
        except Exception as e:
            log.warning("Bedrock call failed: %s: %s", type(e).__name__, e)
            raise AIUnavailable(_describe(e)) from None


def _describe(e: Exception) -> str:
    name = type(e).__name__
    response = getattr(e, "response", None)
    code = response.get("Error", {}).get("Code", "") if isinstance(response, dict) else ""
    if name in {"NoCredentialsError", "PartialCredentialsError", "ProfileNotFound"}:
        return "No AWS credentials were found on the backend."
    if code in {"AccessDeniedException", "UnrecognizedClientException", "ExpiredTokenException", "InvalidSignatureException"}:
        return "AWS denied access to Bedrock. Check the backend's credentials and IAM permissions."
    if code in {"ValidationException", "ResourceNotFoundException"}:
        return "Bedrock rejected the request. Check BEDROCK_MODEL_ID and AWS_REGION."
    if code == "ThrottlingException":
        return "Bedrock is rate limiting requests. Try again shortly."
    if "Timeout" in name:
        return "Bedrock did not respond in time."
    if "Connection" in name:
        return "The backend could not connect to Bedrock."
    return "Bedrock is currently unavailable."


def model_from_env() -> TextModel | None:
    model_id = os.getenv("BEDROCK_MODEL_ID", "").strip()
    if not model_id:
        return None
    return BedrockModel(model_id, os.getenv("BEDROCK_REGION") or os.getenv("AWS_REGION", "ap-south-1"))
