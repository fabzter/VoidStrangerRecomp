#!/usr/bin/env python3
"""Icon/splash asset synthesis for platform options.

All assets derive at build time from the user's own donor copy (original/) —
nothing extracted is committed to the repo. Sources:

- icons: RT_GROUP_ICON/RT_ICON resources inside original/VoidStranger.exe
  (pure-python PE resource walk; PNG-in-resource entries used directly,
  DIB entries converted via PIL after height-fixup)
- splash: original/splash.png verbatim
- windows installer assets: fully synthetic (valid minimal BMPs, license text,
  minimal .nsi) so the macro cross-reference lint has zero exceptions

Fallbacks: if extraction fails (missing donor, unexpected format), a neutral
generated placeholder is written instead and the fact is logged — generation
never hard-fails on assets, matching the compiler's own fallback posture but
explicit rather than silent (audit G4).
"""

import io
import os
import struct

from PIL import Image

RT_ICON = 3
RT_GROUP_ICON = 14


# ---------------------------------------------------------------- PE parsing

def _pe_sections(data):
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe_off:pe_off + 4] != b"PE\x00\x00":
        raise ValueError("not a PE file")
    num_sections = struct.unpack_from("<H", data, pe_off + 6)[0]
    opt_size = struct.unpack_from("<H", data, pe_off + 20)[0]
    opt_off = pe_off + 24
    magic = struct.unpack_from("<H", data, opt_off)[0]
    # data directories: PE32 offsets differ from PE32+
    if magic == 0x10B:
        rsrc_rva, _ = struct.unpack_from("<II", data, opt_off + 96 + 2 * 8)
    elif magic == 0x20B:
        rsrc_rva, _ = struct.unpack_from("<II", data, opt_off + 112 + 2 * 8)
    else:
        raise ValueError(f"unknown PE optional magic {magic:#x}")
    sec_off = opt_off + opt_size
    sections = []
    for i in range(num_sections):
        base = sec_off + i * 40
        name = data[base:base + 8].rstrip(b"\x00").decode("ascii", "replace")
        vsize, vaddr, rawsize, rawoff = struct.unpack_from("<IIII", data, base + 8)
        sections.append((name, vaddr, vsize, rawoff, rawsize))
    return rsrc_rva, sections


def _rva_to_off(rva, sections):
    for _name, vaddr, vsize, rawoff, rawsize in sections:
        size = max(vsize, rawsize)
        if vaddr <= rva < vaddr + size:
            return rawoff + (rva - vaddr)
    raise ValueError(f"rva {rva:#x} not in any section")


def _walk_resource_dir(data, sections, rsrc_rva):
    """Yield (type_id, name_id, lang_id, data_rva, size) for every leaf."""
    base = _rva_to_off(rsrc_rva, sections)

    def entries(dir_off):
        count_named, count_id = struct.unpack_from("<HH", data, dir_off + 12)
        total = count_named + count_id
        for i in range(total):
            ent = dir_off + 16 + i * 8
            name_raw, target = struct.unpack_from("<II", data, ent)
            is_id = not (name_raw & 0x80000000)
            ident = name_raw & 0xFFFF if is_id else None
            is_dir = bool(target & 0x80000000)
            yield ident, (target & 0x7FFFFFFF), is_dir

    def level(off, ids):
        for ident, target, is_dir in entries(base + off):
            ids2 = ids + [ident]
            if is_dir:
                yield from level(target, ids2)
            else:
                data_rva, size = struct.unpack_from(
                    "<II", data, base + target)
                yield ids2, data_rva, size

    yield from level(0, [])


def extract_icons_from_exe(exe_path):
    """Extract icon images from a Windows PE. Returns {size: PIL.Image}.

    size keys are pixel widths. Empty dict on any failure — callers treat
    as fallback signal.
    """
    try:
        data = open(exe_path, "rb").read()
        rsrc_rva, sections = _pe_sections(data)
        icons, groups = {}, []
        for ids, data_rva, size in _walk_resource_dir(data, sections, rsrc_rva):
            if len(ids) < 3 or ids[0] is None:
                continue
            type_id, name_id, _lang = ids[0], ids[1], ids[2]
            off = _rva_to_off(data_rva, sections)
            blob = data[off:off + size]
            if type_id == RT_ICON:
                icons[name_id] = blob
            elif type_id == RT_GROUP_ICON:
                groups.append(blob)
        if not icons or not groups:
            return {}
        # parse first group: reserved,type,count then entries of 14 bytes
        group = groups[0]
        count = struct.unpack_from("<H", group, 4)[0]
        out = {}
        for i in range(count):
            ent = 6 + i * 14
            width, height = group[ent], group[ent + 1]
            planes, bitcount = struct.unpack_from("<HH", group, ent + 4)
            _bytes_in_res, icon_id = struct.unpack_from("<IH", group, ent + 8)
            width = width or 256
            height = height or 256
            blob = icons.get(icon_id)
            if not blob:
                continue
            img = _icon_blob_to_image(blob, width, height)
            if img is not None:
                out[width] = img
        return out
    except Exception:
        return {}


