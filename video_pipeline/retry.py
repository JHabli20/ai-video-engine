from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RetryPolicy:
    """Exponential backoff: delay after attempt n is base * multiplier**(n-1), capped."""
    max_attempts: int = 4
    base_delay_s: float = 2.0
    multiplier: float = 2.0
    max_delay_s: float = 60.0

    def delay_after(self, attempt: int) -> float:
        if attempt < 1:
            raise ValueError("attempt starts at 1")
        return min(self.max_delay_s, self.base_delay_s * self.multiplier ** (attempt - 1))

    def exhausted(self, attempt: int) -> bool:
        return attempt >= self.max_attempts
