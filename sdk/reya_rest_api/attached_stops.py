"""Whether an accepted order really came with the stops it was sent with."""

from typing import TypeVar

from sdk.async_exec_api.create_order_response import CreateOrderResponse as WsCreateOrderResponse
from sdk.open_api.models.create_order_response import CreateOrderResponse
from sdk.reya_rest_api.models.orders import LimitOrderParameters, TriggerOrderParameters

Response = TypeVar("Response", CreateOrderResponse, WsCreateOrderResponse)


class StopsUnconfirmedError(RuntimeError):
    """The order was accepted, but the answer does not confirm the stops sent with it.

    A server from before attached stops ignores them. `response` is the whole
    answer, with the `order_id` of the accepted order. Look the order and its
    stops up in the open orders before sending anything again: a retry can open a
    second position.
    """

    def __init__(self, message: str, response: CreateOrderResponse | WsCreateOrderResponse) -> None:
        super().__init__(message)
        self.response = response


def require_stops_placed(params: LimitOrderParameters | TriggerOrderParameters, response: Response) -> Response:
    """Return `response` if it names every stop of `params`, by type and with an ID."""
    asked = sorted(stop.trigger_type.value for stop in params.attached_triggers)
    placed = sorted(stop.order_type.value for stop in response.attached_triggers or () if stop.order_id)
    if not asked or asked == placed:
        return response
    raise StopsUnconfirmedError(
        (
            "Entry accepted, stops unconfirmed. Reconcile before retrying."
            if isinstance(params, LimitOrderParameters)
            else "Stop accepted, its pair unconfirmed. Reconcile before retrying."
        ),
        response,
    )
