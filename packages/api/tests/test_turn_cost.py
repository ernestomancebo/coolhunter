import asyncio

import pytest
from coolhunter_api.infrastructure import turn_cost


def test_costs_added_while_counting_are_summed():
    with turn_cost.counting() as total:
        turn_cost.add(0.25)
        turn_cost.add("0.5")  # the Gateway sends decimals as strings too
        assert total() == 0.75


def test_what_is_not_a_cost_is_ignored():
    with turn_cost.counting() as total:
        for value in (None, "n/a", [], float("nan")):
            turn_cost.add(value)
        assert total() == 0


def test_outside_a_count_adding_does_nothing():
    turn_cost.add(1.0)
    with turn_cost.counting() as total:
        assert total() == 0


def test_tasks_started_inside_the_count_add_to_it():
    async def spend(cost):
        turn_cost.add(cost)

    async def turn():
        with turn_cost.counting() as total:
            await asyncio.gather(spend(0.1), spend(0.2))
            return total()

    assert abs(asyncio.run(turn()) - 0.3) < 1e-12


def test_an_inner_count_also_adds_to_the_count_around_it():
    # an eval case counts the turns it runs; each turn counts its own
    with turn_cost.counting() as case:
        turn_cost.add(1.0)
        with turn_cost.counting() as turn:
            turn_cost.add(2.0)
        assert turn() == 2.0
        with turn_cost.counting() as next_turn:
            turn_cost.add(4.0)
        assert next_turn() == 4.0
        assert case() == 7.0
    turn_cost.add(8.0)
    assert case() == 7.0


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0.25, 0.25), ("0.000020118", 0.000020118), (3, 3.0)],
)
def test_amount_reads_the_gateway_cost(value, expected):
    assert turn_cost.amount(value) == expected


@pytest.mark.parametrize("value", [None, "", "free", float("nan"), float("inf"), {}])
def test_amount_is_none_when_the_cost_is_not_a_number(value):
    assert turn_cost.amount(value) is None


def test_models_are_noted_once_each_in_the_order_they_answered():
    with turn_cost.noting_models() as answered:
        for name in ("deepseek/deepseek-v4.1-flash", "openai/gpt-6-luna", None, ""):
            turn_cost.note_model(name)
        turn_cost.note_model("deepseek/deepseek-v4.1-flash")

    assert answered() == ("deepseek/deepseek-v4.1-flash", "openai/gpt-6-luna")


def test_outside_a_note_noting_a_model_does_nothing():
    turn_cost.note_model("openai/gpt-6-luna")

    with turn_cost.noting_models() as answered:
        pass

    assert answered() == ()
