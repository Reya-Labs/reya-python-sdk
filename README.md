# Reya Python SDK

This repository contains a Python SDK for interacting with the Reya ecosystem. It provides tools for subscribing to the Reya WebSocket for market data updates and executing on-chain actions via RPC.

## Versioning

The SDK uses a 4-digit semantic versioning scheme: `X.Y.Z.W`

- **X.Y.Z**: Matches the first three digits of the API specifications tag (major.minor.patch)
- **W**: Build number that increments automatically for SDK-only changes

For example, if the API specs are at version `2.0.3`, the SDK versions will be `2.0.3.0`, `2.0.3.1`, `2.0.3.2`, etc. When the API specs update to `2.0.4`, the SDK will reset to `2.0.4.0`.

This ensures the SDK version always reflects compatibility with the underlying API specifications while allowing for independent SDK improvements and bug fixes.

## Features

### REST API Client

- **Wallet Resource**
    - Get wallet accounts via `/v2/wallet/{address}/accounts`
    - Get wallet positions via `/v2/wallet/{address}/positions`
    - Get open orders via `/v2/wallet/{address}/openOrders`
    - Get perpetual executions via `/v2/wallet/{address}/perpExecutions`
    - Get spot executions via `/v2/wallet/{address}/spotExecutions`
    - Get configuration via `/v2/wallet/{address}/configuration`
    - Get leverage settings via `/v2/wallet/{address}/leverages`

- **Order Entry Resource**
    - Create orders via `/v2/createOrder` (IOC, GTC, SL, TP)
    - Place RPI (Retail Price Improvement) quotes with `rpi=True` on a post-only GTC/GTT limit order (market-maker accounts, perp markets with `rpiEnabled`)
    - Cancel orders via `/v2/cancelOrder`
    - Set a perp market's leverage (up to two decimal places, e.g. `"5.34"`) via `/v2/updateLeverage`

