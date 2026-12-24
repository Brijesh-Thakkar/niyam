"""The types of institution that a person can choose, and the names that the corpus uses."""

from enum import StrEnum


class Entity(StrEnum):
    """The type of institution that asks."""

    COMMERCIAL_BANK = "commercial_bank"
    SMALL_FINANCE_BANK = "small_finance_bank"
    URBAN_COOPERATIVE_BANK = "urban_cooperative_bank"
    NBFC = "nbfc"


ENTITIES = {
    "Commercial Banks": Entity.COMMERCIAL_BANK,
    "Small Finance Banks": Entity.SMALL_FINANCE_BANK,
    "Urban Co-operative Banks": Entity.URBAN_COOPERATIVE_BANK,
    "Non-Banking Financial Companies": Entity.NBFC,
}


def entity_name(entity: Entity) -> str:
    """Return the name that the corpus uses."""
    return next(name for name, one in ENTITIES.items() if one is entity)
