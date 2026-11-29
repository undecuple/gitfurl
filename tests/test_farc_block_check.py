"""The manual block verifier, using only synthetic streams and independently computed digests."""
import hashlib
import json
import lzma
import os
import random
import zlib

import pytest

from gitfurl import farc
from gitfurl import farc_codecs as fc
from tools.check_farc_block import CheckError, Oracle, check_block, main, open_block

try:
    import cm_writer
    import rolz_writer
except ImportError:
    from tests import cm_writer, rolz_writer


def oracle(data):
    return Oracle(len(data), zlib.crc32(data), hashlib.sha256(data).hexdigest())


def verify(tmp_path, encoded, method, want, **kwargs):
    p = tmp_path / "block"
    p.write_bytes(b"prefix" + encoded + b"suffix")
    with open_block(p) as fd:
        return check_block(fd, method, 6, len(encoded), want, **kwargs)


def test_lzma_repeated_chunks(tmp_path):
    data = random.Random(17).randbytes(24_000) * 2
    encoded = lzma.compress(data, format=lzma.FORMAT_RAW,
                            filters=[{"id": lzma.FILTER_LZMA1, "dict_size": 1 << 20}])
    result, = verify(tmp_path, encoded, "lzma:1mb", oracle(data), chunk=777, repeat=2)
    assert result["checksums_match"]
    assert result["output_bytes"] == len(data)
    assert len(result["wall_seconds"]) == 2
    assert result["median_mib_per_second"] > 0


@pytest.mark.parametrize("wrong", [b"ab", b"ac", b"abcd"])
def test_wrong_oracle(tmp_path, wrong):
    with pytest.raises(CheckError):
        verify(tmp_path, b"abc", "storing", oracle(wrong))


def test_memory_cap(tmp_path):
    with pytest.raises(CheckError, match="memory"):
        verify(tmp_path, b"x", "lzma:1mb", oracle(b"x"), memory_mib=1)


def test_bounds_and_symlinks(tmp_path):
    p = tmp_path / "block"
    p.write_bytes(b"abc")
    with open_block(p) as fd:
        with pytest.raises(CheckError, match="outside"):
            check_block(fd, "storing", 1, 3, oracle(b"abc"))
    link = tmp_path / "link"
    link.symlink_to(p)
    with pytest.raises(OSError), open_block(link):
        pytest.fail("symlink was opened")
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    with pytest.raises(CheckError, match="regular"), open_block(fifo):
        pytest.fail("FIFO was opened")


def test_cli_output_does_not_contain_path_or_hash(tmp_path, capsys):
    p = tmp_path / "private"
    data = b"abc"
    p.write_bytes(data)
    want = oracle(data)
    args = [str(p), "--method", "storing", "--packed-size", "3", "--size", "3",
            "--crc32", f"{want.crc32:x}", "--sha256", want.sha256]
    assert main(args) == 0
    output = capsys.readouterr().out
    assert str(p) not in output and want.sha256 not in output
    assert json.loads(output)[0]["checksums_match"]
    assert main([*args, "--size", "2"]) == 1
    assert json.loads(capsys.readouterr().out)["checksums_match"] is False


def test_rolz_python(tmp_path):
    data = random.Random(5).randbytes(2048)
    result, = verify(tmp_path, rolz_writer.stored_file(data), next(iter(farc.ROLZ_NAMES)),
                     oracle(data), backend="python", chunk=127)
    assert result["backend"] == "python"
    assert result["checksums_match"]


@pytest.mark.skipif(not fc.rolz_native(), reason="native rolz module unavailable")
def test_rolz_both(tmp_path):
    data = random.Random(5).randbytes(2048)
    results = verify(tmp_path, rolz_writer.stored_file(data), next(iter(farc.ROLZ_NAMES)),
                     oracle(data), backend="both", chunk=127)
    assert [result["backend"] for result in results] == ["python", "native"]
    assert all(result["checksums_match"] for result in results)


@pytest.mark.skipif(not fc.cm_available(), reason="native cm module unavailable")
def test_cm(tmp_path):
    data = b"synthetic" * 1000
    result, = verify(tmp_path, cm_writer.encode(data), next(iter(farc.CM_NAMES)), oracle(data),
                     threads=2, memory_mib=1200)
    assert result["checksums_match"]
