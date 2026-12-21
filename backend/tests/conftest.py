import os

import pytest


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    """Tests must never reach AWS, whatever the developer's shell has configured."""
    for name in list(os.environ):
        if name.startswith(("SAMARIUM_", "BEDROCK_")) or name == "AWS_LAMBDA_FUNCTION_NAME":
            monkeypatch.delenv(name)
