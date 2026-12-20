#!/usr/bin/env python3
"""
inject_dylib.py — Injects a dylib into an iOS IPA by adding an LC_LOAD_DYLIB
command to the Mach-O binary.

Usage:
    python3 inject_dylib.py --ipa input.ipa --dylib tweak.dylib --output output.ipa

This script:
1. Extracts the IPA
2. Finds the main app binary
3. Copies the dylib into the app bundle
4. Adds an LC_LOAD_DYLIB load command pointing to @executable_path/KiokuYomiTweak.dylib
5. Repackages as .ipa
"""

import argparse
import struct
import zipfile
import os
import sys
import shutil
import tempfile

# Mach-O constants
MH_MAGIC_64 = 0xFEEDFACF
LC_LOAD_DYLIB = 0x0c
DYLIB_CMD_SIZE = 56  # size of lc_load_dylib_command struct (for 64-bit)


def find_main_binary(app_dir):
    """Find the main executable in the .app bundle."""
    # Read Info.plist to find CFBundleExecutable
    info_plist = os.path.join(app_dir, "Info.plist")
    if os.path.exists(info_plist):
        with open(info_plist, 'rb') as f:
            content = f.read()
            # Simple plist parsing for CFBundleExecutable
            import plistlib
            try:
                plist = plistlib.loads(content)
                exe_name = plist.get("CFBundleExecutable")
                if exe_name:
                    exe_path = os.path.join(app_dir, exe_name)
                    if os.path.exists(exe_path):
                        return exe_path
            except Exception:
                pass

    # Fallback: look for binary matching app name
    app_name = os.path.basename(app_dir).replace('.app', '')
    candidate = os.path.join(app_dir, app_name)
    if os.path.exists(candidate):
        return candidate

    # Last resort: find any non-.plist/.png file that's executable
    for f in os.listdir(app_dir):
        path = os.path.join(app_dir, f)
        if os.path.isfile(path) and not f.endswith(('.plist', '.png', '.jpg', '.json', '.strings')):
            with open(path, 'rb') as fh:
                magic = fh.read(4)
                if magic[:4] in [b'\xcf\xfa\xed\xfe', b'\xce\xfa\xed\xfe']:
                    return path

    return None


