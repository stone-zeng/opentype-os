import numpy as np
import pytest

from src.font.ot import Assembler
from src.llm.compact import MAX_SUM
from src.llm.gsub.arithmetic import (
    HeadReduction,
    install_byte_adder,
    install_exp_q30,
    install_multiplier,
    install_product,
    install_qk_scores,
    install_round_div32,
)
from src.llm.quant import _EXP_LUT, div_round
from tests.support.fonts import GSUBFont


@pytest.fixture(scope="module")
def adder_font():
    assembler = Assembler()
    adder = install_byte_adder(assembler)
    other = assembler.glyph("other")
    return adder, other, GSUBFont(assembler).shape


def operands(adder, a, b, carry):
    return [
        adder.carry[carry],
        adder.left[a & 15],
        adder.right[b & 15],
        adder.pending,
        adder.left[a >> 4],
        adder.right[b >> 4],
        adder.pending,
    ]


def expected_sum(adder, a, b, carry):
    total = a + b + carry
    return [
        adder.carry[carry],
        adder.result[total & 15],
        adder.right[b & 15],
        adder.carry[((a & 15) + (b & 15) + carry) >> 4],
        adder.result[(total >> 4) & 15],
        adder.right[b >> 4],
        adder.carry[total >> 8],
    ]


def test_all_byte_pairs_and_both_carries(adder_font):
    adder, _, shape = adder_font
    for a in range(256):
        for b in range(256):
            for carry in range(2):
                assert shape(operands(adder, a, b, carry)) == expected_sum(adder, a, b, carry)


def test_multiple_additions_and_surrounding_text(adder_font):
    adder, other, shape = adder_font
    values = [(0, 0, 0), (255, 255, 1), (15, 1, 0), (240, 16, 0)]
    source = [other]
    result = [other]
    for a, b, carry in values:
        source.extend([*operands(adder, a, b, carry), other])
        result.extend([*expected_sum(adder, a, b, carry), other])
    assert shape(source) == result
    source = [glyph for a, b, c in values for glyph in operands(adder, a, b, c)]
    result = [glyph for a, b, c in values for glyph in expected_sum(adder, a, b, c)]
    assert shape(source) == result


def test_distinct_circuit_prefixes():
    assembler = Assembler()
    first = install_byte_adder(assembler, "first")
    second = install_byte_adder(assembler, "second")
    assert set(first.left).isdisjoint(second.left)
    assert len(assembler.glyphs) == 1 + 2 * 83


def snapshot(assembler):
    return set(assembler.glyphs), len(assembler.lookups), tuple(assembler.features["rlig"])


@pytest.mark.parametrize("install", [install_byte_adder, install_multiplier])
def test_reject_prefix_collision_without_mutation(install):
    assembler = Assembler()
    install(assembler)
    before = snapshot(assembler)
    with pytest.raises(ValueError):
        install(assembler)
    with pytest.raises(ValueError):
        install(assembler, prefix="")
    assert snapshot(assembler) == before


@pytest.fixture(scope="module")
def multiplier_font():
    assembler = Assembler()
    circuit = install_multiplier(assembler)
    other = assembler.glyph("other", internal=False)
    return circuit, other, GSUBFont(assembler).shape


def expected_product(circuit, a, b):
    raw = (a * b) & 0xFFFF
    return [circuit.left[a], circuit.right[b], circuit.high[raw >> 8], circuit.low[raw & 255]]


def test_all_signed_q5_products(multiplier_font):
    circuit, _, shape = multiplier_font
    for a in range(-127, 128):
        for b in range(-127, 128):
            assert shape([circuit.left[a], circuit.right[b]]) == expected_product(circuit, a, b)


def test_multiple_products_and_surrounding_glyph(multiplier_font):
    circuit, other, shape = multiplier_font
    values = [(-127, 127), (-1, -1), (0, 42), (127, -127)]
    source = [other]
    result = [other]
    for a, b in values:
        source.extend([circuit.left[a], circuit.right[b], other])
        result.extend([*expected_product(circuit, a, b), other])
    assert shape(source) == result


def product_inputs(assembler):
    probabilities = {i: assembler.glyph(f"prob.{i}") for i in range(33)}
    values = {i: assembler.glyph(f"value.{i}") for i in range(-127, 128)}
    return probabilities, values


@pytest.fixture(scope="module")
def product_font():
    assembler = Assembler()
    probabilities, values = product_inputs(assembler)
    other = assembler.glyph("other")
    product = install_product(assembler, probabilities, values)
    return probabilities, values, other, product, GSUBFont(assembler).shape


