import math

import numpy as np
import pytest

from src.llm.quant import div_round, linear, quantize, rmsnorm, softmax


def test_div_round_ties_broadcast_and_extremes():
    np.testing.assert_array_equal(
        div_round(np.array([[-5], [-3], [-1], [0], [1], [3], [5]]), [2, 3]),
        [[-3, -2], [-2, -1], [-1, 0], [0, 0], [1, 0], [2, 1], [3, 2]],
    )
    assert div_round(np.iinfo(np.int64).min, 1) == np.iinfo(np.int64).min
    assert div_round(np.iinfo(np.int64).min, 3) == -3074457345618258603
    with pytest.raises(ValueError):
        div_round(1, 0)
    with pytest.raises(ValueError):
        div_round(1.5, 2)


def test_quantize_rounding_and_saturation():
    x = np.array([-1e300, -1, -1.5 / 128, -0.5 / 128, 0, 0.5 / 128, 1.5 / 128, 1, 1e300])
    q = quantize(x)
    assert q.dtype == np.int8
    np.testing.assert_array_equal(q, [-128, -128, -2, -1, 0, 1, 2, 127, 127])
    np.testing.assert_array_equal(quantize([-300, 300], bits=16), [-32768, 32767])
    assert quantize([1], bits=16).dtype == np.int16
    for value in [np.nan, np.inf, -np.inf]:
        with pytest.raises(ValueError):
            quantize(value)
    with pytest.raises(ValueError):
        quantize([0], bits=32)


def test_linear_rounding_bias_batches_and_saturation():
    x = np.array([[[1, -1], [127, 127]]], dtype=np.int8)
    w = np.array([[64, 32767], [0, 32767]], dtype=np.int16)
    actual = linear(x, w, b=[-1, 100])
    np.testing.assert_array_equal(actual, [[[-0, 100], [63, 32767]]])
    assert actual.dtype == np.int16
    np.testing.assert_array_equal(linear([-1], [[64]]), [-1])
    np.testing.assert_array_equal(linear([1], [[128]], [np.iinfo(np.int64).max]), [32767])
    assert linear(
        np.zeros((0, 2), dtype=np.int8),
        np.zeros((2, 0), dtype=np.int8),
        np.array([], dtype=np.int8),
    ).shape == (0, 0)
    with pytest.raises(OverflowError):
        linear([np.iinfo(np.int64).max], [[2]])
    with pytest.raises(ValueError):
        linear([1, 2], [[1]], [1])
    with pytest.raises(ValueError):
        linear([1], [[1]], [1, 2])


def test_rmsnorm_exact_and_large_integers():
    np.testing.assert_array_equal(rmsnorm([[3, -4], [0, 0]], scale=8), [[8, -11], [0, 0]])
    large = np.iinfo(np.int64).min
    np.testing.assert_array_equal(rmsnorm([large, 0], scale=128, eps=0), [-181, 0])
    den = math.isqrt((large * large) // 2)
    assert den > 0
    with pytest.raises(ValueError):
        rmsnorm([0], eps=0)
    with pytest.raises(ValueError):
        rmsnorm([])
    with pytest.raises(ValueError):
        rmsnorm([1], eps=-1)


def test_softmax_sum_masks_remainders_and_shift():
    np.testing.assert_array_equal(softmax([0, 0, 0]), [43, 43, 42])
    scores = np.array([[0, 128, -128], [1000, 1128, 872]])
    np.testing.assert_array_equal(softmax(scores)[0], softmax(scores)[1])
    actual = softmax(scores, mask=[True, False, True], scale=127)
    np.testing.assert_array_equal(actual.sum(axis=-1), [127, 127])
    assert np.all(actual[:, 1] == 0)
    assert np.all(actual[:, 0] > actual[:, 2])
    np.testing.assert_array_equal(
        softmax([np.iinfo(np.int64).min, np.iinfo(np.int64).max]), [0, 128]
    )
    np.testing.assert_array_equal(softmax([0, -100000]), softmax([0, -2048]))
    with pytest.raises(ValueError):
        softmax([[1, 2], [3, 4]], mask=[[True, False], [False, False]])
    with pytest.raises(ValueError):
        softmax([1, 2], mask=[1, 0])
    with pytest.raises(ValueError):
        softmax([])