def add_load_dylib(binary_path, dylib_install_name):
    """Add an LC_LOAD_DYLIB command to a Mach-O binary."""
    with open(binary_path, 'rb') as f:
        data = bytearray(f.read())

    # Verify it's a 64-bit Mach-O
    magic = struct.unpack_from('<I', data, 0)[0]
    if magic != MH_MAGIC_64:
        print(f"✗ Binary is not 64-bit Mach-O (magic: {hex(magic)})")
        return False

    # Parse mach_header_64
    # struct mach_header_64 {
    #     uint32_t magic;       // 4
    #     int cpu_type;         // 4
    #     int cpu_subtype;      // 4
    #     uint32_t filetype;    // 4
    #     uint32_t ncmds;       // 4  <- offset 16
    #     uint32_t sizeofcmds;  // 4  <- offset 20
    #     uint32_t flags;       // 4
    #     uint32_t reserved;    // 4
    # }  = 32 bytes total

    ncmds_offset = 16
    sizeofcmds_offset = 20

    ncmds = struct.unpack_from('<I', data, ncmds_offset)[0]
    sizeofcmds = struct.unpack_from('<I', data, sizeofcmds_offset)[0]

    # Find the end of existing load commands
    cmd_offset = 32  # start after mach_header_64
    for i in range(ncmds):
        cmd = struct.unpack_from('<I', data, cmd_offset)[0]
        cmdsize = struct.unpack_from('<I', data, cmd_offset + 4)[0]
        cmd_offset += cmdsize

    # Now we need to insert our LC_LOAD_DYLIB at this position
    # The dylib name needs to fit in the command
    # lc_load_dylib_command structure:
    #   uint32_t cmd;          // LC_LOAD_DYLIB (4)
    #   uint32_t cmdsize;      // total size including name (variable)
    #   dylib dylib;           // dylib_struct
    #     uint32_t name_offset;  // offset from start of cmd to name string
    #     uint32_t timestamp;
    #     uint32_t current_version;
    #     uint32_t compat_version;
    #     char name[];          // null-terminated string

    # Calculate needed space
    name_bytes = dylib_install_name.encode('utf-8') + b'\x00'
    # Align to 8 bytes
    padded_name_len = ((len(name_bytes) + 7) // 8) * 8
    total_cmd_size = 24 + padded_name_len  # 24 bytes header + name

    # We need to shift all subsequent load commands and sections right
    # Actually, it's easier to append at the end of load commands
    # But we need to update sizeofcmds and ncmds

    # Strategy: insert the new command right after the last existing command
    # This requires shifting everything after the load commands

    # First, let's find where load commands end (= start of segments/sections)
    load_cmds_end = cmd_offset

    # Create the new load command
    new_cmd = bytearray(total_cmd_size)
    struct.pack_into('<I', new_cmd, 0, LC_LOAD_DYLIB)
    struct.pack_into('<I', new_cmd, 4, total_cmd_size)
    struct.pack_into('<I', new_cmd, 8, 24)  # name_offset (from start of command)
    struct.pack_into('<I', new_cmd, 12, 0)  # timestamp
    struct.pack_into('<I', new_cmd, 16, 0x00010000)  # current_version (1.0.0)
    struct.pack_into('<I', new_cmd, 20, 0x00010000)  # compat_version (1.0.0)
    new_cmd[24:24+len(name_bytes)] = name_bytes

    # Build new binary data
    # Part 1: Everything up to and including load commands
    part1 = data[:load_cmds_end]
    # Part 2: Our new command
    # Part 3: Everything after load commands (segments, sections, etc.)
    part3 = data[load_cmds_end:]

    new_data = bytearray(part1 + new_cmd + part3)

    # Update ncmds and sizeofcmds in the header
    struct.pack_into('<I', new_data, ncmds_offset, ncmds + 1)
    struct.pack_into('<I', new_data, sizeofcmds_offset, sizeofcmds + total_cmd_size)

    # Write back
    with open(binary_path, 'wb') as f:
        f.write(new_data)

    return True


def main():
    parser = argparse.ArgumentParser(description="Inject a dylib into an IPA")
    parser.add_argument("--ipa", required=True, help="Input IPA file")
    parser.add_argument("--dylib", required=True, help="Dylib file to inject")
    parser.add_argument("--output", required=True, help="Output IPA file")
    args = parser.parse_args()

    if not os.path.exists(args.ipa):
        print(f"✗ IPA not found: {args.ipa}")
        sys.exit(1)
    if not os.path.exists(args.dylib):
        print(f"✗ Dylib not found: {args.dylib}")
        sys.exit(1)

    print(f"[*] Extracting IPA: {args.ipa}")

    # Create temp directory
    tmpdir = tempfile.mkdtemp()

    try:
        # Extract IPA
        with zipfile.ZipFile(args.ipa, 'r') as zipf:
            zipf.extractall(tmpdir)

        # Find Payload directory
        payload_dir = os.path.join(tmpdir, "Payload")
        if not os.path.isdir(payload_dir):
            print("✗ No Payload directory found in IPA")
            sys.exit(1)

        # Find the .app bundle
        apps = [d for d in os.listdir(payload_dir) if d.endswith('.app')]
        if len(apps) != 1:
            print(f"✗ Expected exactly 1 .app bundle, found {len(apps)}")
            sys.exit(1)

        app_dir = os.path.join(payload_dir, apps[0])
        print(f"[*] Found app bundle: {apps[0]}")

        # Find the main binary
        binary_path = find_main_binary(app_dir)
        if not binary_path:
            print("✗ Could not find main binary")
            sys.exit(1)

        print(f"[*] Main binary: {os.path.basename(binary_path)}")

        # Copy dylib into app bundle
        dylib_dest = os.path.join(app_dir, os.path.basename(args.dylib))
        shutil.copy2(args.dylib, dylib_dest)
        print(f"[*] Copied dylib to app bundle: {os.path.basename(args.dylib)}")

        # Add LC_LOAD_DYLIB command
        install_name = "@executable_path/" + os.path.basename(args.dylib)
        print(f"[*] Adding LC_LOAD_DYLIB: {install_name}")

        if not add_load_dylib(binary_path, install_name):
            print("✗ Failed to add load command")
            sys.exit(1)

        print("✓ Load command added successfully")

        # Repackage as IPA
        print(f"[*] Creating output IPA: {args.output}")
        with zipfile.ZipFile(args.output, 'w', zipfile.ZIP_DEFLATED) as zipf:
            for root, dirs, files in os.walk(tmpdir):
                for file in files:
                    file_path = os.path.join(root, file)
                    arcname = os.path.relpath(file_path, tmpdir)
                    zipf.write(file_path, arcname)

        print(f"\n✓ Done! Output: {args.output}")
        print(f"  Size: {os.path.getsize(args.output) / 1024 / 1024:.2f} MB")
        print("\nNext steps:")
        print("  1. Re-sign the IPA with your certificate")
        print("  2. Install on device")
        print("  3. Open app — pro features should be unlocked")

    finally:
        shutil.rmtree(tmpdir)


if __name__ == "__main__":
    main()