def test_all_products(product_font):
    probabilities, values, other, product, shape = product_font
    for p in range(33):
        for v in range(-127, 128):
            bits = p * v & 0xFFFF
            assert shape([other, probabilities[p], values[v], other]) == [
                other,
                probabilities[p],
                values[v],
                product.high[bits >> 8],
                product.low[bits & 255],
                other,
            ]


def test_adjacent_products_and_incomplete_input(product_font):
    probabilities, values, other, product, shape = product_font
    assert shape([probabilities[0], values[-1], probabilities[32], values[-127]]) == [
        probabilities[0],
        values[-1],
        product.high[0],
        product.low[0],
        probabilities[32],
        values[-127],
        product.high[240],
        product.low[32],
    ]
    for source in ([values[0]], [probabilities[1]], [probabilities[1], other, values[1]]):
        assert shape(source) == source


def test_product_rejects_invalid_setup():
    assembler = Assembler()
    probabilities, values = product_inputs(assembler)
    before = snapshot(assembler)
    for probability_map, value_map, prefix in (
        ({0: probabilities[0]}, values, "llm.product"),
        (probabilities, {**values, 0: ".notdef"}, "llm.product"),
        (probabilities, {**values, 0: probabilities[0]}, "llm.product"),
        (probabilities, {**values, 0: "missing"}, "llm.product"),
        (probabilities, values, ""),
    ):
        with pytest.raises(ValueError):
            install_product(assembler, probability_map, value_map, prefix=prefix)
        assert before == snapshot(assembler)


@pytest.fixture(scope="module")
def rounding_font():
    assembler = Assembler()
    high = tuple(assembler.glyph(f"high.{i}") for i in range(256))
    low = tuple(assembler.glyph(f"low.{i}") for i in range(256))
    other = assembler.glyph("other")
    circuit = install_round_div32(assembler, high, low)
    return high, low, other, circuit, GSUBFont(assembler).shape


def pair(high, low, value):
    raw = value & 0xFFFF
    return [high[raw >> 8], low[raw & 255]]


def test_all_signed_inputs_against_quant(rounding_font):
    high, low, _, circuit, shape = rounding_font
    expected = div_round(np.arange(-4096, 4096), 32)
    for value, rounded in zip(range(-4096, 4096), expected, strict=True):
        source = pair(high, low, value)
        assert shape(source) == [*source, circuit.result[int(rounded)]]


def test_adjacent_pairs_preserve_input_and_order(rounding_font):
    high, low, other, circuit, shape = rounding_font
    values = [-4096, -48, -16, -15, 0, 15, 16, 48, 4095]
    source, expected = [other], [other]
    for value in values:
        glyphs = pair(high, low, value)
        source.extend(glyphs)
        expected.extend([*glyphs, circuit.result[int(div_round(value, 32))]])
    source.append(other)
    expected.append(other)
    assert shape(source) == expected


def test_out_of_range_and_malformed_pairs_are_unchanged(rounding_font):
    high, low, other, _, shape = rounding_font
    for source in (
        pair(high, low, -4097),
        pair(high, low, 4096),
        [high[0]],
        [low[0]],
        [low[0], high[0]],
        [high[0], other, low[0]],
    ):
        assert shape(source) == source


def test_invalid_rounding_inputs_do_not_mutate_assembler():
    assembler = Assembler()
    high = [assembler.glyph(f"h.{i}") for i in range(256)]
    low = [assembler.glyph(f"l.{i}") for i in range(256)]
    before = snapshot(assembler)
    for a, b, prefix in [
        (high[:-1], low, "llm.round32"),
        (high, high, "llm.round32"),
        (high, [*low[:-1], "missing"], "llm.round32"),
        (high, [*low[:-1], ".notdef"], "llm.round32"),
        (high, low, ""),
        ({i: high[i] for i in [*range(15), *range(240, 256)]}, low, "llm.round32"),
        (
            {i: high[i] for i in [*range(16), *range(240, 256)]} | {256: "missing"},
            low,
            "llm.round32",
        ),
        (high, {i: low[i] for i in range(255)}, "llm.round32"),
    ]:
        with pytest.raises(ValueError):
            install_round_div32(assembler, a, b, prefix=prefix)
        assert snapshot(assembler) == before
    install_round_div32(assembler, high, low)
    before = snapshot(assembler)
    with pytest.raises(ValueError):
        install_round_div32(assembler, high, low)
    assert snapshot(assembler) == before


