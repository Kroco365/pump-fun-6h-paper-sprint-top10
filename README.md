# Pump.fun 6H Paper Sprint — Top 10 Bot

[![Pump.fun 6H Paper Sprint](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![Rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/Kroco365/pump-fun-6h-paper-sprint-top10/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![Reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/Kroco365/pump-fun-6h-paper-sprint-top10/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)

A deterministic paper-trading bot for pump.fun tokens on Solana, built for
the [Pump.fun 6H Paper Sprint: Free Entry, Top 10 Paid](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
bounty on make.fun. It trades 10 SOL of paper money on a 6-hour replay of
pump.fun bonding-curve events and is ranked by net PnL.

## Strategy

New pump.fun coins pop hard in their first trades and then mostly fade, and
a 2-slot fill latency means a bot always buys after the pop. So this bot
does not chase the pop: it takes one tiny stake per coin and lets a few
runners pay for the many small fades.

- **Entry:** a coin with at least 3 trades, at least 1 SOL of real reserves
  in its curve, and buys making up at least half of its recent traded
  volume. One buy of at most 0.02 SOL (and at most 1% of the coin's real
  reserves, the harness cap), so a qualifying buy is at least 0.01 SOL.
- **Exit:** sell everything at +40% over the realised, fee-inclusive entry
  price, or after 15 more trades on the coin — whichever comes first.
  No stop-loss and no trailing stop: in testing, cutting losers on a dip
  cost more than riding the fade to the time exit.
- **Discipline:** never re-enter a coin once sold, at most 5 coins held at
  once, no scale-ins, and 1 SOL of cash kept in reserve.

## Grading locally

From the unpacked kit directory, with Python 3.13 on `PATH`:

```sh
node cli/makefun.mjs grade-local --kit . --bot <repo or worktree> --driver process
node cli/makefun.mjs grade-local --kit . --bot <repo or worktree> --driver process --stress
```

## Determinism

The bot is fully deterministic: no randomness, no wall clock, no network,
and nothing read from outside the repository and the harness input. Two
runs of the same input produce byte-identical action logs.

## Layout

- `main.py` — the entrypoint and the whole strategy (Python 3.13, stdlib only).
- `vendor/makefun_bot.py` — the kit's `agent-fun/replay/v2` protocol shim,
  copied unchanged from the competition kit.
- `.makefun/owner.json` — the claim file naming the payout wallet.

## License

MIT — see [LICENSE](LICENSE).
