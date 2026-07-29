import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest
from fastapi import BackgroundTasks, HTTPException

from api.routes.portfolios import (
    CreatePortfolioRequest, UpdateConfigRequest, update_portfolio_config,
)


def test_create_portfolio_request_has_sector_weights():
    fields = CreatePortfolioRequest.model_fields
    assert "sector_weights" in fields


def test_create_portfolio_request_sector_weights_optional():
    req = CreatePortfolioRequest(
        id="test", name="Test", universe="largecap", starting_capital=10000
    )
    assert req.sector_weights is None


@pytest.mark.parametrize("key", ["active", "status", "incubating", "mode", "paper_trading"])
def test_generic_config_update_rejects_registry_owned_keys(key):
    with pytest.raises(HTTPException) as exc:
        update_portfolio_config(
            UpdateConfigRequest(changes={key: "anything"}),
            BackgroundTasks(),
            portfolio_id="max",
        )
    assert exc.value.status_code == 400
