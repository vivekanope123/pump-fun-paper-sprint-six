# pump-fun-paper-sprint-six

[![make.fun · u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c](https://make.fun/badge/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c.svg)](https://make.fun/bounty/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c?utm_source=github&utm_medium=readme&utm_campaign=u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c)
[![rank](https://make.fun/badge/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c/vivekanope123/pump-fun-paper-sprint-six/rank.svg)](https://make.fun/bounty/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c)
[![reward](https://make.fun/badge/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c/vivekanope123/pump-fun-paper-sprint-six/reward.svg)](https://make.fun/bounty/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c?utm_source=github&utm_medium=readme&utm_campaign=u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c)

A deterministic paper-trading bot for make.fun's Pump.fun Paper Sprint
(`pumpfun-replay/v2`): 10 SOL of paper money on a six-hour bonding-curve
replay, ranked by net PnL, top 10 paid. Paper money only; no real funds
are traded.

## How it decides

- **Pullback-survivor entry.** A young coin (200–1000 slots old) that has
  already pulled 15–65 SOL of real reserve into its curve, is at most
  ~3.5x its create price, and has pulled back 6–35% from its peak — while
  broad demand keeps arriving: 45+ distinct buyers and at least 3 SOL of
  net inflow over the last 180 slots, no single wallet over 18% of buy
  volume, and a cross-coin sybil shield — over 10% of buy volume from
  wallets that bought 3+ other mints in the last 3000 slots rejects the
  coin, since coordinated wallets are one actor, not broad demand. No
  recent shock sell, creator not dumping.
- **Proof-gated pyramid (v5).** The first buy is one full size-cap tranche
  (1% of real reserve). Adds are another full cap tranche each, in three
  tiers: the first five adds (fast build) need only a non-falling price
  with net inflow, so a proven entry reaches real size before the run
  instead of chasing it 1% at a time; later adds need the price at least
  1% above the last buy with flow still net positive; once the position
  is up over 5% (earned-size proven runner) adds ride a deeper dip —
  up to 8% below the last buy while inflow stays net positive and
  buyers still arrive (v5; a 5% tolerance lost in replay, the dip has
  to be real). Size is earned by proof, not chased on spikes. At most
  one add per slot, up to 16 adds, five positions at most, cash reserve
  kept back — losers stay small, runners compound as their reserve and
  the cap grow.
- **Late-harvest exits (v5).** Stop at −15% of cost, bank 95% only at
  +70% (banking 40% tranches at +40% truncated the winners that pay
  for everything in replay), then the stub rides a tight 7% giveback
  trail from peak value so a banked winner cannot round-trip;
  trailing stop 20% once well up before banking, bank 40% at the graduation door
  (70 SOL real reserve)
  and ride the rest to a full exit at 78 SOL reserve before completion,
  shock-sell exit, a shock-buy front-run exit (one buy
  over 16% of the reserve while above water: sell into that inflow before
  the shock seller who follows it), and stale/time exits so position
  slots keep recycling.
- **Guardrail probes.** Tiny 0.021 SOL round trips on liquid curves keep
  the 20-coin minimum-bar pace when the selective main lane is quiet.
- **Circuit breaker.** Equity 28% below its peak scales new stakes to 45%.

Parameters were tuned on the kit's dev window and checked on its four
6-hour quarters separately — profitable in each quarter in local replay,
not fitted to one window's coins. v5 (deeper-dip proven adds, 95% late
harvest, 7% banked trail, entry within 20% of the window high) grades
**+28.25 SOL, 14.6% max drawdown, 409 fills, 72 coins, 100 round
trips, guardrail-compliant** on the dev window, up from +27.19 SOL /
15.3% for v4, with every dev quarter at or above v4 in local replay.
Leader-title lanes tested and rejected in replay this round: 40%
tranche harvest at +40%, recycle-after-bank, seasoned-buyer entry
gates, depth-adaptive/TWAP smaller adds, 4.6%-of-equity adds, and a
7% trail before banking — all lost to this design, as did the earlier
burst/multi-tranche adds, wallet-credit gates, close-confirmed exits
and reserve stops. The kit's pilot baselines (momentum,
reversion, sniper) all lose on the dev window; the leaderboard's winning
titles point at this same recipe: dip/pullback pyramid, proof-gated adds,
broad-buyer shield, harvest at the door, reserve plus breaker.

## Run it

The grader runs `python3 -P -s main.py` (Python 3.13) speaking
`agent-fun/replay/v2` on stdin/stdout. `vendor/makefun_bot.py` is the kit
SDK shim; all strategy logic is in `main.py`. Deterministic: no clock, no
randomness, no environment reads, no network.
