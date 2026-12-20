#include "../windows/runtime/fileio.h"
#include "../windows/runtime/stat_win.h"

#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <stdint.h>
#include <stddef.h>

namespace {

constexpr int kAtFdcwd = -100;
constexpr unsigned kAtSymlinkNofollow = 0x100;
constexpr unsigned kAtEmptyPath = 0x1000;
constexpr uint32_t kSIfmt = 0170000;
constexpr uint32_t kSIfreg = 0100000;
constexpr uint32_t kSIfdir = 0040000;
constexpr uint32_t kSIflnk = 0120000;

unsigned failures;

uint32_t read_u32(const unsigned char* bytes, size_t offset) {
    return static_cast<uint32_t>(bytes[offset]) |
           (static_cast<uint32_t>(bytes[offset + 1]) << 8) |
           (static_cast<uint32_t>(bytes[offset + 2]) << 16) |
           (static_cast<uint32_t>(bytes[offset + 3]) << 24);
}

uint64_t read_u64(const unsigned char* bytes, size_t offset) {
    return static_cast<uint64_t>(read_u32(bytes, offset)) |
           (static_cast<uint64_t>(read_u32(bytes, offset + 4)) << 32);
}

uint16_t read_u16(const unsigned char* bytes, size_t offset) {
    return static_cast<uint16_t>(bytes[offset]) |
           (static_cast<uint16_t>(bytes[offset + 1]) << 8);
}

void check(bool condition, const char* message) {
    if (condition) return;
    ++failures;
    OutputDebugStringA("stat test failed: ");
    OutputDebugStringA(message);
    OutputDebugStringA("\n");
}

void append_pid(wchar_t* output, size_t capacity, DWORD pid) {
    static const wchar_t prefix[] = L"out\\stat-test\\stat-link-";
    size_t at = 0;
    while (prefix[at] && at + 1 < capacity) {
        output[at] = prefix[at];
        ++at;
    }
    wchar_t digits[10];
    size_t count = 0;
    do {
        digits[count++] = static_cast<wchar_t>(L'0' + pid % 10);
        pid /= 10;
    } while (pid && count < sizeof(digits) / sizeof(digits[0]));
    while (count && at + 1 < capacity) output[at++] = digits[--count];
    output[at] = L'\0';
}

} // namespace

