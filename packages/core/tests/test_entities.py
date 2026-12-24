"""Tests for the types of institution."""

from niyam_core.entities import ENTITIES, Entity, entity_name


def test_each_type_has_exactly_one_name_in_the_corpus() -> None:
    assert sorted(ENTITIES.values()) == sorted(Entity)
    assert {entity_name(one): one for one in Entity} == ENTITIES
