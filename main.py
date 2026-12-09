"""Pump.fun 6H paper-trading bot for the make.fun sprint.

A small, fully deterministic momentum bot. It watches every new pump.fun
coin, buys a tiny fixed stake once the coin shows real buying interest
(at least 1 SOL of real reserves and mostly buys in its recent trades),
then exits on a take-profit or after a short holding window. It never
re-enters a coin it has sold, never uses randomness, the clock, the
network, or anything outside this repository and the harness input.

Sizing is deliberately small: one buy per coin of at most 0.02 SOL
(and at most 1% of the coin's real SOL reserves, the harness cap), so
fees stay small and no single coin can hurt the account. At most five
coins are held at once, as the harness allows.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot

LAMPORTS_PER_SOL = makefun_bot.LAMPORTS_PER_SOL

# Entry: a coin needs this much real SOL in its curve before it is
# worth a stake (the harness also caps one buy at 1% of real reserves,
# so 1 SOL of reserves is what lets a 0.01 SOL buy through).
MIN_REAL_SOL_LAMPORTS = 1_000_000_000
# Entry: the coin needs at least this many recorded trades.
MIN_TRADES = 3
# Entry: buys must be at least this share of the recent traded volume.
MIN_BUY_SHARE_NUM = 1
MIN_BUY_SHARE_DEN = 2
# Size of the single buy per coin (lamports); the harness cap of 1% of
# real reserves usually binds first, at 0.01 SOL per buy.
BUY_LAMPORTS = 20_000_000
# A round trip only counts toward the guardrail when the buys total at
# least this much, so never send a smaller first buy.
MIN_BUY_LAMPORTS = 10_000_000
# Exit: take profit when the price reaches 7/5 of the realised entry.
TAKE_PROFIT_NUM = 7
TAKE_PROFIT_DEN = 5
# Exit: otherwise sell once the coin has printed this many more trades
# after entry. No stop-loss: losers are left to this time exit, because
# cutting them on a dip cost more than riding the fade in testing.
MAX_TRADES_HELD = 15
# Slippage guards. Buys tolerate a small adverse move (a bigger jump
# means the pop already happened); sells tolerate a wide one so an
# exit always executes instead of stranding the position.
BUY_SLIPPAGE_BPS = 1000
SELL_SLIPPAGE_BPS = 5000
# Keep this much cash unspent as a buffer when deciding to buy.
CASH_RESERVE_LAMPORTS = 1_000_000_000
# Recent trades remembered per coin for the buy-share filter.
RECENT_TRADES = 15


class Coin:
    """What the bot remembers about one mint, from its own events."""

    __slots__ = ("trades", "buy_vol", "sell_vol", "recent", "users")

    def __init__(self):
        self.trades = 0
        self.buy_vol = 0
        self.sell_vol = 0
        # Recent trades as (is_buy, sol_lamports), oldest first.
        self.recent = []
        self.users = []


class Position:
    """One open stake: its realised entry basis and when it started."""

    __slots__ = ("entry_cost", "entry_tokens", "entry_trades")

    def __init__(self, cost, tokens, trades):
        self.entry_cost = cost
        self.entry_tokens = tokens
        self.entry_trades = trades


class Bot:
    def __init__(self, state):
        self.coins = {}
        self.positions = {}
        # Mints already sold once: never bought again.
        self.done = set()

    def track(self, batch):
        """Fold this batch's events into the per-coin trackers."""
        for event in batch["events"]:
            kind = event["event"]
            mint = event["mint"]
            if kind == "CreateEvent":
                self.coins[mint] = Coin()
            elif kind == "TradeEvent":
                coin = self.coins.get(mint)
                if coin is None:
                    coin = Coin()
                    self.coins[mint] = coin
                coin.trades += 1
                amount = int(event["sol_amount"])
                if event["is_buy"]:
                    coin.buy_vol += amount
                else:
                    coin.sell_vol += amount
                coin.recent.append((event["is_buy"], amount))
                if len(coin.recent) > RECENT_TRADES:
                    dropped_buy, dropped_amount = coin.recent.pop(0)
                    if dropped_buy:
                        coin.buy_vol -= dropped_amount
                    else:
                        coin.sell_vol -= dropped_amount
            elif kind == "CompleteEvent":
                self.coins.pop(mint, None)

    def on_batch(self, state, batch):
        self.track(batch)
        # Drop position notes for mints no longer held and with no buy
        # still in flight (their buy was rejected or failed, so the
        # coin is free to try again; a sold coin stays in done).
        pending_buys = set()
        pending_sells = set()
        for pending in state.pending.values():
            if pending.order["side"] == "buy":
                pending_buys.add(pending.order["mint"])
            else:
                pending_sells.add(pending.order["mint"])
        for mint in list(self.positions):
            if mint not in state.positions and mint not in pending_buys:
                del self.positions[mint]

        orders = []

        # Exits first: take profit, or the holding-window exit.
        for mint, holding in sorted(state.positions.items()):
            if mint in pending_sells:
                continue
            curve = state.curves.get(mint)
            if curve is None or holding.token_amount <= 0:
                continue
            coin = self.coins.get(mint)
            info = self.positions.get(mint)
            if info is None:
                info = Position(
                    holding.cost_lamports,
                    holding.token_amount,
                    coin.trades if coin is not None else 0,
                )
                self.positions[mint] = info
            else:
                # Refresh the entry basis to the realised fills.
                info.entry_cost = holding.cost_lamports
                info.entry_tokens = holding.token_amount
            # Current price is virtual_quote / virtual_token; the
            # take-profit compares it with the realised entry price
            # (cost / tokens) using only integer arithmetic.
            left = (
                curve.virtual_quote_reserves
                * info.entry_tokens
                * TAKE_PROFIT_DEN
            )
            right = (
                TAKE_PROFIT_NUM
                * info.entry_cost
                * curve.virtual_token_reserves
            )
            held_trades = (coin.trades - info.entry_trades) if coin is not None else 0
            if left >= right or held_trades >= MAX_TRADES_HELD:
                orders.append(
                    {
                        "side": "sell",
                        "mint": mint,
                        "token_amount": holding.token_amount,
                        "max_slippage_bps": SELL_SLIPPAGE_BPS,
                    }
                )
                self.done.add(mint)
                del self.positions[mint]

        if len(orders) >= 16:
            return orders[:16]

        # Entries: coins that traded in this batch, in deterministic
        # order (largest real reserves first, mint as tie-break).
        committed = set(state.positions)
        for pending in state.pending.values():
            if pending.order["side"] == "buy":
                committed.add(pending.order["mint"])
        open_slots = state.hello["caps"]["max_open_positions"] - len(committed)
        if open_slots <= 0:
            return orders

        seen = set()
        candidates = []
        for event in batch["events"]:
            mint = event["mint"]
            if mint in seen:
                continue
            seen.add(mint)
            if mint in committed or mint in self.positions or mint in self.done:
                continue
            coin = self.coins.get(mint)
            if coin is None or coin.trades < MIN_TRADES:
                continue
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            if curve.real_quote_reserves < MIN_REAL_SOL_LAMPORTS:
                continue
            total_vol = coin.buy_vol + coin.sell_vol
            if total_vol > 0 and (
                coin.buy_vol * MIN_BUY_SHARE_DEN
                < MIN_BUY_SHARE_NUM * total_vol
            ):
                continue
            candidates.append(mint)
        candidates.sort(
            key=lambda m: (-state.curves[m].real_quote_reserves, m)
        )

        tx_fee = state.tx_fee_lamports()
        for mint in candidates[:open_slots]:
            if len(orders) >= 16:
                break
            curve = state.curves[mint]
            cap = state.max_buy_lamports(mint)
            size = cap if cap < BUY_LAMPORTS else BUY_LAMPORTS
            if size < MIN_BUY_LAMPORTS:
                continue
            if state.cash < size + tx_fee + CASH_RESERVE_LAMPORTS:
                continue
            orders.append(
                {
                    "side": "buy",
                    "mint": mint,
                    "quote_lamports": size,
                    "max_slippage_bps": BUY_SLIPPAGE_BPS,
                }
            )
            coin = self.coins[mint]
            self.positions[mint] = Position(0, 0, coin.trades)
        return orders


def main():
    bot = None

    def on_hello(state):
        nonlocal bot
        bot = Bot(state)

    def on_batch(state, batch):
        return bot.on_batch(state, batch)

    makefun_bot.run(on_batch, on_hello=on_hello)


if __name__ == "__main__":
    main()
