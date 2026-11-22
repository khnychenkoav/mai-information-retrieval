"""Verify and restore the November 2026 Information Retrieval snapshot."""
import argparse
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import tarfile


class JoinedParts:
    """Read the release assets as one compressed stream."""

    def __init__(self, paths):
        self.paths = iter(paths)
        self.current = None

    def read(self, size):
        result = bytearray()
        while len(result) < size:
            if self.current is None:
                path = next(self.paths, None)
                if path is None:
                    break
                self.current = path.open("rb")
            data = self.current.read(size - len(result))
            result.extend(data)
            if not data:
                self.current.close()
                self.current = None
        return bytes(result)

    def close(self):
        if self.current is not None:
            self.current.close()
            self.current = None


def verified_paths(download_dir):
    checksums = (download_dir / "SHA256SUMS.txt").read_text(encoding="ascii")
    paths = []
    for number, line in enumerate(checksums.splitlines(), 1):
        digest, filename = line.split(maxsplit=1)
        expected_filename = f"mai-ir-full-2026-11-22.tar.zst.part{number:02d}"
        if filename != expected_filename or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"Invalid checksum record {number}")
        path = download_dir / filename
        with path.open("rb") as data:
            if hashlib.file_digest(data, "sha256").hexdigest() != digest:
                raise ValueError(f"SHA-256 mismatch: {path.name}")
        paths.append(path)
    if not paths:
        raise ValueError("No parts in SHA256SUMS.txt")
    return paths


def validate_member(member, root):
    path = PurePosixPath(member.name)
    if not path.parts or path.parts[0] != root or path.is_absolute() or ".." in path.parts:
        raise ValueError(f"Unexpected archive path: {member.name}")
    if "\\" in member.name or ":" in member.name:
        raise ValueError(f"Unexpected archive path: {member.name}")
    if not (member.isfile() or member.isdir() or member.islnk() or member.issym()):
        raise ValueError(f"Unexpected archive entry: {member.name}")


def restore(paths, destination):
    destination.mkdir(parents=True, exist_ok=False)
    root = "Информационный поиск"
    source = JoinedParts(paths)
    junctions = []
    try:
        with tarfile.open(fileobj=source, mode="r|zst", bufsize=1024**2) as archive:
            def members():
                for member in archive:
                    validate_member(member, root)
                    if member.issym():
                        junctions.append((member.name, member.linkname))
                    else:
                        yield member
            archive.extractall(destination, members=members(), filter="data")
    finally:
        source.close()

    restored_root = (destination / root).resolve(strict=True)
    for name, linkname in junctions:
        link = destination / name
        target = (link.parent / linkname).resolve(strict=True)
        if not target.is_relative_to(restored_root) or not target.is_dir():
            raise ValueError(f"Invalid junction target: {name}")
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            link.symlink_to(linkname, target_is_directory=True)
    return restored_root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True, help="New directory to create")
    parser.add_argument("--downloads", type=Path, default=Path.cwd(), help="Directory containing downloaded parts")
    args = parser.parse_args()
    paths = verified_paths(args.downloads)
    print(restore(paths, args.destination.resolve()))


if __name__ == "__main__":
    main()
