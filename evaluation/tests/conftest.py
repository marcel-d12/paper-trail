"""Datasets under test.

By default seeds 1 to 3 are generated into a temporary folder. To check
datasets that already exist (for example data/synth-1 ... data/synth-3), list
their folders in SYNTH_DATASETS, separated by the path separator:

    SYNTH_DATASETS=data/synth-1:data/synth-2:data/synth-3 pytest evaluation/tests
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from evaluation.generate import generate
from evaluation.tests.helpers import Dataset

SEEDS = (1, 2, 3)


@pytest.fixture(scope="session")
def datasets(tmp_path_factory) -> list[Dataset]:
    given = [p for p in os.environ.get("SYNTH_DATASETS", "").split(os.pathsep) if p]
    if given:
        return [Dataset(Path(p)) for p in given]
    root = tmp_path_factory.mktemp("synth")
    out = []
    for seed in SEEDS:
        generate(seed, root / f"synth-{seed}")
        out.append(Dataset(root / f"synth-{seed}"))
    return out


def pytest_generate_tests(metafunc):
    if "ds" in metafunc.fixturenames:
        given = [p for p in os.environ.get("SYNTH_DATASETS", "").split(os.pathsep) if p]
        count = len(given) or len(SEEDS)
        metafunc.parametrize("ds_index", range(count), ids=[Path(p).name for p in given] or [f"seed-{s}" for s in SEEDS])


@pytest.fixture
def ds(datasets, ds_index) -> Dataset:
    return datasets[ds_index]
