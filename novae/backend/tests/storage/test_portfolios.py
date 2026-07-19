import pytest

from novae_api.storage.database import Database
from novae_api.storage.portfolios import PortfolioStore


def store(tmp_path) -> PortfolioStore:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    return PortfolioStore(database)


def test_portfolio_crud_is_owner_isolated_and_idempotent(tmp_path) -> None:
    positions = store(tmp_path)

    created = positions.upsert(
        "owner-a",
        market="A",
        symbol="600000",
        name="浦发银行",
        quantity=100,
        average_cost=10.5,
    )
    updated = positions.upsert(
        "owner-a",
        market="A",
        symbol="600000",
        name="浦发银行",
        quantity=200,
        average_cost=11,
    )

    assert created.id == updated.id
    assert updated.quantity == 200
    assert updated.average_cost == 11
    assert positions.list_positions("owner-b") == []
    assert positions.list_positions("owner-a") == [updated]

    positions.remove("owner-b", market="A", symbol="600000")
    assert positions.list_positions("owner-a") == [updated]

    positions.remove("owner-a", market="A", symbol="600000")
    assert positions.list_positions("owner-a") == []


@pytest.mark.parametrize(
    ("owner", "quantity", "average_cost", "message"),
    [
        ("", 100, 10, "owner id"),
        ("owner", 0, 10, "quantity"),
        ("owner", 100, 0, "average cost"),
    ],
)
def test_portfolio_store_rejects_invalid_values(
    tmp_path,
    owner: str,
    quantity: float,
    average_cost: float,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        store(tmp_path).upsert(
            owner,
            market="A",
            symbol="600000",
            name="浦发银行",
            quantity=quantity,
            average_cost=average_cost,
        )
