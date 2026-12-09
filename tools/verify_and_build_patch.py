#!/usr/bin/env python3
"""
Verify a Symbian S60v3 FP2 XIP ROM `aknskins.dll` binary and generate
the `TransparentIdleBars_E72.rmp` ROMPatcher+ patch.

No third-party dependencies required (standard library only).

Usage:
    python tools/verify_and_build_patch.py <path/to/aknskins.dll> [-o patches/TransparentIdleBars_E72.rmp]
"""

import argparse
import os
import struct
import sys

ROM_HEADER_SIZE = 0x78
AKNSKINS_UID3 = 0x10005A26

# 14-byte signature inside AknsDrawUtils::Background (aknskins@6):
#   ldr  r0, [r6, #0x1c]     ; F0 69  (iOffScreenBitmap)
#   cmp  r0, #0              ; 00 28
#   beq  <unmasked_loop>     ; 59 D0
#   movs r7, #0              ; 00 27  <-- patched to `b <gc_cleanup>` (40 E0)
#   str  r7, [sp, #0x1c]     ; 07 97
#   blx  <User::Trap...>     ; 06 F0 D0 EE  (first 4 bytes of BLX)
ORIG_SIGNATURE_PREFIX = bytes.fromhex("F069002859D0")
ORIG_TARGET_INSN = bytes.fromhex("0027")
ORIG_SIGNATURE_SUFFIX_2B = bytes.fromhex("0797")

# Expected GC cleanup sequence 0x84 bytes after 0x81e2b2e2 (at +0x84 from patch site):
#   ldr  r0, [sp, #0x90]     ; 24 98
#   lsls r0, r0, #29         ; 40 07
CLEANUP_PROLOGUE = bytes.fromhex("24984007")


def decode_thumb_simple(data: bytes, base_va: int, start_off: int, end_off: int) -> str:
    """Minimal Thumb-1 disassembler for displaying the patched region."""
    regs = [f"r{i}" for i in range(8)]
    conds = ["eq", "ne", "cs", "cc", "mi", "pl", "vs", "vc", "hi", "ls", "ge", "lt", "gt", "le", "al", "nv"]
    lines = []
    off = start_off
    while off < end_off and off + 2 <= len(data):
        va = base_va + (off - ROM_HEADER_SIZE)
        hw = struct.unpack_from("<H", data, off)[0]
        step = 2
        asm = f".short  0x{hw:04x}"

        if (hw & 0xF800) == 0xF000 and off + 4 <= len(data):
            hw2 = struct.unpack_from("<H", data, off + 2)[0]
            if (hw2 & 0xE800) in (0xE800, 0xF800):
                hi = hw & 0x7FF
                if hi & 0x400:
                    hi -= 0x800
                lo = hw2 & 0x7FF
                if (hw2 & 0xF800) == 0xF800:
                    tgt = (va + 4) + (hi << 12) + (lo << 1)
                    asm = f"bl      0x{tgt:08x}"
                else:
                    tgt = ((va + 4) + (hi << 12) + (lo << 1)) & ~3
                    asm = f"blx     0x{tgt:08x}"
                step = 4
        elif (hw >> 11) in (0, 1, 2):
            op = ["lsls", "lsrs", "asrs"][hw >> 11]
            asm = f"{op:<8s}{regs[hw & 7]}, {regs[(hw >> 3) & 7]}, #{(hw >> 6) & 0x1F}"
        elif (hw >> 11) == 3:
            sub = (hw >> 9) & 3
            op = ["adds", "subs", "adds", "subs"][sub]
            rm_str = regs[(hw >> 6) & 7] if sub < 2 else f"#{(hw >> 6) & 7}"
            asm = f"{op:<8s}{regs[hw & 7]}, {regs[(hw >> 3) & 7]}, {rm_str}"
        elif (hw >> 11) in (4, 5, 6, 7):
            op = ["movs", "cmp", "adds", "subs"][(hw >> 11) - 4]
            asm = f"{op:<8s}{regs[(hw >> 8) & 7]}, #0x{hw & 0xFF:x}"
        elif (hw >> 13) == 3 and ((hw >> 12) & 1) == 0:
            op = "ldr" if ((hw >> 11) & 1) else "str"
            asm = f"{op:<8s}{regs[hw & 7]}, [{regs[(hw >> 3) & 7]}, #0x{((hw >> 6) & 0x1F) * 4:x}]"
        elif (hw >> 12) == 9:
            op = "ldr" if ((hw >> 11) & 1) else "str"
            asm = f"{op:<8s}{regs[(hw >> 8) & 7]}, [sp, #0x{(hw & 0xFF) * 4:x}]"
        elif (hw >> 12) == 0xD and ((hw >> 8) & 0xF) != 0xF:
            cond = conds[(hw >> 8) & 0xF]
            imm8 = hw & 0xFF
            if imm8 & 0x80:
                imm8 -= 0x100
            asm = f"b{cond:<7s}0x{va + 4 + (imm8 << 1):08x}"
        elif (hw >> 11) == 0x1C:
            imm11 = hw & 0x7FF
            if imm11 & 0x400:
                imm11 -= 0x800
            asm = f"b       0x{va + 4 + (imm11 << 1):08x}"

        raw_hex = data[off : off + step].hex()
        lines.append(f"  0x{va:08x} (0x{off:06x}): {raw_hex:<8s}  {asm}")
        off += step
    return "\n".join(lines)


