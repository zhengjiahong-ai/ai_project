"""Audit the official Python distribution without executing pickle opcodes."""

import hashlib
import json
import pickletools
import sys
import tarfile
from collections import Counter
from pathlib import Path


OFFICIAL_MD5 = "c58f30108f718f92721af3b95e74349a"
TRAIN = {f"data_batch_{index}" for index in range(1, 6)}
TEST = "test_batch"
ROWS = 10_000
ROW_BYTES = 3_072


def read_batch(payload):
    pixels = None
    labels = None
    reading_labels = False
    for op, value, _ in pickletools.genops(payload):
        if op.name in {"BINSTRING", "SHORT_BINSTRING", "BINBYTES", "SHORT_BINBYTES", "BINUNICODE"}:
            if value in ("labels", b"labels"):
                if labels is not None:
                    raise ValueError("Duplicate labels key")
                labels = []
                reading_labels = True
            elif len(value) == ROWS * ROW_BYTES:
                if pixels is not None:
                    raise ValueError("Multiple image buffers")
                pixels = value.encode("latin1") if isinstance(value, str) else value
        elif reading_labels and op.name in {"BININT", "BININT1", "BININT2"}:
            labels.append(value)
            if len(labels) == ROWS:
                reading_labels = False
    if pixels is None or labels is None or len(labels) != ROWS:
        raise ValueError("Batch lacks the expected images or labels")
    if set(labels) != set(range(10)):
        raise ValueError("Invalid labels")
    image_hashes = Counter(
        hashlib.sha256(pixels[offset : offset + ROW_BYTES]).digest()
        for offset in range(0, len(pixels), ROW_BYTES)
    )
    return image_hashes, Counter(labels)


def audit(archive):
    with archive.open("rb") as source:
        md5 = hashlib.file_digest(source, "md5").hexdigest()
        if md5 != OFFICIAL_MD5:
            raise ValueError("Archive differs from the published dataset checksum")
        source.seek(0)
        sha256 = hashlib.file_digest(source, "sha256").hexdigest()

    seen = set()
    train, test = Counter(), Counter()
    train_labels, test_labels = Counter(), Counter()
    with tarfile.open(archive, "r|gz") as source:
        for entry in source:
            parent, _, name = entry.name.rpartition("/")
            if parent != "cifar-10-batches-py" or name not in TRAIN | {TEST}:
                continue
            if name in seen or not entry.isfile() or not 0 < entry.size <= 32 * 1024**2:
                raise ValueError(f"Unexpected archive entry {entry.name}")
            with source.extractfile(entry) as batch:
                images, labels = read_batch(batch.read())
            seen.add(name)
            if name == TEST:
                test.update(images)
                test_labels.update(labels)
            else:
                train.update(images)
                train_labels.update(labels)
    if seen != TRAIN | {TEST}:
        raise ValueError("Missing batch files")
    if train_labels != Counter({label: 5_000 for label in range(10)}):
        raise ValueError("Unexpected training label counts")
    if test_labels != Counter({label: 1_000 for label in range(10)}):
        raise ValueError("Unexpected test label counts")
    overlap = train.keys() & test.keys()
    return {
        "archiveBytes": archive.stat().st_size,
        "archiveMd5": md5,
        "archiveSha256": sha256,
        "trainCount": train.total(),
        "testCount": test.total(),
        "trainUniquePixels": len(train),
        "testUniquePixels": len(test),
        "trainLabelCounts": dict(sorted(train_labels.items())),
        "testLabelCounts": dict(sorted(test_labels.items())),
        "crossSplitDistinctImageHashes": len(overlap),
        "crossSplitTrainRows": sum(train[key] for key in overlap),
        "crossSplitTestRows": sum(test[key] for key in overlap),
        "method": "SHA-256 of each raw 3072-byte planar RGB row; exact pixels only",
    }


if __name__ == "__main__":
    print(json.dumps(audit(Path(sys.argv[1])), indent=2))