extern "C" void stat_test_entry() {
    unsigned char status[144]{};
    unsigned char by_path[144]{};
    unsigned char by_empty_path[144]{};
    unsigned char statusx[256]{};
    unsigned char statusx_empty[256]{};
    bool symlink_case_ran = false;

    const char* const file = "out/stat-test/stat-\xce\xa9.bin";
    const intptr_t created = rt_openat(kAtFdcwd, file, 2 | 0100 | 01000, 0600);
    check(created >= 3, "create UTF-8 test file");
    if (created >= 3) {
        check(rt_write(static_cast<int>(created), "stats", 5) == 5,
              "write test contents");
        check(rt_close(static_cast<int>(created)) == 0, "close created file");
    }

    const intptr_t fd = rt_openat(kAtFdcwd, file, 0, 0);
    check(fd >= 3, "open test file for fstat");
    if (fd >= 3) {
        check(rt_fstat(static_cast<int>(fd), status) == 0, "fstat succeeds");
        check((read_u32(status, 24) & kSIfmt) == kSIfreg, "fstat reports regular file");
        check(read_u64(status, 48) == 5, "fstat reports file size");
        check(read_u64(status, 16) >= 1, "fstat reports a link count");
        check(read_u64(status, 8) != 0, "fstat reports an inode");
        check(read_u32(status, 56) == 4096, "fstat reports Linux block size");
        check(read_u64(status, 80) < 1000000000ull &&
              read_u64(status, 96) < 1000000000ull &&
              read_u64(status, 112) < 1000000000ull,
              "fstat timestamps use nanoseconds");

        check(rt_newfstatat(kAtFdcwd, file, by_path, 0) == 0,
              "newfstatat succeeds for UTF-8 relative path");
        check(read_u64(by_path, 8) == read_u64(status, 8) &&
              read_u64(by_path, 48) == read_u64(status, 48),
              "newfstatat matches fstat identity and size");

        check(rt_newfstatat(static_cast<int>(fd), "", by_empty_path,
                            kAtEmptyPath) == 0,
              "newfstatat supports AT_EMPTY_PATH");
        check(read_u64(by_empty_path, 8) == read_u64(status, 8),
              "AT_EMPTY_PATH reports descriptor identity");

        check(rt_statx(kAtFdcwd, file, 0, 0xffffffffu, statusx) == 0,
              "statx succeeds");
        check((read_u32(statusx, 0) & 0x7ffu) == 0x7ffu,
              "statx reports basic-stat mask");
        check((read_u32(statusx, 0) & 0x800u) != 0,
              "statx reports birth time");
        check((read_u16(statusx, 28) & kSIfmt) == kSIfreg,
              "statx reports regular file");
        check(read_u64(statusx, 32) == read_u64(status, 8) &&
              read_u64(statusx, 40) == 5,
              "statx reports inode and size");

        check(rt_statx(static_cast<int>(fd), "", kAtEmptyPath, 0,
                       statusx_empty) == 0,
              "statx supports AT_EMPTY_PATH");
        check(read_u64(statusx_empty, 32) == read_u64(status, 8),
              "statx AT_EMPTY_PATH reports descriptor identity");

        check(rt_fstat(static_cast<int>(fd), nullptr) == -14,
              "fstat rejects null output with EFAULT");
        check(rt_fstat(static_cast<int>(fd), reinterpret_cast<void*>(1)) == -14,
              "fstat rejects inaccessible output with EFAULT");
        check(rt_newfstatat(kAtFdcwd, reinterpret_cast<const char*>(1),
                            by_path, 0) == -14,
              "newfstatat rejects inaccessible path with EFAULT");
        check(rt_close(static_cast<int>(fd)) == 0, "close test descriptor");
        check(rt_fstat(static_cast<int>(fd), status) == -9,
              "fstat rejects closed descriptor with EBADF");
    }

    check(rt_fstat(9999, status) == -9, "fstat rejects invalid descriptor");
    check(rt_newfstatat(kAtFdcwd, "out/stat-test/missing", by_path, 0) == -2,
          "newfstatat maps a missing file to ENOENT");
    check(rt_newfstatat(kAtFdcwd, file, by_path, 0x4000) == -22,
          "newfstatat rejects unsupported flags");
    check(rt_newfstatat(9999, "", by_path, kAtEmptyPath) == -9,
          "newfstatat maps invalid empty-path fd to EBADF");
    check(rt_statx(kAtFdcwd, "out/stat-test/missing", 0, 0, statusx) == -2,
          "statx maps a missing file to ENOENT");
    check(rt_statx(kAtFdcwd, file, 0x80000000u, 0, statusx) == -22,
          "statx rejects unsupported flags");

    check(rt_newfstatat(kAtFdcwd, "out/stat-test", by_path, 0) == 0,
          "newfstatat stats a directory");
    check((read_u32(by_path, 24) & kSIfmt) == kSIfdir,
          "newfstatat reports directory type");
    const intptr_t directory_fd = rt_openat(kAtFdcwd, "out/stat-test", 0200000, 0);
    check(directory_fd >= 3, "open directory descriptor");
    if (directory_fd >= 3) {
        check(rt_newfstatat(static_cast<int>(directory_fd),
                            "stat-\xce\xa9.bin", by_path, 0) == 0,
              "newfstatat resolves a path relative to a directory fd");
        check((read_u32(by_path, 24) & kSIfmt) == kSIfreg &&
              read_u64(by_path, 48) == 5,
              "directory-fd query returns target metadata");
        check(rt_close(static_cast<int>(directory_fd)) == 0,
              "close directory descriptor");
    }

    HANDLE stdout_handle = GetStdHandle(STD_OUTPUT_HANDLE);
    if (stdout_handle && stdout_handle != INVALID_HANDLE_VALUE) {
        check(rt_fstat(1, status) == 0, "fstat supports stdout handle");
        check((read_u32(status, 24) & kSIfmt) != 0,
              "fstat gives stdout a Linux file type");
    }

    wchar_t link_path[64]{};
    append_pid(link_path, sizeof(link_path) / sizeof(link_path[0]), GetCurrentProcessId());
    if (GetFileAttributesW(link_path) == INVALID_FILE_ATTRIBUTES) {
        const DWORD symlink_flags = 0x2; // SYMBOLIC_LINK_FLAG_ALLOW_UNPRIVILEGED_CREATE
        if (CreateSymbolicLinkW(link_path, L"stat-\u03a9.bin", symlink_flags)) {
            symlink_case_ran = true;
            unsigned char link_stat[144]{};
            // Use an ASCII relative name derived from the process id for the
            // actual no-follow check, keeping UTF-8 conversion independently
            // covered by the regular-file query above.
            char relative_link[64] = "out/stat-test/stat-link-";
            char digits[10];
            size_t count = 0;
            DWORD pid = GetCurrentProcessId();
            do {
                digits[count++] = static_cast<char>('0' + pid % 10);
                pid /= 10;
            } while (pid && count < sizeof(digits));
            size_t at = 24;
            while (count) relative_link[at++] = digits[--count];
            relative_link[at] = '\0';
            check(rt_newfstatat(kAtFdcwd, relative_link, link_stat,
                                kAtSymlinkNofollow) == 0,
                  "newfstatat opens symlink itself with AT_SYMLINK_NOFOLLOW");
            check((read_u32(link_stat, 24) & kSIfmt) == kSIflnk,
                  "newfstatat reports symlink type");
            check(rt_newfstatat(kAtFdcwd, relative_link, link_stat, 0) == 0 &&
                  (read_u32(link_stat, 24) & kSIfmt) == kSIfreg,
                  "newfstatat follows symlink by default");
            unsigned char link_statx[256]{};
            check(rt_statx(kAtFdcwd, relative_link, kAtSymlinkNofollow, 0,
                           link_statx) == 0 &&
                  (read_u16(link_statx, 28) & kSIfmt) == kSIflnk,
                  "statx honors AT_SYMLINK_NOFOLLOW");
            DeleteFileW(link_path);
        }
    }

    if (failures) {
        OutputDebugStringA("stat test failed; see debugger output\n");
        ExitProcess(1);
    }
    const char passed[] = "Windows Rattle stat ABI passed\r\n";
    const char passed_without_symlink[] =
        "Windows Rattle stat ABI passed; symlink case skipped\r\n";
    const char* message = symlink_case_ran ? passed : passed_without_symlink;
    const DWORD message_length = static_cast<DWORD>(symlink_case_ran
        ? sizeof(passed) - 1 : sizeof(passed_without_symlink) - 1);
    DWORD written = 0;
    HANDLE output = GetStdHandle(STD_OUTPUT_HANDLE);
    if (output && output != INVALID_HANDLE_VALUE)
        WriteFile(output, message, message_length, &written, nullptr);
    ExitProcess(0);
}
