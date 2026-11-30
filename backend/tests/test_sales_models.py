from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base, create_database_engine
from backend.app.money import MAX_INT64, MAX_PRICE_CENTS, MAX_QUANTITY_MILLI
from backend.app.money import line_total_cents
from backend.app.models import Product, Sale, SaleItem, StockMovement


@pytest.fixture
def database(tmp_path):
    database_file = tmp_path / "sales-models" / "test.db"
    engine = create_database_engine(f"sqlite:///{database_file.as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        yield factory
    finally:
        engine.dispose()


def make_records(session):
    product = Product(
        sku="SALE-MODEL-001",
        name="Model sale product",
        unit="item",
        cost_price=Decimal("1.00"),
        selling_price=Decimal("2.00"),
        reorder_level=0,
        safety_stock=0,
        lead_time_days=0,
    )
    session.add(product)
    session.commit()

    sale = Sale(
        sold_at=datetime(2025, 1, 1, 10, 0),
        total_amount=Decimal("2.25"),
    )
    movement = StockMovement(
        product_id=product.id,
        movement_type="ISSUE",
        quantity=Decimal("1.125"),
        quantity_before=Decimal("2.000"),
        quantity_after=Decimal("0.875"),
    )
    session.add_all([sale, movement])
    session.commit()
    return product, sale, movement


def test_sale_item_preserves_product_snapshot_and_links_issue_movement(database):
    with database() as session:
        product, sale, movement = make_records(session)
        item = SaleItem(
            sale_id=sale.id,
            product_id=product.id,
            stock_movement_id=movement.id,
            product_sku=product.sku,
            product_name=product.name,
            quantity=Decimal("1.125"),
            unit_price=Decimal("2.00"),
            line_total=Decimal("2.25"),
        )
        session.add(item)
        session.commit()
        session.refresh(item)

        assert item.sale_id == sale.id
        assert item.product_id == product.id
        assert item.stock_movement_id == movement.id
        assert item.quantity == Decimal("1.125")
        assert item.product_name == "Model sale product"


@pytest.mark.parametrize(
    ("quantity_milli", "unit_price_cents", "line_total_cents"),
    [
        ("1000.4", "200", "200"),
        ("1000", "200.1", "200"),
        ("1125", "200", "226"),
    ],
    ids=["quantity-scale", "price-scale", "line-total-arithmetic"],
)
def test_sale_item_database_constraints_reject_invalid_money_or_quantity(
    database, quantity_milli, unit_price_cents, line_total_cents
):
    with database() as session:
        product, sale, movement = make_records(session)
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO sale_items "
                    "(sale_id, product_id, stock_movement_id, product_sku, product_name, "
                    "quantity_milli, unit_price_cents, line_total_cents) "
                    "VALUES (:sale_id, :product_id, :movement_id, :sku, :name, "
                    ":quantity, :unit_price, :line_total)"
                ),
                {
                    "sale_id": sale.id,
                    "product_id": product.id,
                    "movement_id": movement.id,
                    "sku": product.sku,
                    "name": product.name,
                    "quantity": quantity_milli,
                    "unit_price": unit_price_cents,
                    "line_total": line_total_cents,
                },
            )


def test_sale_item_rejects_reuse_of_a_stock_movement(database):
    with database() as session:
        product, sale, movement = make_records(session)
        session.add(
            SaleItem(
                sale_id=sale.id,
                product_id=product.id,
                stock_movement_id=movement.id,
                product_sku=product.sku,
                product_name=product.name,
                quantity=Decimal("1.125"),
                unit_price=Decimal("2.00"),
                line_total=Decimal("2.25"),
            )
        )
        session.commit()
        session.add(
            SaleItem(
                sale_id=sale.id,
                product_id=product.id,
                stock_movement_id=movement.id,
                product_sku=product.sku,
                product_name=product.name,
                quantity=Decimal("1.125"),
                unit_price=Decimal("2.00"),
                line_total=Decimal("2.25"),
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_sqlite_exact_line_check_accepts_boundary_values_and_rejects_overflow(database):
    with database() as session:
        product, sale, _ = make_records(session)
        max_quantity_milli = (MAX_INT64 * 1000) // MAX_PRICE_CENTS
        while line_total_cents(
            Decimal(max_quantity_milli).scaleb(-3),
            Decimal(MAX_PRICE_CENTS).scaleb(-2),
        ) > MAX_INT64:
            max_quantity_milli -= 1

        cases = [
            (1, 499, 0),
            (1, 500, 1),
            (1, 501, 1),
            (MAX_QUANTITY_MILLI, 1, line_total_cents(Decimal(MAX_QUANTITY_MILLI).scaleb(-3), Decimal("0.01"))),
            (1, MAX_PRICE_CENTS, line_total_cents(Decimal("0.001"), Decimal(MAX_PRICE_CENTS).scaleb(-2))),
            (max_quantity_milli, MAX_PRICE_CENTS, line_total_cents(Decimal(max_quantity_milli).scaleb(-3), Decimal(MAX_PRICE_CENTS).scaleb(-2))),
        ]
        movements = []
        for quantity_milli, _price_cents, _line_cents in cases:
            quantity = Decimal(quantity_milli).scaleb(-3)
            movement = StockMovement(
                product_id=product.id,
                movement_type="ISSUE",
                quantity=quantity,
                quantity_before=quantity,
                quantity_after=Decimal("0.000"),
            )
            movements.append(movement)
        session.add_all(movements)
        session.flush()

        statement = text(
            "INSERT INTO sale_items "
            "(sale_id,product_id,stock_movement_id,product_sku,product_name,"
            "quantity_milli,unit_price_cents,line_total_cents) "
            "VALUES (:sale,:product,:movement,:sku,:name,:quantity,:price,:total)"
        )
        for movement, (quantity_milli, price_cents, line_cents) in zip(movements, cases):
            session.execute(
                statement,
                {
                    "sale": sale.id,
                    "product": product.id,
                    "movement": movement.id,
                    "sku": product.sku,
                    "name": product.name,
                    "quantity": quantity_milli,
                    "price": price_cents,
                    "total": line_cents,
                },
            )
        session.commit()

        invalid_movement = StockMovement(
            product_id=product.id,
            movement_type="ISSUE",
            quantity=Decimal(max_quantity_milli + 1).scaleb(-3),
            quantity_before=Decimal(max_quantity_milli + 1).scaleb(-3),
            quantity_after=Decimal("0.000"),
        )
        session.add(invalid_movement)
        session.flush()
        with pytest.raises(IntegrityError):
            session.execute(
                statement,
                {
                    "sale": sale.id,
                    "product": product.id,
                    "movement": invalid_movement.id,
                    "sku": product.sku,
                    "name": product.name,
                    "quantity": max_quantity_milli + 1,
                    "price": MAX_PRICE_CENTS,
                    "total": MAX_INT64,
                },
            )
