"""Seal and unseal a folder: `python -m harbor_sim.arena.vault seal|unseal FOLDER` (key on stdin, hex).

Sealing encrypts every file into FOLDER.sealed (SHA-256 counter-mode keystream, HMAC-SHA256 tag per
file, the relative path encrypted too) and deletes the plaintext. Unsealing checks every tag first,
so tampering or a wrong key changes nothing. Standard library only."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import shutil
import sys
from pathlib import Path


def _keystream(key: bytes, nonce: bytes, size: int) -> bytes:
    blocks = (hashlib.sha256(key + nonce + i.to_bytes(8, "little")).digest() for i in range((size + 31) // 32))
    return b"".join(blocks)[:size]


def _xor(data: bytes, stream: bytes) -> bytes:
    return (int.from_bytes(data, "little") ^ int.from_bytes(stream, "little")).to_bytes(len(data), "little")


def encrypt(key: bytes, plaintext: bytes) -> bytes:
    nonce = secrets.token_bytes(16)
    body = _xor(plaintext, _keystream(key[:32], nonce, len(plaintext)))
    tag = hmac.new(key[32:], nonce + body, hashlib.sha256).digest()
    return nonce + tag + body


def decrypt(key: bytes, blob: bytes) -> bytes:
    nonce, tag, body = blob[:16], blob[16:48], blob[48:]
    if not hmac.compare_digest(tag, hmac.new(key[32:], nonce + body, hashlib.sha256).digest()):
        raise ValueError("tag mismatch: wrong key or tampered file")
    return _xor(body, _keystream(key[:32], nonce, len(body)))


def seal(folder: Path, key: bytes) -> int:
    sealed = folder.with_name(folder.name + ".sealed")
    if sealed.exists():
        raise FileExistsError(f"{sealed} already exists")
    sealed.mkdir()
    count = 0
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        relative = path.relative_to(folder).as_posix().encode()
        record = json.dumps({"path": encrypt(key, relative).hex()}).encode()
        (sealed / f"{count:06d}.bin").write_bytes(len(record).to_bytes(4, "little") + record
                                                  + encrypt(key, path.read_bytes()))
        count += 1
    shutil.rmtree(folder)
    return count


def unseal(folder: Path, key: bytes) -> int:
    sealed = folder.with_name(folder.name + ".sealed")
    files = []
    for blob_path in sorted(sealed.glob("*.bin")):
        blob = blob_path.read_bytes()
        size = int.from_bytes(blob[:4], "little")
        record = json.loads(blob[4:4 + size])
        relative = decrypt(key, bytes.fromhex(record["path"])).decode()
        files.append((relative, decrypt(key, blob[4 + size:])))  # all checked before anything is written
    for relative, data in files:
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    shutil.rmtree(sealed)
    return len(files)


def main() -> None:
    command, folder = sys.argv[1], Path(sys.argv[2]).resolve()
    key = bytes.fromhex(sys.stdin.readline().strip())
    if len(key) != 64:
        sys.exit("key must be 64 bytes of hex")
    count = (seal if command == "seal" else unseal)(folder, key)
    print(f"{command}ed {count} files: {folder}")


if __name__ == "__main__":
    main()
