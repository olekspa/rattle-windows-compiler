import hashlib
import tempfile
import unittest
from pathlib import Path

from bootstrap.stages import generated


TEST_ROOT = Path(__file__).resolve().parent
LISTINGS = Path("compiler/backend/abi/tables/listings/src/lib.rt")
LOGIC_HASHES = Path("compiler/proving/logic-hashes/src/lib.rt")
SOURCE_HASH = Path("compiler/cli/source-hash/src/lib.rt")


def write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


class GeneratedSourceTests(unittest.TestCase):
    def test_stamp_uses_logical_symlink_path(self):
        data = b"pub fn sparse() {}"
        backing = write(self.repo / "third_party/sparse/src/lib.rt", data)
        root = self.repo / "compiler/sparse/src/lib.rt"
        root.parent.mkdir(parents=True)
        try:
            root.symlink_to(backing)
        except OSError as exc:
            self.skipTest(str(exc))
        row = hashlib.sha256(data).hexdigest() + "  compiler/sparse/src/lib.rt\n"
        expected = hashlib.sha256(row.encode()).hexdigest()[:16]
        self.assertEqual(generated.source_stamp(self.repo, self.build, [root]), expected)


    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(dir=TEST_ROOT)
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.repo = base / "repo"
        self.build = base / "configured-build"

        self.small_root = write(self.repo / "compiler/core/src/lib.rt", b"pub fn core() {}\n")
        write(self.repo / "compiler/core/src/nested.rt", b"pub fn nested() {}\n")
        self.listing_header = write(
            self.repo / "compiler/backend/abi/tables/listings/line.rt",
            b"// listing runtime header\n",
        )
        self.listing_root = write(
            self.build / LISTINGS,
            self.listing_header.read_bytes() + b"pub const COUNT: u8 = 1;\n",
        )
        self.logic_root = write(
            self.build / LOGIC_HASHES,
            b'#![dialect(Rust)]\npub const HASHES: &str = "std '
            + b"a" * 64
            + b' Algebra.antt\n";\n',
        )
        self.source_root = self.build / SOURCE_HASH
        self.roots = [self.small_root, self.listing_root, self.logic_root, self.source_root]
        stamp = generated.source_stamp(self.repo, self.build, self.roots)
        write(
            self.source_root,
            f'#![dialect(Rust)]\npub const HASH: &[u8] = b"{stamp}";\n'.encode(),
        )

    def test_source_stamp_matches_sha256sum_rows_and_uses_configured_build(self) -> None:
        files = [
            (self.small_root, "compiler/core/src/lib.rt"),
            (self.small_root.parent / "nested.rt", "compiler/core/src/nested.rt"),
            (self.listing_root, LISTINGS.as_posix()),
            (self.logic_root, LOGIC_HASHES.as_posix()),
        ]
        rows = sorted(
            f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {name}\n"
            for path, name in files
        )
        expected = hashlib.sha256("".join(rows).encode()).hexdigest()[:16]
        self.assertEqual(generated.source_stamp(self.repo, self.build, self.roots), expected)

    def test_valid_generated_inputs_pass(self) -> None:
        generated.validate(self.repo, self.build, self.roots)

    def test_graph_without_generated_crates_needs_no_generated_directory(self) -> None:
        generated.validate(self.repo, self.build / "missing", [self.small_root])
        generated.validate(self.repo, self.build / "missing", [])

    def test_stale_source_stamp_reports_found_and_expected_values(self) -> None:
        write(
            self.source_root,
            b'#![dialect(Rust)]\npub const HASH: &[u8] = b"0000000000000000";\n',
        )
        with self.assertRaisesRegex(ValueError, "stale compiler source stamp.*found 0000000000000000"):
            generated.validate(self.repo, self.build, self.roots)

    def test_check_stamp_false_validates_content_without_source_mounts(self) -> None:
        write(self.source_root, b'#![dialect(Rust)]\npub const HASH: &[u8] = b"0000000000000000";\n')
        roots_without_mounts = [
            self.listing_root,
            self.logic_root,
            self.source_root,
            self.repo / "library/omitted/src/lib.rt",
        ]
        generated.validate(self.repo, self.build, roots_without_mounts, check_stamp=False)

    def test_empty_generated_input_is_rejected(self) -> None:
        write(self.listing_root, b"")
        with self.assertRaisesRegex(ValueError, "empty generated assembly listing"):
            generated.validate(self.repo, self.build, self.roots)

    def test_missing_generated_input_names_the_expected_file(self) -> None:
        self.logic_root.unlink()
        with self.assertRaises(ValueError) as caught:
            generated.validate(self.repo, self.build, self.roots)
        self.assertIn(str(self.logic_root), str(caught.exception))

    def test_malformed_logic_hash_rows_are_rejected(self) -> None:
        write(
            self.logic_root,
            b'#![dialect(Rust)]\npub const HASHES: &str = "std invalid Algebra.antt\n";\n',
        )
        with self.assertRaisesRegex(ValueError, "invalid generated logic hash row"):
            generated.validate(self.repo, self.build, self.roots)


if __name__ == "__main__":
    unittest.main()
