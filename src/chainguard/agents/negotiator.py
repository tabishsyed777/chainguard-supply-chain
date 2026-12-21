"""Negotiator agent with simulated supplier personalities.

Suppliers are simulated agents with rigid, flexible or opportunistic
personalities. Each negotiation is bounded by the buyer's reservation price and
a maximum number of rounds. When an LLM backend is configured it writes the
dialogue; the price arithmetic remains bounded by the deterministic model.
Without a key, a deterministic simulator produces the dialogue instead.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from .. import config
from ..faults import FaultInjector
from ..util import clamp, parse_date, seeded_rng
from .llm import OpenAICompatibleLLM
from .schemas import NegotiationResult, NegotiationTurn, RecoveryOption

PERSONALITIES = ("rigid", "flexible", "opportunistic")
# supplier walk-away as a multiple of list price
WALK_AWAY = {"rigid": 1.15, "flexible": 1.00, "opportunistic": 1.05}
# initial ask as a multiple of list price
OPENING_ASK = {"rigid": 1.18, "flexible": 1.06, "opportunistic": 1.25}
CONCESSION_EXPONENT = {"rigid": 0.55, "flexible": 1.5, "opportunistic": 1.0}


class NegotiatorAgent:
    def __init__(self, llm: OpenAICompatibleLLM | None = None,
                 max_rounds: int = config.MAX_NEGOTIATION_ROUNDS,
                 faults: FaultInjector | None = None, seed: int = 7):
        self.llm = llm
        self.max_rounds = max_rounds
        self.faults = faults or FaultInjector()
        self.seed = seed
        self.rng = seeded_rng(seed, "negotiator")

    def negotiate(self, option: RecoveryOption, order: dict[str, Any],
                  supplier: dict[str, Any], required_date: date,
                  personality: str | None = None) -> NegotiationResult:
        persona = personality or PERSONALITIES[
            seeded_rng(self.seed, supplier["supplier_id"]).randrange(len(PERSONALITIES))]
        list_price = float(option.unit_price or order["unit_price"])
        qty = int(option.qty or order["qty"])
        reservation = round(list_price * (1 + config.RESERVATION_PREMIUM), 2)
        opening_offer = round(list_price * 0.92, 2)
        opening_ask = round(list_price * OPENING_ASK[persona], 2)
        walk_away = round(list_price * WALK_AWAY[persona], 2)
        eta = max(required_date, date.today() + timedelta(days=int(supplier["lead_time_days"] * 0.5)))
        transcript: list[NegotiationTurn] = []
        final_price: float | None = None
        agreed = False
        timeout = False
        stalls = 0
        rounds = 0

        buyer_offer = opening_offer
        supplier_ask = opening_ask
        for r in range(1, self.max_rounds + 1):
            rounds = r
            # buyer concession from opening offer toward reservation
            buyer_offer = round(opening_offer + (reservation - opening_offer) * min(1.0, r / 4), 2)
            buyer_msg = self._buyer_message(r, buyer_offer, qty, required_date, persona)
            transcript.append(NegotiationTurn(round=r, speaker="buyer", message=buyer_msg,
                                              unit_price=buyer_offer, qty=qty,
                                              delivery_date=required_date.isoformat()))
            if self.faults.supplier_should_stall(r, supplier["supplier_id"]):
                stalls += 1
                transcript.append(NegotiationTurn(
                    round=r, speaker="system",
                    message=f"No response from {supplier['supplier_id']} (timeout)."))
                if stalls >= 2:
                    timeout = True
                    break
                continue
            # supplier concession toward walk-away
            progress = (r / self.max_rounds) ** CONCESSION_EXPONENT[persona]
            supplier_ask = round(opening_ask - (opening_ask - walk_away) * progress, 2)
            supplier_ask = max(supplier_ask, walk_away)
            prior_buyers = [t for t in transcript if t.speaker == "buyer"]
            if (persona == "opportunistic" and len(prior_buyers) >= 2
                    and buyer_offer > prior_buyers[-2].unit_price):
                # opportunistic supplier raises the ask when the buyer concedes fast
                supplier_ask = round(min(opening_ask, supplier_ask * 1.02), 2)
            supplier_msg = self._supplier_message(r, supplier_ask, supplier, persona)
            transcript.append(NegotiationTurn(
                round=r, speaker="supplier", message=supplier_msg, unit_price=supplier_ask,
                qty=qty, delivery_date=eta.isoformat()))
            if buyer_offer >= supplier_ask:
                agreed = True
                final_price = supplier_ask  # settle at the ask, never overpay our own offer
                break
        if not agreed and not timeout:
            if supplier_ask <= reservation:
                agreed = True
                final_price = round((buyer_offer + supplier_ask) / 2, 2)
            else:
                transcript.append(NegotiationTurn(
                    round=rounds, speaker="system",
                    message=("No deal: supplier minimum exceeds the buyer reservation "
                             f"(${reservation:,.2f}/unit).")))
        if timeout:
            transcript.append(NegotiationTurn(
                round=rounds, speaker="system", message="Negotiation aborted: supplier unresponsive."))
        savings = ((opening_ask - final_price) / opening_ask) if (agreed and final_price) else 0.0
        return NegotiationResult(
            po_id=option.po_id, supplier_id=supplier["supplier_id"], personality=persona,
            rounds=rounds, agreed=agreed, final_price=final_price, final_qty=qty,
            delivery_date=eta.isoformat() if agreed else None,
            opening_ask=opening_ask, opening_offer=opening_offer,
            reservation_price=reservation, savings_pct=round(clamp(savings, -1, 1), 4),
            transcript=transcript, timeout=timeout,
            rationale=(f"{persona} supplier, {rounds} rounds, "
                       f"{'agreed at' if agreed else 'no deal at'} "
                       f"${final_price:,.2f}" if final_price else
                       f"{persona} supplier, {rounds} rounds, no agreement"),
        )

    # ------------------------------------------------------------------
    def _buyer_message(self, r: int, price: float, qty: int, required: date, persona: str) -> str:
        if self.llm is not None:
            text = self._llm_message(
                "You are the buyer in a supply-chain recovery negotiation. Be professional, "
                "concise and firm about the reservation price.",
                {"round": r, "your_offer_per_unit": price, "qty": qty,
                 "required_date": required.isoformat(), "counterparty_personality": persona,
                 "max_rounds": self.max_rounds},
            )
            if text:
                return text
        templates = [
            f"We can commit {qty} units today at ${price:,.2f}/unit, delivery by {required}. Can you meet that?",
            f"Appreciate the quote. Our budget supports ${price:,.2f}/unit for {qty} units; can we close there?",
            f"We're at ${price:,.2f}/unit on our side, with a firm {qty}-unit commitment and prompt payment.",
            f"Final range from us is ${price:,.2f}/unit. A deal now keeps the volume with you.",
        ]
        return templates[min(r - 1, len(templates) - 1)]

    def _supplier_message(self, r: int, price: float, supplier: dict[str, Any], persona: str) -> str:
        if self.llm is not None:
            text = self._llm_message(
                f"You are {supplier['name']}, a supplier with a {persona} negotiating personality. "
                "Be concise and commercially realistic.",
                {"round": r, "your_counter_per_unit": price,
                 "personality": persona, "max_rounds": self.max_rounds},
            )
            if text:
                return text
        tone = {
            "rigid": "Our cost position has not changed",
            "flexible": "We value the relationship and can move",
            "opportunistic": "Demand is strong, but for this volume",
        }[persona]
        return f"{tone}: ${price:,.2f}/unit. That is our counter for this quantity."

    def _llm_message(self, system: str, payload: dict[str, Any]) -> str | None:
        assert self.llm is not None
        try:
            out = self.llm.complete_json(system, "Return JSON with a single 'message' field.",
                                        payload)
            msg = str(out.get("message", "")).strip()
            return msg or None
        except Exception:
            return None
