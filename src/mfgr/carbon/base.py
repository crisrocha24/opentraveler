"""Carbon ERP backend interface.

Two implementations:
- ``HttpBackend``: the official Carbon API (``POST /api/v1/{module}/{operation}``,
  Bearer ``crbn_...`` key). Production path. Needs a paid Carbon plan.
- ``DbBackend``: writes the same records directly into a self-hosted Carbon's
  Postgres. Test path only, used on our own instance.

Both must be idempotent: releasing the same draft twice must not create
duplicates. Release writes into a Draft make-method version and activates last.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from mfgr.model import Characteristic, Operation, PartInput, ShopConfig


class CarbonBackend(ABC):
    @abstractmethod
    def ensure_shop(self, shop: ShopConfig) -> dict[str, str]:
        """Create/locate processes and work centers. Returns our id -> Carbon id."""

    @abstractmethod
    def upsert_part(self, part: PartInput) -> str:
        """Create or find the item/part for (part_number, revision). Returns Carbon item id."""

    @abstractmethod
    def draft_make_method(self, item_id: str) -> str:
        """Return the id of an editable Draft make-method version for the item."""

    @abstractmethod
    def replace_operations(self, make_method_id: str, ops: list[Operation], wc_map: dict[str, str]) -> list[str]:
        """Make the method's operations exactly equal to ``ops``. Returns operation ids in seq order."""

    @abstractmethod
    def replace_inspection_plan(self, item_id: str, chars: list[Characteristic]) -> str:
        """Make the item's Draft inspection plan exactly equal to ``chars``. Returns plan id."""

    @abstractmethod
    def activate(self, make_method_id: str, inspection_plan_id: str) -> None:
        """Activate the draft versions (last step of a release)."""

    @abstractmethod
    def read_back(self, item_id: str) -> dict:
        """Read the released records back, normalized to compare with the draft."""