@pytest.fixture(scope="module")
def product_rounding_font():
    assembler = Assembler()
    probabilities, values = product_inputs(assembler)
    product = install_product(assembler, probabilities, values)
    rounding = install_round_div32(assembler, product.high, product.low)
    return probabilities, values, product, rounding, GSUBFont(assembler).shape


def test_product_then_rounding_all_single_terms(product_rounding_font):
    probabilities, values, product, rounding, shape = product_rounding_font
    for probability in range(33):
        for value in range(-127, 128):
            bits = probability * value & 0xFFFF
            rounded = int(div_round(probability * value, 32))
            assert shape([probabilities[probability], values[value]]) == [
                probabilities[probability],
                values[value],
                product.high[bits >> 8],
                product.low[bits & 255],
                rounding.result[rounded],
            ]


def test_single_term_rounding_is_not_weighted_sum(product_rounding_font):
    probabilities, values, product, rounding, shape = product_rounding_font
    source = [
        probabilities[1],
        values[16],
        probabilities[1],
        values[16],
        probabilities[30],
        values[0],
    ]
    assert shape(source) == [
        probabilities[1],
        values[16],
        product.high[0],
        product.low[16],
        rounding.result[1],
        probabilities[1],
        values[16],
        product.high[0],
        product.low[16],
        rounding.result[1],
        probabilities[30],
        values[0],
        product.high[0],
        product.low[0],
        rounding.result[0],
    ]
    assert int(div_round(16, 32)) + int(div_round(16, 32)) == 2
    assert int(div_round(16 + 16, 32)) == 1


def score(query, key):
    return max(
        -127, min(127, int(div_round(sum(a * b for a, b in zip(query, key, strict=True)), 128)))
    )


def test_all_qk_pairs_match_integer_reference():
    assembler = Assembler()
    queries = {
        f"q.{index}": tuple(((index + i) % 19) - 9 for i in range(16)) for index in range(12)
    }
    keys = {
        f"k.{index}": tuple(((index * 2 + i) % 23) - 11 for i in range(16)) for index in range(13)
    }
    for name in [*queries, *keys]:
        assembler.glyph(name, internal=False)
    circuit = install_qk_scores(assembler, queries, keys)
    shape = GSUBFont(assembler).shape
    for query, qv in queries.items():
        for key, kv in keys.items():
            assert shape([query, key]) == [query, key, circuit.values[score(qv, kv)]]


def test_score_rejects_pair_budget_and_invalid_names():
    assembler = Assembler()
    query = assembler.glyph("query", internal=False)
    key = assembler.glyph("key", internal=False)
    vector = (0,) * 16
    with pytest.raises(ValueError):
        install_qk_scores(assembler, {query: vector}, {key: vector}, max_pairs=0)
    with pytest.raises(ValueError):
        install_qk_scores(assembler, {"missing": vector}, {key: vector})
    assert set(assembler.glyphs) == {".notdef", query, key}


def test_exp_q30_all_differences():
    assembler = Assembler()
    differences = {
        value: assembler.glyph(f"difference.{value}", internal=False) for value in range(255)
    }
    circuit = install_exp_q30(assembler, differences)
    shape = GSUBFont(assembler).shape
    for difference, source in differences.items():
        weight = int(_EXP_LUT[difference * 8])
        assert shape([source]) == [
            source,
            *(
                circuit.bytes[index][(weight >> shift) & 255]
                for index, shift in enumerate((24, 16, 8, 0))
            ),
        ]
    assert sum(len(group) for group in circuit.bytes) <= 4 * 255


def test_exp_lookup_requires_complete_difference_family():
    assembler = Assembler()
    differences = {value: assembler.glyph(f"difference.{value}") for value in range(254)}
    before = set(assembler.glyphs)
    with pytest.raises(ValueError):
        install_exp_q30(assembler, differences)
    assert set(assembler.glyphs) == before


def test_shared_normalization_both_ties_and_all_reachable_masses():
    assembler = Assembler()
    reduction = HeadReduction(assembler, "llm")
    reduction.attention()
    shape = GSUBFont(assembler).shape
    for denominator in range(1, MAX_SUM + 1):
        for mass in range(denominator + 1):
            # Binary V gives a signed numerator of 2 * mass - denominator.
            # At signed attention -1/4 we round up to 0, at +1/4 to 1.
            numerator = 2 * mass - denominator
            digit = 0 if 4 * numerator < -denominator else 2 if 4 * numerator >= denominator else 1
            row = [reduction.totals[mass]] * 4 + [reduction.totals[denominator]]
            assert shape(row) == [reduction.codes[digit * (1 + 3 + 9 + 27)]]
