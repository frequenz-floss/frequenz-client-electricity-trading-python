# License: MIT
# Copyright © 2023 Frequenz Energy-as-a-Service GmbH

"""Tests for the methods in the client."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, Mock

import pytest

# pylint: disable=no-member
from frequenz.api.electricity_trading.v1 import electricity_trading_pb2
from google.protobuf import timestamp_pb2
from typing_extensions import Any, Generator

from frequenz.client.electricity_trading import (
    Client,
    Currency,
    DeliveryArea,
    DeliveryDuration,
    DeliveryPeriod,
    EnergyMarketCodeType,
    MarketActor,
    MarketSide,
    Order,
    OrderDetail,
    OrderExecutionOption,
    OrderState,
    OrderType,
    Power,
    Price,
    StateDetail,
    StateReason,
    TradeState,
)


class _FakeAsyncIterable:
    def __aiter__(self) -> Any:
        """Iterate over the fake async iterable."""
        return self

    async def __anext__(self) -> Any:
        """Return the next item in the async iterable."""
        raise StopAsyncIteration


@dataclass
class SetupParams:  # pylint: disable=too-many-instance-attributes
    """Parameters for the setup of the test suite."""

    client: Client
    mock_stub: AsyncMock
    gridpool_id: int
    delivery_area: DeliveryArea
    delivery_period: DeliveryPeriod
    order_type: OrderType
    side: MarketSide
    price: Price
    quantity: Power
    order_execution_option: OrderExecutionOption
    valid_until: datetime


@pytest.fixture
def set_up() -> Generator[Any, Any, Any]:
    """Set up the test suite."""
    # Create a mock client and stub
    client = Client("grpc://unknown.host", connect=False)
    mock_stub = AsyncMock()
    client._stub = mock_stub  # pylint: disable=protected-access

    # Set up the parameters for the orders
    # Setting delivery start to the next day 12:00
    delivery_start = (datetime.now(timezone.utc) + timedelta(days=1)).replace(
        hour=12, minute=0, second=0, microsecond=0
    )
    gridpool_id = 123
    delivery_area = DeliveryArea(code="DE", code_type=EnergyMarketCodeType.EUROPE_EIC)
    delivery_period = DeliveryPeriod(
        start=delivery_start,
        duration=DeliveryDuration.MINUTES_15,
    )
    order_type = OrderType.LIMIT
    side = MarketSide.BUY
    price = Price(amount=Decimal("50"), currency=Currency.EUR)
    quantity = Power(mw=Decimal("0.1"))
    order_execution_option = OrderExecutionOption.AON
    valid_until = delivery_start + timedelta(hours=3)

    yield SetupParams(
        client=client,
        mock_stub=mock_stub,
        gridpool_id=gridpool_id,
        delivery_area=delivery_area,
        delivery_period=delivery_period,
        order_type=order_type,
        side=side,
        price=price,
        quantity=quantity,
        order_execution_option=order_execution_option,
        valid_until=valid_until,
    )


# pylint: disable=redefined-outer-name
def set_up_order_detail_response(
    set_up: SetupParams,
    order_id: int = 1,
) -> electricity_trading_pb2.OrderDetail:
    """Set up an order detail response."""
    return OrderDetail(
        order_id=order_id,
        order=Order(
            delivery_area=set_up.delivery_area,
            delivery_period=set_up.delivery_period,
            type=set_up.order_type,
            side=set_up.side,
            price=set_up.price,
            quantity=set_up.quantity,
            execution_option=set_up.order_execution_option,
        ),
        state_detail=StateDetail(
            state=OrderState.ACTIVE,
            state_reason=StateReason.ADD,
            market_actor=MarketActor.USER,
        ),
        open_quantity=Power(mw=Decimal("5.00")),
        filled_quantity=Power(mw=Decimal("0.00")),
        create_time=set_up.delivery_period.start - timedelta(hours=2),
        modification_time=set_up.delivery_period.start - timedelta(hours=1),
    ).to_pb()


async def test_stream_gridpool_orders(set_up: SetupParams) -> None:
    """Test the method streaming gridpool orders."""
    set_up.mock_stub.ReceiveGridpoolOrdersStream = Mock(
        return_value=_FakeAsyncIterable()
    )

    _ = set_up.client.gridpool_orders_stream(set_up.gridpool_id).new_receiver()
    await asyncio.sleep(0)

    set_up.mock_stub.ReceiveGridpoolOrdersStream.assert_called_once()
    args, _ = set_up.mock_stub.ReceiveGridpoolOrdersStream.call_args
    assert args[0].gridpool_id == set_up.gridpool_id


async def test_stream_gridpool_orders_with_optional_inputs(set_up: SetupParams) -> None:
    """Test the method streaming gridpool orders with some fields to filter for."""
    set_up.mock_stub.ReceiveGridpoolOrdersStream = Mock(
        return_value=_FakeAsyncIterable()
    )

    # Fields to filter for
    order_states = [OrderState.ACTIVE]
    tag = "test-tag"
    expected_order_ids = [1, 2]
    order_ids = expected_order_ids.copy()

    stream = set_up.client.gridpool_orders_stream(
        set_up.gridpool_id,
        order_states=order_states,
        tag=tag,
        order_ids=order_ids,
    )

    order_ids.append(3)
    same_stream = set_up.client.gridpool_orders_stream(
        set_up.gridpool_id,
        order_states=order_states,
        tag=tag,
        order_ids=expected_order_ids,
    )
    assert same_stream is stream

    _ = stream.new_receiver()
    await asyncio.sleep(0)

    set_up.mock_stub.ReceiveGridpoolOrdersStream.assert_called_once()
    args, _ = set_up.mock_stub.ReceiveGridpoolOrdersStream.call_args
    assert args[0].gridpool_id == set_up.gridpool_id
    assert args[0].filter.states == [
        order_state.to_pb() for order_state in order_states
    ]
    assert args[0].filter.tag == tag
    assert args[0].filter.order_ids == expected_order_ids
    await stream.stop()


async def test_stream_gridpool_orders_with_empty_order_ids(
    set_up: SetupParams,
) -> None:
    """Test that empty and omitted order IDs share a stream."""
    set_up.mock_stub.ReceiveGridpoolOrdersStream = Mock(
        return_value=_FakeAsyncIterable()
    )

    stream = set_up.client.gridpool_orders_stream(
        set_up.gridpool_id,
        order_ids=[],
    )
    same_stream = set_up.client.gridpool_orders_stream(set_up.gridpool_id)

    assert same_stream is stream

    _ = stream.new_receiver()
    await asyncio.sleep(0)
    set_up.mock_stub.ReceiveGridpoolOrdersStream.assert_called_once()
    await stream.stop()


async def test_stream_gridpool_trades(
    set_up: SetupParams,
) -> None:
    """Test the method streaming gridpool trades."""
    set_up.mock_stub.ReceiveGridpoolTradesStream = Mock(
        return_value=_FakeAsyncIterable()
    )

    _ = set_up.client.gridpool_trades_stream(
        gridpool_id=set_up.gridpool_id, market_side=set_up.side
    ).new_receiver()
    await asyncio.sleep(0)

    set_up.mock_stub.ReceiveGridpoolTradesStream.assert_called_once()
    args, _ = set_up.mock_stub.ReceiveGridpoolTradesStream.call_args
    assert args[0].gridpool_id == set_up.gridpool_id
    assert args[0].filter.side == set_up.side.to_pb()


async def test_receive_public_trades(
    set_up: SetupParams,
) -> None:
    """Test the method receiving public trades."""
    set_up.mock_stub.ReceivePublicTradesStream = Mock(return_value=_FakeAsyncIterable())

    # Fields to filter for
    trade_states = [TradeState.ACTIVE]

    _ = set_up.client.receive_public_trades(states=trade_states).new_receiver()
    await asyncio.sleep(0)

    set_up.mock_stub.ReceivePublicTradesStream.assert_called_once()
    args, _ = set_up.mock_stub.ReceivePublicTradesStream.call_args
    assert args[0].filter.states == [
        trade_state.to_pb() for trade_state in trade_states
    ]


async def test_create_gridpool_order(
    set_up: SetupParams,
) -> None:
    """
    Test the method creating a gridpool order.

    The input parameters are all the mandatory fields and one optional field.
    """
    # Setup the expected response with valid values,
    # especially so that the DeliveryPeriod does not raise an error
    order_detail_response = set_up_order_detail_response(set_up)
    mock_response = electricity_trading_pb2.CreateGridpoolOrderResponse(
        order_detail=order_detail_response
    )
    set_up.mock_stub.CreateGridpoolOrder.return_value = mock_response

    await set_up.client.create_gridpool_order(
        gridpool_id=set_up.gridpool_id,
        delivery_area=set_up.delivery_area,
        delivery_period=set_up.delivery_period,
        order_type=set_up.order_type,
        side=set_up.side,
        price=set_up.price,
        quantity=set_up.quantity,
        execution_option=set_up.order_execution_option,  # optional field
    )

    set_up.mock_stub.CreateGridpoolOrder.assert_called_once()
    args, _ = set_up.mock_stub.CreateGridpoolOrder.call_args
    assert args[0].gridpool_id == set_up.gridpool_id
    assert args[0].order.type == set_up.order_type.to_pb()
    assert args[0].order.quantity == set_up.quantity.to_pb()
    assert args[0].order.price == set_up.price.to_pb()
    assert args[0].order.delivery_period == set_up.delivery_period.to_pb()
    assert args[0].order.delivery_area == set_up.delivery_area.to_pb()
    assert args[0].order.execution_option == set_up.order_execution_option.to_pb()


async def test_update_gridpool_order(
    set_up: SetupParams,
) -> None:
    """Test the method updating a gridpool order."""
    # Setup the expected response with valid values,
    # especially so that the DeliveryPeriod does not raise an error
    order_detail_response = set_up_order_detail_response(set_up)
    mock_response = electricity_trading_pb2.UpdateGridpoolOrderResponse(
        order_detail=order_detail_response
    )
    set_up.mock_stub.UpdateGridpoolOrder.return_value = mock_response

    await set_up.client.update_gridpool_order(
        gridpool_id=set_up.gridpool_id,
        order_id=1,
        quantity=set_up.quantity,
        valid_until=set_up.valid_until,
    )

    valid_until_pb = timestamp_pb2.Timestamp()
    valid_until_pb.FromDatetime(set_up.valid_until)

    set_up.mock_stub.UpdateGridpoolOrder.assert_called_once()
    args, _ = set_up.mock_stub.UpdateGridpoolOrder.call_args
    assert args[0].update_order_fields.quantity == set_up.quantity.to_pb()
    assert args[0].update_order_fields.valid_until == valid_until_pb
    # Test that other fields e.g. price are not set
    assert not args[0].update_order_fields.HasField(
        "price"
    ), "Price field should not be set."


async def test_cancel_gridpool_order(
    set_up: SetupParams,
) -> None:
    """Test the method cancelling gridpool orders."""
    # Setup the expected response with valid values,
    # especially so that the DeliveryPeriod does not raise an error
    order_detail_response = set_up_order_detail_response(set_up)
    mock_response = electricity_trading_pb2.CancelGridpoolOrderResponse(
        order_detail=order_detail_response
    )

    # Order to cancel
    order_id = 1

    set_up.mock_stub.CancelGridpoolOrder.return_value = mock_response

    await set_up.client.cancel_gridpool_order(
        gridpool_id=set_up.gridpool_id, order_id=order_id
    )

    set_up.mock_stub.CancelGridpoolOrder.assert_called_once()
    args, _ = set_up.mock_stub.CancelGridpoolOrder.call_args
    assert args[0].gridpool_id == set_up.gridpool_id
    assert args[0].order_id == order_id


async def test_list_gridpool_orders(
    set_up: SetupParams,
) -> None:
    """Test the method listing gridpool orders."""
    # Setup the expected response with valid values,
    # especially so that the DeliveryPeriod does not raise an error
    order_detail_response = set_up_order_detail_response(set_up)
    mock_response = electricity_trading_pb2.ListGridpoolOrdersResponse(
        order_details=[order_detail_response]
    )
    set_up.mock_stub.ListGridpoolOrders.return_value = mock_response

    # Fields to filter for
    side = MarketSide.BUY
    order_states = [OrderState.ACTIVE]
    tag = "test-tag"
    order_ids = [1, 2]

    orders = [
        order
        async for order in set_up.client.list_gridpool_orders(
            gridpool_id=set_up.gridpool_id,
            side=side,
            order_states=order_states,
            tag=tag,
            order_ids=order_ids,
        )
    ]

    set_up.mock_stub.ListGridpoolOrders.assert_called_once()
    args, _ = set_up.mock_stub.ListGridpoolOrders.call_args
    assert args[0].filter.states == [
        order_state.to_pb() for order_state in order_states
    ]
    assert args[0].filter.side == side.to_pb()
    assert args[0].filter.tag == tag
    assert args[0].filter.order_ids == order_ids
    assert len(orders) == len(mock_response.order_details)


@pytest.mark.parametrize(
    "price, quantity, delivery_period, valid_until, execution_option, expected_exception",
    [
        # Invalid price: too many decimal places
        (
            Price(amount=Decimal("50.123"), currency=Currency.EUR),
            Power(mw=Decimal("0.1")),
            DeliveryPeriod(
                start=(datetime.now(timezone.utc) + timedelta(days=1)),
                duration=DeliveryDuration.MINUTES_60,
            ),
            None,
            OrderExecutionOption.AON,  # Using AON here but valid_until is None
            ValueError,
        ),
        # Invalid quantity: too many decimal places
        (
            Price(amount=Decimal("50"), currency=Currency.EUR),
            Power(mw=Decimal("0.1234")),
            DeliveryPeriod(
                start=(datetime.now(timezone.utc) + timedelta(days=1)),
                duration=DeliveryDuration.MINUTES_60,
            ),
            None,
            OrderExecutionOption.AON,
            ValueError,
        ),
        # Invalid delivery period: start time in the past
        (
            Price(amount=Decimal("50"), currency=Currency.EUR),
            Power(mw=Decimal("0.1")),
            DeliveryPeriod(
                start=(datetime.now(timezone.utc) - timedelta(days=1)),
                duration=DeliveryDuration.MINUTES_60,
            ),
            None,
            OrderExecutionOption.AON,
            ValueError,
        ),
        # Invalid valid_until: time in the past
        (
            Price(amount=Decimal("50"), currency=Currency.EUR),
            Power(mw=Decimal("0.1")),
            DeliveryPeriod(
                start=(datetime.now(timezone.utc) + timedelta(days=1)),
                duration=DeliveryDuration.MINUTES_60,
            ),
            datetime.now(timezone.utc) - timedelta(hours=1),
            OrderExecutionOption.UNSPECIFIED,  # Using an option that allows valid_until
            ValueError,
        ),
        # AON execution option with valid_until set (not allowed)
        (
            Price(amount=Decimal("50"), currency=Currency.EUR),
            Power(mw=Decimal("0.1")),
            DeliveryPeriod(
                start=(datetime.now(timezone.utc) + timedelta(days=1)),
                duration=DeliveryDuration.MINUTES_60,
            ),
            datetime.now(timezone.utc) + timedelta(days=1),
            OrderExecutionOption.AON,  # Invalid case with AON and valid_until set
            ValueError,
        ),
    ],
)
async def test_create_gridpool_order_with_invalid_params(
    # pylint: disable=too-many-arguments, too-many-positional-arguments
    set_up: SetupParams,
    price: Price,
    quantity: Power,
    delivery_period: DeliveryPeriod,
    valid_until: datetime,
    execution_option: OrderExecutionOption,
    expected_exception: type[BaseException],
) -> None:
    """Test creating an order with invalid input parameters."""
    with pytest.raises(expected_exception):
        await set_up.client.create_gridpool_order(
            gridpool_id=set_up.gridpool_id,
            delivery_area=set_up.delivery_area,
            delivery_period=delivery_period,
            order_type=OrderType.LIMIT,
            side=MarketSide.BUY,
            price=price,
            quantity=quantity,
            execution_option=execution_option,
            valid_until=valid_until,
        )


@pytest.mark.parametrize(
    "price, quantity, valid_until, expected_exception",
    [
        # Invalid price: too many decimal places
        (
            Price(amount=Decimal("50.123"), currency=Currency.EUR),
            Power(mw=Decimal("0.1")),
            None,
            ValueError,
        ),
        # Invalid quantity: too many decimal places
        (
            Price(amount=Decimal("50"), currency=Currency.EUR),
            Power(mw=Decimal("0.1234")),
            None,
            ValueError,
        ),
        # Invalid valid_until: time in the past
        (
            Price(amount=Decimal("50"), currency=Currency.EUR),
            Power(mw=Decimal("0.1")),
            datetime.now(timezone.utc) - timedelta(hours=1),
            ValueError,
        ),
    ],
)
async def test_update_gridpool_order_with_invalid_params(  # pylint: disable=too-many-arguments
    set_up: SetupParams,
    price: Price,
    quantity: Power,
    valid_until: datetime,
    expected_exception: type[BaseException],
) -> None:
    """Test updating an order with invalid input parameters."""
    with pytest.raises(expected_exception):
        await set_up.client.update_gridpool_order(
            gridpool_id=set_up.gridpool_id,
            order_id=1,
            price=price,
            quantity=quantity,
            valid_until=valid_until,
        )


async def test_receive_public_order_book(
    set_up: SetupParams,
) -> None:
    """Test the method receiving public order book."""
    set_up.mock_stub.ReceivePublicOrderBookStream = Mock(
        return_value=_FakeAsyncIterable()
    )

    _ = set_up.client.receive_public_order_book(
        delivery_period=set_up.delivery_period,
        delivery_area=set_up.delivery_area,
        side=set_up.side,
    ).new_receiver()
    await asyncio.sleep(0)

    set_up.mock_stub.ReceivePublicOrderBookStream.assert_called_once()
    args, _ = set_up.mock_stub.ReceivePublicOrderBookStream.call_args
    assert args[0].filter.delivery_period == set_up.delivery_period.to_pb()
    assert args[0].filter.delivery_area == set_up.delivery_area.to_pb()
    assert args[0].filter.side == set_up.side.to_pb()
