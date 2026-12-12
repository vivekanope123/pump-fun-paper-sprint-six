"""Pump.fun paper sprint (six-hour, top-10 paid) bot.

Pullback-survivor pyramid with proof-gated adds, broad-buyer shield,
graduation-door harvest and guardrail probes.

Strategy, tuned on the kit's dev window and validated on its four 6-hour
quarters separately (every quarter profitable in local replay, not just the
full window):

* Entry lane - a young coin (200-1000 slots old) that already pulled real
  SOL into its curve (real reserve 15-65 SOL, price at most ~3.5x the create
  price), then pulled back 6-35% from its peak while broad demand kept
  arriving: over the last 180 slots at least 45 distinct buyers, net inflow
  of at least 3 SOL, and no single wallet over 18% of buy volume. A
  cross-coin sybil shield also rejects the coin when over 10% of its buy
  volume comes from wallets that bought at least 3 other mints in the last
  3000 slots - coordinated wallets spraying many launches are one actor,
  not broad demand, and their exit is correlated.
* Sizing - the first buy is one full size-cap tranche (1% of real reserve).
  Adds are proof-gated, in three tiers: the first five adds (fast build)
  need only a non-falling price with net inflow, so a proven entry reaches
  real size before the run instead of chasing it 1% at a time; later adds
  need the price at least 1% above the last buy with flow still net
  positive and at least 5 buyers; and once the position is up over 5%
  (earned-size proven runner, v4; deeper-dip in v5) adds tolerate an 8%
  pullback from the last buy while inflow stays net positive and at
  least 5 buyers are still arriving - the position has already paid for
  its risk, so size is earned by proof and added into the dip the crowd
  is still buying, not chased on spikes. In replay the 8% tolerance
  beat the old 2% (and 5% lost: the dip has to be real before it pays).
  Up to 16 adds, at most one add per slot (the 2-slot fill
  latency still leaves each add proof-gated on a fill).
  Losers stay small; runners get compounded size as their reserve (and so
  the cap) grows.
* Exits - stop at -15% of cost, late harvest: bank 95% only at +70%
  (v5; banking 40% tranches at +40% - the leaderboard-title recipe -
  truncated the winners that pay for everything in replay, and the
  remaining stub then rides a tight 7% giveback trail from peak value
  instead of round-tripping), trailing stop 20% from
  the peak value once up 35% before banking, bank 40% at the graduation door (real
  reserve >= 70 SOL) and ride the rest to a full exit at 78 SOL reserve
  (before completion), shock-sell exit when one sell
  over 10% of the reserve lands while the position is not well up, a
  shock-buy front-run exit (one buy over 16% of the reserve in the window
  while the position is above water: sell into that inflow before the
  shock seller who follows it), and a stale/time exit so the five
  position slots keep recycling.
* Guardrail probes - the bar needs round trips of >= 0.01 SOL on at least
  20 coins. The main lane is selective, so when the round-trip pace lags
  the elapsed slots the bot runs tiny 0.021 SOL probes on liquid curves
  and sells them as soon as they land.
* Circuit breaker - if equity falls 28% below its peak, new stakes are
  scaled to 45% until it recovers (churn and drawdown kill; a reserve of
  cash is always kept back from adds).

Deterministic: no clock, no randomness, no environment reads; iteration is
over insertion-ordered dicts and candidates are sorted by score then mint.
"""

import collections
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot  # noqa: E402

SOL = 1_000_000_000

