"""Whether an accepted order really came with the stops it was sent with."""

from typing import Any, TypeVar

from sdk.async_exec_api.create_order_response import CreateOrderResponse as WsCreateOrderResponse
from sdk.open_api.models.create_order_response import CreateOrderResponse
from sdk.open_api.models.order_type import OrderType

Response = TypeVar("Response", CreateOrderResponse, WsCreateOrderResponse)


class StopsUnconfirmedError(RuntimeError):
    """The order was accepted, but the answer does not confirm the stops sent with it.

    A server from before attached stops ignores them. `response` is the whole
    answer, with the `order_id` of the accepted order. It can have filled already,
    so look at your open orders, positions and executions before sending anything
    again: a retry can open a second position.
    """

    def __init__(self, message: str, response: CreateOrderResponse | WsCreateOrderResponse) -> None:
        super().__init__(message)
        self.response = response


def require_stops_placed(payload: dict[str, Any], response: Response) -> Response:
    """Return `response` if it names every stop of the `payload` that was sent.

    By type, and each with an ID that no other order of the answer has.
    """
    asked = sorted(stop["orderType"] for stop in payload.get("attachedTriggers", ()))
    placed = sorted(stop.order_type.value for stop in response.attached_triggers or ())
    ids = {response.order_id, *(stop.order_id for stop in response.attached_triggers or () if stop.order_id)}
    if not asked or (asked == placed and len(ids) == len(placed) + 1):
        return response
    raise StopsUnconfirmedError(
        (
            "Entry accepted, stops unconfirmed. Reconcile before retrying."
            if payload["orderType"] == OrderType.LIMIT.value
            else "Stop accepted, its pair unconfirmed. Reconcile before retrying."
        ),
        response,
    )
