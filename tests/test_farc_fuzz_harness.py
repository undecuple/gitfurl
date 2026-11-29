"""Exercise the bounded fuzz targets without requiring Atheris or external archives."""
import json

import pytest

from tools import fuzz_farc as fuzz


@pytest.mark.parametrize("name", fuzz.TARGETS)
def test_smoke_targets(name):
    callback = fuzz.make_target(name)
    corpus = fuzz.seeds(name)
    outcomes = [callback(data) for data in fuzz.mutated_cases(corpus, 30, 17)]
    assert len(outcomes) == len(corpus) + 30
    assert set(outcomes) <= {"accepted", "refused"}
    assert "refused" in outcomes
    assert callback(bytes(fuzz.INPUT_CAP + 1)) == "skipped"


def test_valid_index_and_rolz():
    assert fuzz.make_target("index")(fuzz.seeds("index")[1]) == "accepted"
    assert fuzz.make_target("rolz")(fuzz.seeds("rolz")[1]) == "accepted"
    assert fuzz.make_target("directory")(fuzz.seeds("directory")[2]) == "accepted"
    assert fuzz.make_target("footer")(fuzz.seeds("footer")[2]) == "accepted"


def test_reproducibility():
    corpus = fuzz.seeds("index")
    assert list(fuzz.mutated_cases(corpus, 100, 42)) == list(
        fuzz.mutated_cases(corpus, 100, 42))


def test_cli_smoke(capsys):
    assert fuzz.main(["--target", "index", "--smoke", "10"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["accepted"] + report["refused"] == len(fuzz.seeds("index")) + 10


def test_seed_directory_is_not_overwritten(tmp_path):
    dest = tmp_path / "corpus"
    args = ["--target", "index", "--seed-dir", str(dest)]
    assert fuzz.main(args) == 0
    assert (dest / "seed-1").read_bytes() == fuzz.seeds("index")[1]
    with pytest.raises(FileExistsError):
        fuzz.main(args)
