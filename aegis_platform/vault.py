"""Sealed test outcomes: anyone can lock data, only the owner's passphrase opens it.

    python -m aegis_platform.vault init DIR            # the owner runs this and picks the passphrase
    python -m aegis_platform.vault seal DIR FILE OUT   # encrypt FILE and delete the readable copy

There is deliberately no command to open a sealed file: only a study's final exam does that.
The passphrase is typed at a prompt and never stored, so an agent working in this repo
cannot open this file. That stops accidental and automated peeking. It cannot hide results that
are also public, or that sit in other files on the same machine.
"""
from __future__ import annotations

import getpass
import sys
from pathlib import Path

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

_OAEP = padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)
_MAGIC = b"AEGIS-SEALED-1\n"
MIN_PASSPHRASE = 10


class VaultError(RuntimeError):
    pass


def init(folder: Path | str, passphrase: str) -> None:
    folder = Path(folder)
    if (folder / "public.pem").exists():
        raise VaultError(f"{folder} already has a vault; a new key could not open data sealed with the old one")
    if len(passphrase) < MIN_PASSPHRASE:
        raise VaultError(f"use at least {MIN_PASSPHRASE} characters")
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    folder.mkdir(parents=True, exist_ok=True)
    private = folder / "private.pem"
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.BestAvailableEncryption(passphrase.encode())))
    private.chmod(0o600)
    (folder / "public.pem").write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))


def seal(folder: Path | str, source: Path | str, out: Path | str) -> None:
    """Encrypt ``source`` into ``out``, then delete ``source``."""
    if not (Path(folder) / "public.pem").exists():
        raise VaultError(f"no vault in {folder}; the owner needs to run init first")
    public = serialization.load_pem_public_key((Path(folder) / "public.pem").read_bytes())
    key = Fernet.generate_key()
    wrapped = public.encrypt(key, _OAEP)
    Path(out).write_bytes(_MAGIC + len(wrapped).to_bytes(2, "big") + wrapped + Fernet(key).encrypt(Path(source).read_bytes()))
    Path(source).unlink()


def unseal(folder: Path | str, sealed: Path | str, passphrase: str) -> bytes:
    blob = Path(sealed).read_bytes()
    if not blob.startswith(_MAGIC):
        raise VaultError(f"{sealed} is not sealed")
    try:
        private = serialization.load_pem_private_key((Path(folder) / "private.pem").read_bytes(), passphrase.encode())
    except ValueError:
        raise VaultError("wrong passphrase") from None
    at = len(_MAGIC)
    n = int.from_bytes(blob[at:at + 2], "big")
    return Fernet(private.decrypt(blob[at + 2:at + 2 + n], _OAEP)).decrypt(blob[at + 2 + n:])


if __name__ == "__main__":
    args = sys.argv[1:]
    try:
        if len(args) == 2 and args[0] == "init":
            first = getpass.getpass("Choose a vault passphrase (keep it out of this chat): ")
            if first != getpass.getpass("Again: "):
                raise VaultError("the two did not match")
            init(args[1], first)
            print(f"Vault created in {args[1]}. If you forget the passphrase, sealed files cannot be opened.")
        elif len(args) == 4 and args[0] == "seal":
            seal(*args[1:])
        else:
            sys.exit(__doc__)
    except VaultError as e:
        sys.exit(f"error: {e}")
