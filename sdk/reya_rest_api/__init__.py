"""
Reya Trading SDK - Client for interacting with Reya Trading API.

This package provides a client for interacting with the Reya Trading REST API,
allowing users to create and manage trading orders.
"""

from sdk.reya_rest_api.attached_stops import StopsUnconfirmedError
from sdk.reya_rest_api.client import ReyaTradingClient
from sdk.reya_rest_api.config import TradingConfig, get_spot_config

__all__ = ["ReyaTradingClient", "StopsUnconfirmedError", "TradingConfig", "get_spot_config"]