def verify_and_build(dll_path: str, out_rmp_path: str | None) -> int:
    with open(dll_path, "rb") as f:
        data = f.read()

    if len(data) < ROM_HEADER_SIZE + 0x200:
        print(f"[ERROR] File is too small to be a valid XIP ROM DLL ({len(data)} bytes).", file=sys.stderr)
        return 1

    uid1, uid2, uid3, uid_crc = struct.unpack_from("<4I", data, 0)
    entry_point, code_base = struct.unpack_from("<2I", data, 0x10)

    print(f"[*] Loaded: {dll_path} ({len(data)} bytes)")
    print(f"[*] UIDs:   0x{uid1:08x} / 0x{uid2:08x} / 0x{uid3:08x} (CRC: 0x{uid_crc:08x})")
    print(f"[*] XIP Code Address: 0x{code_base:08x} (Entry: 0x{entry_point:08x})")

    if uid3 != AKNSKINS_UID3:
        print(
            f"[WARNING] Expected aknskins.dll UID3 0x{AKNSKINS_UID3:08x}, got 0x{uid3:08x}.",
            file=sys.stderr,
        )

    probe = ORIG_SIGNATURE_PREFIX + ORIG_TARGET_INSN + ORIG_SIGNATURE_SUFFIX_2B
    matches = []
    pos = ROM_HEADER_SIZE
    while True:
        idx = data.find(probe, pos)
        if idx < 0:
            break
        matches.append(idx)
        pos = idx + 1

    if len(matches) != 1:
        print(
            f"[ERROR] Expected 1 match for masked-layer draw block, found {len(matches)}.",
            file=sys.stderr,
        )
        return 1

    win_start = matches[0]
    patch_off = win_start + len(ORIG_SIGNATURE_PREFIX)
    win_end = win_start + 14  # 6B prefix + 2B target + 6B suffix

    orig_window = data[win_start:win_end]
    if data.count(orig_window) != 1:
        print("[ERROR] 14-byte SnR window is not unique in this binary!", file=sys.stderr)
        return 1

    # Locate cleanup epilogue (`ldr r0, [sp, #0x90]; lsls r0, r0, #29`) shortly after patch_off
    cleanup_off = data.find(CLEANUP_PROLOGUE, patch_off, patch_off + 0x100)
    if cleanup_off < 0 or ((cleanup_off - patch_off) % 2 != 0):
        print("[ERROR] Could not locate expected GC cleanup epilogue within +0x100 bytes.", file=sys.stderr)
        return 1

    patch_va = code_base + (patch_off - ROM_HEADER_SIZE)
    cleanup_va = code_base + (cleanup_off - ROM_HEADER_SIZE)
    delta = cleanup_va - (patch_va + 4)

    if not (-2048 <= delta <= 2046 and delta % 2 == 0):
        print(f"[ERROR] Branch delta {delta} out of Thumb-1 unconditional branch range.", file=sys.stderr)
        return 1

    branch_hw = 0xE000 | ((delta >> 1) & 0x7FF)
    branch_bytes = struct.pack("<H", branch_hw)

    rel = patch_off - win_start
    new_window = orig_window[:rel] + branch_bytes + orig_window[rel + 2 :]

    print(f"[*] Found unique SnR window at file offset 0x{win_start:06x} (patch site VA 0x{patch_va:08x})")
    print(f"[*] Cleanup epilogue at VA 0x{cleanup_va:08x} (delta = +0x{delta:x} -> Thumb opcode 0x{branch_hw:04x})")

    print("\n--- BEFORE PATCH ---")
    print(decode_thumb_simple(data, code_base, win_start - 4, win_end))

    patched = bytearray(data)
    patched[win_start:win_end] = new_window

    print("\n--- AFTER PATCH ---")
    print(decode_thumb_simple(bytes(patched), code_base, win_start - 4, win_end))

    snr_line = f"SnR:sys\\bin\\aknskins.dll:{orig_window.hex().upper()}:{new_window.hex().upper()}"
    print(f"\n[*] Generated ROMPatcher+ directive:\n    {snr_line}")

    if out_rmp_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_rmp_path)), exist_ok=True)
        rmp_text = (
            "; TransparentIdleBars_E72.rmp\r\n"
            "; Nokia E72 (Symbian OS 9.3 / S60v3 FP2, 320x240) - Transparent Top & Bottom Home Screen Bars\r\n"
            "; Skips drawing masked theme bar overlays on top of a custom fullscreen wallpaper\r\n"
            f"; in AknsDrawUtils::Background (sys\\bin\\aknskins.dll @ VA 0x{patch_va:08x} / offset 0x{patch_off:06x}).\r\n"
            "; Safe: menus, apps, and default theme backgrounds (when no wallpaper is set) remain unchanged.\r\n"
            f"{snr_line}\r\n"
        )
        with open(out_rmp_path, "wb") as out_f:
            out_f.write(rmp_text.encode("ascii"))
        print(f"[*] Wrote patch file to: {out_rmp_path}")

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify Symbian S60v3 FP2 aknskins.dll and build TransparentIdleBars_E72.rmp"
    )
    parser.add_argument("dll", help="Path to XIP ROM dump of Z:\\sys\\bin\\aknskins.dll")
    parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="Optional output path for the generated .rmp patch file",
    )
    args = parser.parse_args()
    return verify_and_build(args.dll, args.output)


if __name__ == "__main__":
    sys.exit(main())
