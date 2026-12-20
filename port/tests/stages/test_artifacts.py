import hashlib
from pathlib import Path
import struct
import sys
import tempfile
import unittest

from bootstrap.stages import artifacts


_SCRATCH = Path(__file__).parent


def _x64_pe(*, managed: bool = False, machine: int = 0x8664, magic: int = 0x20B,
            characteristics: int = 0x0022) -> bytes:
    """Build the smallest structurally valid x64 PE fixture used by these tests."""
    result = bytearray(0x80)
    result[:2] = b"MZ"
    struct.pack_into("<I", result, 0x3C, 0x80)

    coff = struct.pack("<HHIIIHH", machine, 1, 0, 0, 0, 240, characteristics)
    optional = bytearray(240)
    struct.pack_into("<H", optional, 0, magic)
    struct.pack_into("<I", optional, 56, 0x2000)  # SizeOfImage
    struct.pack_into("<I", optional, 60, 0x200)  # SizeOfHeaders
    struct.pack_into("<I", optional, 108, 16)  # NumberOfRvaAndSizes
    if managed:
        # IMAGE_DIRECTORY_ENTRY_COM_DESCRIPTOR. The parser must accept x64
        # managed images just as it accepts native x64 PE executables.
        struct.pack_into("<II", optional, 112 + 14 * 8, 0x1000, 0x48)

    result.extend(b"PE\0\0")
    result.extend(coff)
    result.extend(optional)
    section = (
        b".text\0\0\0"
        + struct.pack("<IIIIIIHHI", 1, 0x1000, 1, 0x200, 0, 0, 0, 0, 0x60000020)
    )
    result.extend(section)
    result.extend(bytes(0x200 - len(result)))
    result.append(0xC3)
    return bytes(result)


class ArtifactsTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(dir=_SCRATCH)
        self.root = Path(self.scratch.name)

    def tearDown(self):
        self.scratch.cleanup()

    def write(self, relative: str, data: bytes) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_plain_accepts_regular_python_executable(self):
        artifacts.plain(Path(sys.executable))

    def test_plain_rejects_missing_file_and_directory_with_path(self):
        missing = self.root / "missing.bin"
        with self.assertRaises(ValueError) as error:
            artifacts.plain(missing)
        self.assertIn(str(missing), str(error.exception))

        directory = self.root / "directory"
        directory.mkdir()
        with self.assertRaises(ValueError) as error:
            artifacts.plain(directory)
        self.assertIn(str(directory), str(error.exception))

    def test_plain_rejects_symbolic_link(self):
        target = self.write("target.bin", b"target")
        link = self.root / "link.bin"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"symbolic links are unavailable: {error}")
        with self.assertRaises(ValueError) as error:
            artifacts.plain(link)
        self.assertIn(str(link), str(error.exception))

    def test_digest_is_sha256_of_file_bytes(self):
        path = self.write("artifact.bin", b"stage output\0with binary data")
        self.assertEqual(artifacts.digest(path), hashlib.sha256(path.read_bytes()).hexdigest())

    def test_executable_accepts_python_x64_pe(self):
        artifacts.executable(Path(sys.executable))

    def test_executable_rejects_elf(self):
        path = self.write("linux.exe", b"\x7fELF\x02\x01\x01\0" + bytes(64))
        with self.assertRaises(ValueError) as error:
            artifacts.executable(path)
        self.assertIn(str(path), str(error.exception))
        self.assertIn("ELF", str(error.exception))

    def test_executable_rejects_malformed_pe(self):
        path = self.write("truncated.exe", b"MZ" + bytes(8))
        with self.assertRaises(ValueError) as error:
            artifacts.executable(path)
        self.assertIn(str(path), str(error.exception))
        self.assertIn("malformed", str(error.exception))

    def test_executable_rejects_non_x64_pe(self):
        path = self.write("x86.exe", _x64_pe(machine=0x014C, magic=0x010B))
        with self.assertRaises(ValueError) as error:
            artifacts.executable(path)
        self.assertIn(str(path), str(error.exception))
        self.assertIn("not x64", str(error.exception))

    def test_executable_rejects_dll_even_with_executable_image_flag(self):
        path = self.write("stage.dll", _x64_pe(characteristics=0x2022))
        with self.assertRaises(ValueError) as error:
            artifacts.executable(path)
        self.assertIn(str(path), str(error.exception))
        self.assertIn("DLL", str(error.exception))

    def test_executable_accepts_managed_x64_csc_fixture(self):
        path = self.write("csc.exe", _x64_pe(managed=True))
        artifacts.executable(path)

    def test_compare_accepts_identical_nested_binary_trees(self):
        left = self.root / "left"
        right = self.root / "right"
        (left / "nested").mkdir(parents=True)
        (right / "nested").mkdir(parents=True)
        (left / "root.bin").write_bytes(b"root\0")
        (right / "root.bin").write_bytes(b"root\0")
        (left / "nested" / "stage.exe").write_bytes(_x64_pe(managed=True))
        (right / "nested" / "stage.exe").write_bytes(_x64_pe(managed=True))

        self.assertIsNone(artifacts.compare(left, right))

    def test_compare_reports_first_different_byte(self):
        left = self.write("left/nested/stage.bin", b"abc\0left")
        right = self.write("right/nested/stage.bin", b"abc\0right")
        with self.assertRaises(ValueError) as error:
            artifacts.compare(left.parents[1], right.parents[1])
        message = str(error.exception)
        self.assertIn("stage.bin", message)
        self.assertIn("first differing byte at offset 4", message)

    def test_compare_reports_name_mismatch(self):
        left = self.root / "left"
        right = self.root / "right"
        left.mkdir()
        right.mkdir()
        (left / "stage4.exe").write_bytes(b"same")
        (right / "stage5.exe").write_bytes(b"same")

        with self.assertRaises(ValueError) as error:
            artifacts.compare(left, right)
        self.assertIn("only in", str(error.exception))
        self.assertTrue("stage4.exe" in str(error.exception) or "stage5.exe" in str(error.exception))

    def test_compare_reports_file_directory_mismatch(self):
        left = self.write("left/item", b"data")
        right = self.root / "right/item"
        right.mkdir(parents=True)

        with self.assertRaises(ValueError) as error:
            artifacts.compare(left.parents[0], right.parents[0])
        self.assertIn("item", str(error.exception))
        self.assertIn("directory", str(error.exception))

    def test_compare_rejects_missing_root_with_path(self):
        left = self.root / "missing-left"
        right = self.root / "right"
        right.mkdir()
        with self.assertRaises(ValueError) as error:
            artifacts.compare(left, right)
        self.assertIn(str(left), str(error.exception))


if __name__ == "__main__":
    unittest.main()
