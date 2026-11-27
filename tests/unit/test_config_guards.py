"""Well-known development secrets are refused outside development/test."""

from __future__ import annotations

import pytest
from omnibrain.core.config import DEV_SANDBOX_TOKEN, Settings


@pytest.mark.parametrize("env", ["staging", "production"])
@pytest.mark.parametrize("token", [DEV_SANDBOX_TOKEN, ""])
def test_dev_or_empty_sandbox_token_refused_outside_dev(env, token):
    with pytest.raises(ValueError, match="OMNIBRAIN_SANDBOX_TOKEN"):
        Settings(_env_file=None, env=env, sandbox_token=token)


@pytest.mark.parametrize("env", ["development", "test"])
def test_dev_sandbox_token_allowed_in_dev(env):
    assert Settings(_env_file=None, env=env, sandbox_token=DEV_SANDBOX_TOKEN).sandbox_token == DEV_SANDBOX_TOKEN


def test_real_token_accepted_in_production():
    assert Settings(_env_file=None, env="production", sandbox_token="x" * 43).env == "production"