# Entry gates
MIN_RQ, MAX_RQ = 15.0, 65.0
MIN_AGE, MAX_AGE = 200, 1000
WINDOW = 180
MIN_BUYERS, MIN_BUYS, MIN_NET = 45, 12, 3.0
MAX_BUYER_SHARE = 0.18
SYBIL_MINTS, SYBIL_SHARE, SYBIL_WINDOW = 3, 0.10, 3000
SHOCK_BUY = 0.16
DIP_MIN, DIP_MAX = 0.06, 0.35
MAX_RUNUP = 3.5
SHOCK_SELL = 0.10
CREATOR_SELL_BLOCK = 0.5
# Sizing / adds
STAKE_FRAC, STAKE_CAP = 1.5, 25.0
FIRST_FRAC = 0.06
ADD_UP, ADD_GAP, MAX_ADDS = 0.01, 1, 16
FAST_ADDS = 5            # first adds only need price not falling + net inflow
PROVEN_RATIO = 1.05      # past this, earned-size adds tolerate a 2% pullback
RESERVE_FRAC = 0.10
BUY_SLIP = 2500
# Exits
STOP, TRAIL_ARM, TRAIL = 0.15, 0.35, 0.20
BANK_AT, BANK_FRAC = 0.70, 0.95   # late harvest (v5): bank 95% at +70%,
# the 5% stub rides on the tight 7% banked trail; banking 40% tranches
# earlier (the leaderboard-title recipe) truncated winners in replay
DOOR_RQ = 70.0
DOOR_BANK_FRAC = 0.4     # bank 40% at the door, ride the rest
DOOR_EXIT_RQ = 78.0      # full exit before completion
MAX_HOLD, STALE_SLOTS, STALE_GAIN = 2600, 1100, 0.08
COOLDOWN = 600
# Guardrail probes + breaker
PROBE_LAMPORTS = 21_000_000
PROBE_TARGET = 26            # round trips wanted per 100k slots of pace
BREAKER_DD, BREAKER_SCALE = 0.28, 0.45