- **Market Data Resource**
    - Get all perp markets summary via `/v2/perpMarkets/summary`
    - Get perp market summary via `/v2/perpMarket/{symbol}/summary`
    - Get all spot markets summary via `/v2/spotMarkets/summary`
    - Get spot market summary via `/v2/spotMarket/{symbol}/summary`
    - Get market perpetual executions via `/v2/market/{symbol}/perpExecutions`
    - Get the RPI depth view (public plus RPI book, with each level's RPI part) via `/v2/market/{symbol}/depthRpi`
    - Get historical candles via `/v2/candleHistory/{symbol}/{resolution}`

- **Reference Data Resource**
    - Get perp market definitions via `/v2/perpMarketDefinitions`
    - Get asset definitions via `/v2/assetDefinitions`
    - Get global fee parameters via `/v2/globalFeeParameters`
    - Get fee tiers via `/v2/feeTiers`

- **Prices Resource**
    - Get asset oracle prices via `/v2/assetOraclePrices`

### WebSocket API Client (Resource-Oriented)

- **Market Resources**
    - Subscribe to all perp markets summary via `/v2/perpMarkets/summary`
    - Subscribe to specific perp market summary via `/v2/perpMarket/{symbol}/summary`
    - Subscribe to all spot markets summary via `/v2/spotMarkets/summary`
    - Subscribe to specific spot market summary via `/v2/spotMarket/{symbol}/summary`
    - Monitor market perpetual executions via `/v2/market/{symbol}/perpExecutions`
    - Watch the RPI depth view via `/v2/market/{symbol}/depthRpi` (`ws.market.depth_rpi(symbol)`)

- **Wallet Resources**
    - Track wallet positions via `/v2/wallet/{address}/positions`
    - Monitor wallet open orders via `/v2/wallet/{address}/orderChanges`
    - Monitor wallet perpetual executions via `/v2/wallet/{address}/perpExecutions`

- **Price Resources**
    - Track asset oracle prices via `/v2/assetOraclePrices`

## API Specifications

This SDK is built from official API specifications that define the V2 endpoints:

### OpenAPI Specification
- **Location**: `specs/openapi-trading-v2.yaml`
- **Version**: OpenAPI 3.1.1
- **Purpose**: Defines all REST API endpoints, request/response models, and authentication
- **Auto-generation**: The `sdk/open_api/` module is automatically generated from this specification

### AsyncAPI Specification  
- **Location**: `specs/asyncapi-trading-v2.yaml`
- **Version**: AsyncAPI 2.6.0
- **Purpose**: Defines WebSocket message schemas and real-time data structures
- **Auto-generation**: The `sdk/async_api/` module is automatically generated from this specification

### Code Generation
The SDK uses automated code generation to ensure type safety and API compatibility:
- **REST API Generation**: `scripts/generate-api.sh` - generates Python client from OpenAPI spec
- **WebSocket Generation**: `scripts/generate-ws.sh` - generates Pydantic models from AsyncAPI spec

These specifications ensure the SDK stays in sync with the latest Reya V2 API endpoints and provide the foundation for the high-level, user-friendly interfaces in `sdk/reya_rest_api/` and `sdk/reya_websocket/`.

## Installation

Dependencies are managed with Poetry. To install Poetry, use the following command:

```bash
pipx install poetry
```

> **Note**: If `pipx` is not installed on your system, follow the [official installation guide](https://pipx.pypa.io/stable/installation/).

### Setting up with Poetry

> **Note**: If you want `poetry` to create the virtual environment in the project directory, run `poetry config virtualenvs.in-project true`. This tells Poetry to create the .venv/ folder inside each project directory instead of the default global cache.

Follow these steps to set up your development environment:

1. Clone the repository and navigate to the project directory:

```bash
git clone https://github.com/Reya-Labs/reya-python-sdk.git
cd reya-python-sdk
```

2. Create a virtual environment and install dependencies using Poetry:

```bash
poetry install
```

3. Activate the virtual environment:

```bash
source $(poetry env info --path)/bin/activate
```

This will create and activate a virtual environment with all required dependencies installed.

### Running Examples

To run the examples, make sure you have activated the virtual environment first:

```bash
source $(poetry env info --path)/bin/activate
python -m examples.rest_api.order_entry  # Run a specific example
```

## Finding Your Account ID

Before setting up your environment, you'll need to find your Reya account ID:

1. Replace `<your_wallet_address>` with your Ethereum wallet address in this URL:
   ```
   https://api.reya.xyz/v2/wallet/<your_wallet_address>/accounts
   ```

2. Open the URL in your browser. You'll see a JSON response containing your account information.

3. Note the `account_id` field from the response. This is your account ID needed for the environment setup.

For example, the response might look like:
```json
[
  {
    "account_id": "123456",
    "name": "Margin Account 1",
    "status": "OPEN",
    "updated_timestamp_ms": "1753799229000",
    "source": "reya"
  }
]
```

## Environment Setup

Create a `.env` file in the project root with the following variables:

```
ACCOUNT_ID=your_account_id
PRIVATE_KEY=your_private_key
CHAIN_ID=1729                   # Use 89346162 for testnet
REYA_WS_URL=wss://ws.reya.xyz/  # Use wss://websocket-devnet.reya-cronos.network/ for devnet1 (perpOB testnet)
REYA_API_BASE_URL=https://api.reya.xyz/v2  # Use https://api-devnet.reya-cronos.network/v2 for devnet1
OWNER_WALLET_ADDRESS=your_wallet_address    # Required: wallet address for data queries
```

### Signer vs Owner Wallet

The SDK distinguishes between two wallet concepts:

- **Signer Wallet**: The wallet that signs transactions and orders (derived from `PRIVATE_KEY`)
- **Owner Wallet**: The wallet whose data you want to query (positions, orders, balances, etc.)

In most cases, these are the same wallet (set `OWNER_WALLET_ADDRESS` to the address derived from your `PRIVATE_KEY`). However, in Reya DEX, one address can trade on behalf of another wallet. The `OWNER_WALLET_ADDRESS` is used for all wallet data query methods (`get_positions()`, `get_open_orders()`, etc.), while order signatures always use the signer wallet address.
### Resource-Based API Structure

#### REST API Structure

The REST API client is organized around the following resources:

```
ReyaTradingClient
├── wallet                           # Wallet resource
│   ├── get_accounts()               # /v2/wallet/{address}/accounts
│   ├── get_positions()              # /v2/wallet/{address}/positions
│   ├── get_open_orders()            # /v2/wallet/{address}/openOrders
│   ├── get_perp_executions()        # /v2/wallet/{address}/perpExecutions
│   ├── get_spot_executions()        # /v2/wallet/{address}/spotExecutions
│   ├── get_configuration()          # /v2/wallet/{address}/configuration
│   └── get_wallet_leverages()       # /v2/wallet/{address}/leverages (call client.get_leverages())
├── orders                           # Order Entry resource
│   ├── create_order()               # /v2/createOrder (IOC, GTC, SL, TP)
│   ├── cancel_order()               # /v2/cancelOrder
│   └── update_leverage()            # /v2/updateLeverage (call client.update_leverage(), which signs)
├── markets                          # Market Data resource
│   ├── get_perp_markets_summary()   # /v2/perpMarkets/summary
│   ├── get_perp_market_summary()    # /v2/perpMarket/{symbol}/summary
│   ├── get_spot_markets_summary()   # /v2/spotMarkets/summary
│   ├── get_spot_market_summary()    # /v2/spotMarket/{symbol}/summary
│   ├── get_market_perp_executions() # /v2/market/{symbol}/perpExecutions
│   ├── get_market_depth_rpi()       # /v2/market/{symbol}/depthRpi
│   ├── get_candles()                # /v2/candleHistory/{symbol}/{resolution}
│   └── get_asset_oracle_prices()    # /v2/assetOraclePrices
├── reference                        # Reference Data resource
│   ├── get_perp_market_definitions() # /v2/perpMarketDefinitions
│   ├── get_asset_definitions()      # /v2/assetDefinitions
│   ├── get_global_fee_parameters()  # /v2/globalFeeParameters
│   └── get_fee_tiers()              # /v2/feeTiers
```

#### WebSocket API Structure

The WebSocket API client is organized around resources:

```
ReyaSocket
├── market
│   ├── all_markets_summary             # /v2/perpMarkets/summary
│   │   ├── subscribe()
│   │   └── unsubscribe()
│   ├── market_summary(symbol)          # /v2/perpMarket/{symbol}/summary
│   │   ├── subscribe()
│   │   └── unsubscribe()
│   ├── all_spot_markets_summary        # /v2/spotMarkets/summary
│   │   ├── subscribe()
│   │   └── unsubscribe()
│   ├── spot_summary(symbol)            # /v2/spotMarket/{symbol}/summary
│   │   ├── subscribe()
│   │   └── unsubscribe()
│   ├── market_perp_executions(symbol)  # /v2/market/{symbol}/perpExecutions
│   │   ├── subscribe()
│   │   └── unsubscribe()
│   └── depth_rpi(symbol)               # /v2/market/{symbol}/depthRpi
│       ├── subscribe()
│       └── unsubscribe()
├── wallet
│   ├── positions(address)              # /v2/wallet/{address}/positions
│   │   ├── subscribe()
│   │   └── unsubscribe()
│   ├── order_changes(address)            # /v2/wallet/{address}/orderChanges
│   │   ├── subscribe()
│   │   └── unsubscribe()
│   └── perp_executions(address)        # /v2/wallet/{address}/perpExecutions
│       ├── subscribe()
│       └── unsubscribe()
├── prices
│   ├── asset_oracle_prices             # /v2/assetOraclePrices
│   │   ├── subscribe()
│   │   └── unsubscribe()
└── ping                                # /ping (heartbeat)
    ├── send_pong()
    └── receive_ping()
```

### Configuration via Environment Variables

All configuration is now handled via environment variables, making it easier to deploy and maintain:

```bash
# WebSocket URL (defaults to mainnet if not specified)
REYA_WS_URL="wss://ws.reya.xyz/"

# Connection parameters
REYA_WS_PING_INTERVAL=30     # Send ping every 30 seconds
REYA_WS_PING_TIMEOUT=10      # Wait 10 seconds for pong response
REYA_WS_CONNECTION_TIMEOUT=30 # Connection timeout in seconds
REYA_WS_RECONNECT_ATTEMPTS=3  # Number of reconnection attempts
REYA_WS_RECONNECT_DELAY=5     # Delay between reconnection attempts
REYA_WS_ENABLE_COMPRESSION=true # Enable WebSocket compression
REYA_WS_SSL_VERIFY=true       # Verify SSL certificate

```

## Examples

The repository includes example scripts demonstrating how to use the SDK:

### Available Examples

- **REST API Examples**
    - `examples/rest_api/wallet_example.py` - Comprehensive example of all wallet endpoints
    - `examples/rest_api/markets_example.py` - Using markets-related endpoints
    - `examples/rest_api/assets_example.py` - Retrieving assets information
    - `examples/rest_api/prices_example.py` - Getting price information
    - `examples/rest_api/order_entry.py` - Creating various order types
    - `examples/rest_api/perps/rpi_maker_example.py` - Placing, modifying and cancelling an RPI quote and watching the RPI depth view (dry run unless `--live`)
    - `examples/rest_api/account_info.py` - Getting open orders for a wallet

- **WebSocket Data Feed Examples**
    - `examples/websocket/market_monitoring.py` - Basic subscription to market data
    - `examples/websocket/prices_monitoring.py` - Monitoring real-time prices for an asset pair
    - `examples/websocket/wallet_monitoring.py` - Monitoring wallet positions and orders
    - `examples/consume_data_feed.py` - Working with the WebSocket data feed

- **On-chain Action Examples** (`sdk.reya_rpc`, Reya Network mainnet only)
    - `examples/rpc/bridge_in_and_deposit.py` - Bridge in and deposit funds
    - `examples/rpc/withdraw_and_bridge_out.py` - Withdraw and bridge out funds

- **Strategy Examples** (see [`examples/strategies/README.md`](examples/strategies/README.md))
    - `examples/strategies/mark_feed.py` - A reconnecting, staleness-aware mark-price feed
    - `examples/strategies/price_cross_entry.py` - Enter once when the mark crosses a level, then arm a whole-position stop-loss

### Running Examples

To run the examples, use Python from the project root with the Poetry environment activated:

```bash
# Activate the Poetry environment (if not already activated)
poetry shell

# Run an example (use the module format)
python -m examples.basic_market_data
python -m examples.trading.order_entry
```

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## License

This project is licensed under the MIT License - see the LICENSE file for details.

## Support

For any questions or support, please open a ticket on [Discord](https://discord.com/invite/reyaxyz).