def _icon_blob_to_image(blob, width, height):
    """RT_ICON data -> PIL.Image. PNG entries pass through; DIB entries get
    BMP-wrapped (fixing the doubled-height ICO convention) for PIL."""
    if blob[:8] == b"\x89PNG\r\n\x1a\n":
        return Image.open(io.BytesIO(blob)).convert("RGBA")
    if len(blob) < 40:
        return None
    # DIB: BITMAPINFOHEADER; height field is 2x (xor+and masks) in icons
    hdr = bytearray(blob[:40])
    dib_h = struct.unpack_from("<i", hdr, 8)[0]
    struct.pack_into("<i", hdr, 8, dib_h // 2)
    body = bytes(hdr) + blob[40:]
    bf_size = 14 + len(body)
    bmp = (b"BM" + struct.pack("<IHHI", bf_size, 0, 0, 14 + 40)) + body
    try:
        img = Image.open(io.BytesIO(bmp))
        img.load()
        return img.convert("RGBA")
    except Exception:
        return None


def make_ico(images, out_path):
    """Write a multi-size ICO (PNG-compressed entries, Vista+ format)."""
    sizes = sorted(images.keys(), reverse=True)[:8]
    entries = []
    for w in sizes:
        img = images[w]
        buf = io.BytesIO()
        img.save(buf, "PNG")
        entries.append((img, buf.getvalue()))
    header = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    dirents, payload = b"", b""
    for img, png in entries:
        w = img.width if img.width < 256 else 0
        h = img.height if img.height < 256 else 0
        dirents += struct.pack(
            "<BBBBHHII", w, h, 0, 0, 1, 32, len(png), offset)
        payload += png
        offset += len(png)
    with open(out_path, "wb") as f:
        f.write(header + dirents + payload)
    return out_path


def minimal_bmp(width, height, rgb=(40, 40, 48)):
    """Smallest valid 24-bit BMP as bytes (for installer assets)."""
    row = width * 3
    pad = (4 - row % 4) % 4
    img_size = (row + pad) * height
    off = 14 + 40
    header = b"BM" + struct.pack("<IHHI", off + img_size, 0, 0, off)
    dib = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0,
                      img_size, 2835, 2835, 0, 0)
    px = bytes(rgb) * width + b"\x00" * pad
    return header + dib + px * height


def _placeholder_png(size):
    img = Image.new("RGBA", (size, size), (32, 24, 48, 255))
    return img


def _resize_cover(img, size):
    """Resize to exactly size×size (icons are square; nearest-or-lanczos by scale)."""
    if img.width == size and img.height == size:
        return img
    resample = Image.LANCZOS if size < img.width else Image.NEAREST
    return img.resize((size, size), resample)


# ------------------------------------------------------------- public entry

def synthesize(project_root, donor_dir, platforms, log=print):
    """Generate all asset files referenced by platform options macros.

    donor_dir: path to the original/ copy (exe + splash.png). Missing donor or
    extraction failure -> generated placeholders + log line, never an error.
    Returns list of written paths (relative to project_root).
    """
    written = []

    def put(rel, writer):
        path = os.path.join(project_root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        writer(path)
        written.append(rel)
        return path

    # -- icon sources
    exe = os.path.join(donor_dir, "VoidStranger.exe")
    extracted = extract_icons_from_exe(exe) if os.path.exists(exe) else {}
    if extracted:
        log(f"assets: extracted {len(extracted)} icon sizes from donor exe")
    else:
        log("assets: donor icon extraction unavailable — using placeholder")

    def icon_image(size):
        if extracted:
            # nearest larger source, else largest available upscaled
            larger = [w for w in sorted(extracted) if w >= size]
            src = extracted[larger[0] if larger else max(extracted)]
            return _resize_cover(src, size)
        return _placeholder_png(size)

    # -- splash source
    splash_src = os.path.join(donor_dir, "splash.png")
    splash_bytes = None
    if os.path.exists(splash_src):
        with open(splash_src, "rb") as f:
            splash_bytes = f.read()
    if splash_bytes is None:
        img = _placeholder_png(640)
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "PNG")
        splash_bytes = buf.getvalue()
        log("assets: donor splash.png unavailable — using placeholder")

    for platform in platforms:
        if platform == "mac":
            put("options/mac/icons/1024.png",
                lambda p: icon_image(1024).save(p, "PNG"))
            put("options/mac/splash/splash.png",
                lambda p: open(p, "wb").write(splash_bytes))
            put("options/mac/splash/installer_background.png",
                lambda p: open(p, "wb").write(splash_bytes))
        elif platform == "windows":
            ico_images = {w: icon_image(w) for w in (16, 32, 48, 64, 128, 256)}
            put("options/windows/icons/icon.ico",
                lambda p: make_ico(ico_images, p))
            put("options/windows/splash/splash.png",
                lambda p: open(p, "wb").write(splash_bytes))
            put("options/windows/installer/finished.bmp",
                lambda p: open(p, "wb").write(minimal_bmp(164, 314)))
            put("options/windows/installer/header.bmp",
                lambda p: open(p, "wb").write(minimal_bmp(150, 57)))
            put("options/windows/installer/license.txt",
                lambda p: open(p, "w").write(
                    "Void Stranger is (c) System Erasure.\n"
                    "This build is a personal recompilation for owners of a\n"
                    "legally purchased copy. Not for redistribution.\n"))
            put("options/windows/installer/nsis_script.nsi",
                lambda p: open(p, "w").write(
                    "; minimal NSIS script — GameMaker invokes makensis with\n"
                    "; its own defines; this file exists so the options macro\n"
                    "; resolves. PackageZip builds do not use it.\n"))
        elif platform == "linux":
            put("options/linux/icons/64.png",
                lambda p: icon_image(64).save(p, "PNG"))
            put("options/linux/splash/splash.png",
                lambda p: open(p, "wb").write(splash_bytes))

    return written