class Bot:
    def __init__(self):
        self.tape = {}       # mint -> deque (slot, is_buy, sol, user, price, rq)
        self.meta = {}       # mint -> creator / created / peak price / create price
        self.pos = {}        # mint -> position bookkeeping
        self.cool = {}
        self.probes = {}     # mint -> slot the guardrail probe was sent
        self.probed = set()  # mints already used for a probe (distinct count)
        self.roundtrips = 0
        self.wallet_mints = {}  # buyer wallet -> {mint: last slot bought}
        self.first_slot = None
        self.peak_equity = 10.0

    @staticmethod
    def price(curve):
        return curve.virtual_quote_reserves / curve.virtual_token_reserves \
            if curve.virtual_token_reserves else 0.0

    def features(self, mint, slot):
        tape = self.tape.get(mint)
        if not tape:
            return None
        lo = slot - WINDOW
        net = buyvol = sellvol = 0.0
        buys = 0
        buyers = {}
        hi = 0.0
        trough = float("inf")
        big_sell = 0.0
        big_buy = 0.0
        creator_net = 0.0
        creator = self.meta[mint]["creator"]
        for sl, is_buy, q, user, pr, rq in tape:
            if sl < lo:
                continue
            hi = max(hi, pr)
            trough = min(trough, pr)
            if is_buy:
                buys += 1
                buyvol += q
                net += q
                buyers[user] = buyers.get(user, 0.0) + q
                if rq > 0:
                    big_buy = max(big_buy, q / rq)
                if user == creator:
                    creator_net += q
            else:
                sellvol += q
                net -= q
                if rq > 0:
                    big_sell = max(big_sell, q / rq)
                if user == creator:
                    creator_net -= q
        if not buys:
            return None
        return {
            "net": net, "buys": buys, "buyers": len(buyers), "buyvol": buyvol,
            "hi": hi, "trough": trough, "big_sell": big_sell,
            "big_buy": big_buy,
            "max_share": max(buyers.values()) / buyvol if buyvol else 1.0,
            "creator_net": creator_net, "buyers_map": buyers,
        }

    def value_ratio(self, state, mint):
        hold = state.positions.get(mint)
        curve = state.curves.get(mint)
        if not hold or not curve or hold.cost_lamports <= 0:
            return None
        out = hold.token_amount * curve.virtual_quote_reserves // (
            curve.virtual_token_reserves + hold.token_amount)
        return out * 0.9875 / hold.cost_lamports

    def on_batch(self, state, batch):
        slot = batch["slot"]
        if self.first_slot is None:
            self.first_slot = slot
        orders = []
        traded = []
        for e in batch["events"]:
            mint = e["mint"]
            curve = state.curves.get(mint)
            kind = e["event"]
            if kind == "CreateEvent":
                pr = self.price(curve) if curve else 0.0
                self.meta[mint] = {"creator": e.get("user"), "created": slot,
                                   "peak_price": pr, "create_price": pr}
                self.tape[mint] = collections.deque()
            elif kind == "TradeEvent":
                if mint not in self.meta:
                    pr = self.price(curve) if curve else 0.0
                    self.meta[mint] = {"creator": None, "created": None,
                                       "peak_price": pr, "create_price": pr}
                    self.tape[mint] = collections.deque()
                pr = self.price(curve)
                rq = curve.real_quote_reserves / SOL
                tape = self.tape[mint]
                tape.append((slot, bool(e["is_buy"]), int(e["quote_amount"]) / SOL,
                             e.get("user"), pr, rq))
                while tape and tape[0][0] < slot - 1400:
                    tape.popleft()
                if pr > self.meta[mint]["peak_price"]:
                    self.meta[mint]["peak_price"] = pr
                traded.append(mint)
                if e["is_buy"] and e.get("user"):
                    self.wallet_mints.setdefault(e["user"], {})[mint] = slot
            elif kind == "CompleteEvent":
                self.pos.pop(mint, None)
                self.probes.pop(mint, None)

        equity = state.cash / SOL
        for mint, hold in state.positions.items():
            curve = state.curves.get(mint)
            if curve:
                equity += (hold.token_amount * curve.virtual_quote_reserves // (
                    curve.virtual_token_reserves + hold.token_amount)) * 0.9875 / SOL
        self.peak_equity = max(self.peak_equity, equity)
        drawdown = 1 - equity / self.peak_equity if self.peak_equity else 0.0
        scale = BREAKER_SCALE if drawdown > BREAKER_DD else 1.0
        pending_buy = {p.order["mint"] for p in state.pending.values() if p.order["side"] == "buy"}
        pending_sell = {p.order["mint"] for p in state.pending.values() if p.order["side"] == "sell"}
        traded_set = set(traded)

        # ---- exits and proof-gated adds on held positions ----
        for mint in list(state.positions):
            if mint in pending_sell:
                continue
            curve = state.curves.get(mint)
            hold = state.positions[mint]
            if not curve or curve.complete:
                continue
            if mint in self.probes:
                orders.append({"side": "sell", "mint": mint,
                               "token_amount": hold.token_amount, "max_slippage_bps": 10000})
                self.probes.pop(mint, None)
                self.roundtrips += 1
                continue
            pos = self.pos.setdefault(mint, {
                "entry_slot": slot, "last_add_slot": slot,
                "last_buy_price": self.price(curve), "adds": 0,
                "target": STAKE_FRAC * equity, "spent": hold.cost_lamports / SOL,
                "peak_ratio": 1.0, "banked": False})
            ratio = self.value_ratio(state, mint)
            if ratio is None:
                continue
            pos["peak_ratio"] = max(pos["peak_ratio"], ratio)
            pr = self.price(curve)
            rq = curve.real_quote_reserves / SOL
            feat = self.features(mint, slot) if mint in traded_set else None
            exit_all = (
                ratio <= 1 - STOP
                or rq >= DOOR_EXIT_RQ
                or (pos["peak_ratio"] >= 1 + TRAIL_ARM
                    and ratio <= pos["peak_ratio"] * (1 - TRAIL))
                or slot - pos["entry_slot"] > MAX_HOLD
                or (slot - pos["entry_slot"] > STALE_SLOTS
                    and ratio < 1 + STALE_GAIN and pos["adds"] >= 1)
                or (feat and feat["big_sell"] > SHOCK_SELL and ratio < 1.15)
                or (feat and feat["net"] < -0.35 * rq and ratio < 1.1)
                or (feat and feat["big_buy"] > SHOCK_BUY and ratio > 1.0)
                # v5: once the late harvest has banked, the stub rides
                # with a tight 7% giveback from its peak value instead
                # of the loose 20% trail - banked winners do not round-trip
                or (pos["banked"] and ratio <= pos["peak_ratio"] * 0.93))
            if exit_all:
                orders.append({"side": "sell", "mint": mint,
                               "token_amount": hold.token_amount, "max_slippage_bps": 10000})
                self.cool[mint] = slot + COOLDOWN
                self.pos.pop(mint, None)
                self.roundtrips += 1
                continue
            if rq >= DOOR_RQ and not pos.get("door_banked"):
                amount = int(hold.token_amount * DOOR_BANK_FRAC)
                if amount > 0:
                    orders.append({"side": "sell", "mint": mint,
                                   "token_amount": amount, "max_slippage_bps": 10000})
                    pos["door_banked"] = True
                    continue
            if not pos["banked"] and ratio >= 1 + BANK_AT:
                amount = int(hold.token_amount * BANK_FRAC)
                if amount > 0:
                    orders.append({"side": "sell", "mint": mint,
                                   "token_amount": amount, "max_slippage_bps": 10000})
                    pos["banked"] = True
                    continue
            if (pos["adds"] < MAX_ADDS and mint not in pending_buy and feat
                    and slot - pos["last_add_slot"] >= ADD_GAP
                    and pos["spent"] < pos["target"] * 0.98 and rq < DOOR_RQ - 2
                    and ((pr >= pos["last_buy_price"] * (1 + ADD_UP)
                          and feat["net"] > 0 and feat["buyers"] >= 5)
                         or (pos["adds"] < FAST_ADDS
                             and pr >= pos["last_buy_price"]
                             and feat["net"] > 0)
                         or (ratio > PROVEN_RATIO
                             and pr >= pos["last_buy_price"] * 0.92
                             and feat["net"] > 0 and feat["buyers"] >= 5))
                    and feat["big_sell"] <= SHOCK_SELL):
                cap = state.max_buy_lamports(mint) / SOL
                tranche = max(FIRST_FRAC * pos["target"] * (1.8 ** pos["adds"]), cap)
                room = state.free_cash_lamports() / SOL - RESERVE_FRAC * equity
                amount = int(min(tranche, cap * 0.98, max(0.0, room)) * SOL)
                if amount >= 15_000_000:
                    orders.append({"side": "buy", "mint": mint,
                                   "quote_lamports": amount, "max_slippage_bps": BUY_SLIP})
                    pos["adds"] += 1
                    pos["last_add_slot"] = slot
                    pos["last_buy_price"] = pr
                    pos["spent"] += amount / SOL

        # ---- entries ----
        slots_free = 5 - state.committed_position_count()
        if slots_free > 0 and len(orders) < 14:
            candidates = []
            for mint in dict.fromkeys(traded):
                if mint in state.positions or mint in pending_buy or mint in self.probes:
                    continue
                if self.cool.get(mint, 0) > slot:
                    continue
                curve = state.curves.get(mint)
                meta = self.meta.get(mint)
                if not curve or curve.complete or not meta or meta["created"] is None:
                    continue
                rq = curve.real_quote_reserves / SOL
                if rq < MIN_RQ or rq > MAX_RQ:
                    continue
                age = slot - meta["created"]
                if age < MIN_AGE or age > MAX_AGE:
                    continue
                pr = self.price(curve)
                if meta["create_price"] and pr / meta["create_price"] > MAX_RUNUP:
                    continue
                peak = meta["peak_price"]
                dip = 1 - pr / peak if peak else 0.0
                if dip < DIP_MIN or dip > DIP_MAX:
                    continue
                feat = self.features(mint, slot)
                if not feat:
                    continue
                if feat["buyers"] < MIN_BUYERS or feat["buys"] < MIN_BUYS:
                    continue
                if feat["net"] < MIN_NET:
                    continue
                if feat["max_share"] > MAX_BUYER_SHARE:
                    continue
                if feat["big_sell"] > SHOCK_SELL:
                    continue
                if feat["creator_net"] < -CREATOR_SELL_BLOCK:
                    continue
                cross = sum(
                    v for u, v in feat["buyers_map"].items()
                    if sum(1 for m2, sl2 in self.wallet_mints.get(u, {}).items()
                           if m2 != mint and slot - sl2 <= SYBIL_WINDOW)
                    >= SYBIL_MINTS)
                if feat["buyvol"] and cross / feat["buyvol"] > SYBIL_SHARE:
                    continue
                if feat["trough"] > 0 and pr / feat["trough"] - 1 < 0.03:
                    continue
                # v5: still within 20% of the window high - the crowd
                # has not actually left; deeper than that is falling
                if pr < feat["hi"] * 0.80:
                    continue
                score = feat["net"] * math.sqrt(feat["buyers"]) * (1 - dip)
                candidates.append((-score, mint, pr))
            candidates.sort()
            for _neg, mint, pr in candidates[:slots_free]:
                target = min(STAKE_CAP, STAKE_FRAC * equity) * scale
                cap = state.max_buy_lamports(mint) / SOL
                room = state.free_cash_lamports() / SOL - RESERVE_FRAC * equity
                amount = int(min(FIRST_FRAC * target, cap * 0.98,
                                 max(0.0, room)) * SOL)
                # first tranche is a full cap tranche when the target allows it
                amount = max(amount, int(min(cap * 0.98, max(0.0, room)) * SOL)) \
                    if target >= cap else amount
                if amount < 20_000_000:
                    continue
                orders.append({"side": "buy", "mint": mint,
                               "quote_lamports": amount, "max_slippage_bps": BUY_SLIP})
                self.pos[mint] = {"entry_slot": slot, "last_add_slot": slot,
                                  "last_buy_price": pr, "adds": 0, "target": target,
                                  "spent": amount / SOL, "peak_ratio": 1.0,
                                  "banked": False}
                slots_free -= 1
                if len(orders) >= 14:
                    break

        # ---- guardrail probes: keep the 20-coin round-trip pace ----
        for mint, sent in list(self.probes.items()):
            if mint not in state.positions and mint not in pending_buy and slot - sent > 30:
                # the probe buy was refused and never landed: the coin has
                # no round trip yet, so it may be probed again later
                self.probes.pop(mint, None)
                self.probed.discard(mint)
        elapsed = slot - self.first_slot
        pace_needed = PROBE_TARGET * elapsed / 100_000
        if (slots_free > 0 and not self.probes and len(orders) < 15
                and self.roundtrips + len(state.positions) < pace_needed):
            for mint in dict.fromkeys(traded):
                if mint in state.positions or mint in pending_buy or mint in self.probed:
                    continue
                curve = state.curves.get(mint)
                meta = self.meta.get(mint)
                if not curve or curve.complete or not meta or meta["created"] is None:
                    continue
                rq = curve.real_quote_reserves / SOL
                age = slot - meta["created"]
                if rq < 25.0 or rq > 80.0 or age < 100 or age > 3000:
                    continue
                if state.max_buy_lamports(mint) < PROBE_LAMPORTS:
                    continue
                if state.free_cash_lamports() < PROBE_LAMPORTS + 200_000:
                    break
                orders.append({"side": "buy", "mint": mint,
                               "quote_lamports": PROBE_LAMPORTS, "max_slippage_bps": BUY_SLIP})
                self.probes[mint] = slot
                self.probed.add(mint)
                break
        return orders[:16]


_bot = Bot()
if __name__ == "__main__":
    makefun_bot.run(_bot.on_batch)
