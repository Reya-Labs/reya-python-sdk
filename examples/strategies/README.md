# Strategy examples

Small programs that combine market data, order entry and protection the way a trading bot does.
Try them on devnet1 first.

| File | What it does | Needs a signer |
|---|---|---|
| [`mark_feed.py`](./mark_feed.py) | A reconnecting, staleness-aware mark-price feed for one perp market. | No |
| [`price_cross_entry.py`](./price_cross_entry.py) | Enters once when the mark crosses a level, then arms a stop-loss on the whole position. | Yes: the client loads it from `.env`. A dry run signs and sends nothing. |
| [`chase_limit_order.py`](./chase_limit_order.py) | Rests a post-only order at the best price on its own side and follows that price until it fills. | Yes. A dry run signs and sends nothing. |

## The mark and how fast this reacts

Reya's mark price is recalculated once a second. Reya's own stop-loss and take-profit orders fire on that
mark, and these examples watch the same mark on the market-summary channel
(`/v2/perpMarket/{symbol}/summary`). Nothing that watches the mark can act on a price touched and
reversed within one second. A program also adds its own network time to the API. For a move shorter than
that, rest a limit order on the book.

A mark older than 10 seconds counts as stale, the same limit Reya's own triggers use. A crossing that
happens while the feed is stale or reconnecting is reported, never fired late.

## `mark_feed.py`

```bash
python -m examples.strategies.mark_feed ETHRUSDPERP
```

- Prints each new mark and its age.
- The SDK reconnects and re-subscribes after a `1012`/`1013` close. If it runs out of reconnect attempts,
  the feed starts it again.
- A slow consumer drops the oldest marks, never the newest.

## `price_cross_entry.py`

```bash
python -m examples.strategies.price_cross_entry --symbol ETHRUSDPERP --direction down --level 2492 \
    --side sell --notional 30 --stop-px 2560          # dry run; add --live to send
```

1. **Waits for a crossing.** It fires when the previous fresh mark was on the other side of `--level` and
   the new one is at or past it. Touching the level counts. If the level is already passed at start, it
   waits until the mark moves 0.5% back first. If the crossing mark is already past `--stop-px`, it doesn't
   enter.
2. **Sends one IOC limit order** at the mark plus or minus `--bound-bps` (default 25), rounded toward the
   mark to the market's tick. The size is `--notional` at that limit price, rounded down to the market's
   quantity step. It says the real size first: $30 of SOL at 108.15 becomes 0.27 SOL (about $29.20), and
   0.28 would be about $30.28.
3. **Waits until the fill shows in the position**, then arms a `STOP_LOSS` that protects the whole
   position, with an IOC child that may fill up to 1% beyond the trigger.

Without `--live` it prints both orders and sends nothing.

It never resends an entry whose outcome is unclear. A timeout, a dropped connection or
`ORDER_OUTCOME_UNKNOWN_ERROR` stops it with the `clientOrderId` to reconcile. If the stop can't be armed,
for any reason, it says **POSITION UNPROTECTED** so you can arm one by hand. If the stop request's own
outcome is unclear, it gives the stop's `clientOrderId` to check in `openOrders` instead of sending it again.

Configure it like the other examples, from `.env`:
- `PERP_ACCOUNT_ID_1`: your account ID;
- `PERP_WALLET_ADDRESS_1`: your owner wallet;
- `PERP_PRIVATE_KEY_1`: the signer you approved on the API Keys page;
- the environment values from `.env.example`, plus `REYA_DEX_ID=1` on devnet1 (the exchange ID devnet1 registers).

Use a dedicated account, so the strategy's position and its stop are its own.

**Rate limits.** One run uses two create operations, the entry and the stop. The Standard tier allows 60 a
minute with a burst of 5 per account.

**Going further:**
- **Repeat:** after a firing, wait until the mark moves back past a band before arming again.
- **Take-profit:** add a `TAKE_PROFIT`; it forms an OCO pair with the stop.
- **Pairs:** give each leg its own entry and its own stop. A stop fires on its own market's mark, so a
  rule like "close both legs when ETH hits X" needs your program to send the second leg's close.

## `chase_limit_order.py`

```bash
python -m examples.strategies.chase_limit_order --symbol ETHRUSDPERP --side buy --qty 0.01 \
    --max-distance-pct 1          # dry run; add --live to send
```

A "chase" order, run by your program. The venue sees an ordinary post-only limit order that is modified
now and then. Every five seconds it reads the book and:

1. **Leaves out your own orders** that are in it, so that it follows other people's best price and not its
   own. Orders that wait for a trigger price, and TWAPs, are not in the book.
2. **Joins that price** with `modify_order` when it moved, and never steps ahead of it. A price counts only
   if it was already there five seconds earlier: an order shown for a moment doesn't pull yours along.
3. **Stays within `--max-distance-pct`** (default 1, at most 5) of the price it started at. There it rests,
   and follows again when the best price comes back.
4. **Sets the expiry an hour ahead** with every modify, and renews it when ten minutes are left. If you stop
   the program, the order stays at its last price and expires within the hour.

It ends when the order fills or is cancelled, when somebody else changed it, or when a modify is refused for
a reason that won't pass. What to know about `modify_order` here:

- It keeps the order's ID and restates its **total** size, filled part included. A fill at the same moment
  can't make the order bigger: a total that isn't above what has filled is refused.
- A post-only modify that would cross is refused, and the order stays where it was.
- Any modify but a smaller size costs the order its place in the queue.
- Time in force can't change, so the order is GTT from the start. The engine takes a GTT order off the book
  60 seconds before its expiry.
- Creates and modifies share one budget: 60 a minute with a burst of 5 on the Standard tier. One chase uses at
  most 12.
