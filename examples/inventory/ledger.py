from dataclasses import dataclass, field

from availability import can_reserve


@dataclass
class Ledger:
    on_hand: int
    holds: dict[str, int] = field(default_factory=dict)

    def reserve(self, request, quantity):
        if request in self.holds:
            if self.holds[request] != quantity:
                raise ValueError("Conflicting quantity for the same request")
            return True
        if not can_reserve(self.on_hand, sum(self.holds.values()), quantity):
            return False
        self.holds[request] = quantity
        return True

    def release(self, request):
        return self.holds.pop(request, None)
