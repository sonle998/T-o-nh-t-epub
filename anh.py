#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Extract images from an EPUB into a folder, preserving reading order if possible.

Usage:
  python extract_epub_images.py /path/to/book.epub -o out_images
Options:
  --keep-names       : giữ nguyên tên gốc (mặc định đặt tên 0001.jpg, 0002.png,...)
  --raw              : bỏ qua spine, trích TẤT CẢ ảnh theo tên file (natural sort)
  --prefix PREFIX    : tiền tố cho tên file xuất (mặc định rỗng)
  --start N          : số bắt đầu đánh số trang (mặc định 1)

Ghi chú:
- Script cố gắng lấy ảnh theo thứ tự spine: duyệt các trang xhtml trong spine,
  lấy <img src="..."> và ảnh SVG nếu có, khử trùng lặp.
- Nếu EPUB có "cover-image" trong OPF, ảnh bìa sẽ được thêm vào đầu (nếu chưa có).
- Fallback: nếu không thu được danh sách theo spine, script xuất toàn bộ ảnh trong zip.
"""

import argparse
import os
import re
import posixpath
import zipfile
import xml.etree.ElementTree as ET
from typing import List, Dict, Tuple

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".tif", ".tiff"}
IMAGE_MIMES_PREFIX = ("image/",)

def natural_key(s: str):
    """Key để sort tự nhiên: tách số để so sánh 1,2,10 đúng thứ tự."""
    return [int(t) if t.isdigit() else t.lower() for t in re.findall(r"\d+|\D+", s)]

def read_text(zf: zipfile.ZipFile, member: str) -> str:
    with zf.open(member) as f:
        return f.read().decode("utf-8", errors="replace")

def find_rootfile_path(zf: zipfile.ZipFile) -> str:
    container_path = "META-INF/container.xml"
    data = read_text(zf, container_path)
    root = ET.fromstring(data)
    # namespace-agnostic
    for el in root.iter():
        if el.tag.endswith("rootfile"):
            full_path = el.attrib.get("full-path")
            if full_path:
                return full_path
    raise RuntimeError("Không tìm được rootfile (OPF) trong container.xml")

def parse_opf(zf: zipfile.ZipFile, opf_path: str) -> Tuple[Dict[str,str], Dict[str,str], List[str], Dict[str,str]]:
    """
    Trả:
      id_to_href, href_to_mime, spine_ids (idref theo thứ tự),
      special (vd: {'cover_href': '...'})
    """
    opf_xml = read_text(zf, opf_path)
    root = ET.fromstring(opf_xml)
    # Base dir để resolve đường dẫn tương đối trong OPF
    opf_base = posixpath.dirname(opf_path)
    id_to_href = {}
    href_to_mime = {}
    item_by_id = {}

    for item in root.iter():
        tag = item.tag.split("}")[-1]
        if tag == "item":
            iid = item.attrib.get("id", "")
            href = item.attrib.get("href", "")
            mt = item.attrib.get("media-type", "")
            if href:
                full = posixpath.normpath(posixpath.join(opf_base, href))
                id_to_href[iid] = full
                item_by_id[iid] = full
                if mt:
                    href_to_mime[full] = mt

    spine_ids = []
    for it in root.iter():
        if it.tag.split("}")[-1] == "itemref":
            idref = it.attrib.get("idref")
            linear = it.attrib.get("linear", "yes").lower()
            if idref and linear != "no":
                spine_ids.append(idref)

    special = {}
    # Cover cách 1: item properties="cover-image"
    for item in root.iter():
        if item.tag.split("}")[-1] == "item":
            props = item.attrib.get("properties", "")
            if "cover-image" in props:
                href = item.attrib.get("href", "")
                if href:
                    special["cover_href"] = posixpath.normpath(posixpath.join(opf_base, href))
                    break

    # Cover cách 2: <meta name="cover" content="cover-id">
    if "cover_href" not in special:
        for m in root.iter():
            if m.tag.split("}")[-1] == "meta" and m.attrib.get("name") == "cover":
                cover_id = m.attrib.get("content", "")
                if cover_id and cover_id in id_to_href:
                    special["cover_href"] = id_to_href[cover_id]
                break

    return id_to_href, href_to_mime, spine_ids, special

def is_image_name(name: str) -> bool:
    return posixpath.splitext(name)[1].lower() in IMAGE_EXTS

def is_image_mime(mt: str) -> bool:
    return any(mt.startswith(pfx) for pfx in IMAGE_MIMES_PREFIX)

def iter_images_in_xhtml(xhtml_bytes: bytes, base_dir: str) -> List[str]:
    """
    Tìm ảnh trong một trang xhtml theo thứ tự xuất hiện.
    Hỗ trợ <img src="..."> và <image xlink:href="..."> (SVG nhúng).
    """
    paths = []
    try:
        root = ET.fromstring(xhtml_bytes)
    except ET.ParseError:
        # cố gắng "sửa" header xml bị lỗi nhẹ
        txt = xhtml_bytes.decode("utf-8", errors="replace")
        # loại bỏ DOCTYPE nếu có thể gây lỗi
        txt = re.sub(r"<!DOCTYPE[^>]*>", "", txt, flags=re.IGNORECASE)
        root = ET.fromstring(txt.encode("utf-8"))

    for el in root.iter():
        tag = el.tag.split("}")[-1].lower()
        if tag == "img":
            src = el.attrib.get("src")
            if src and not src.startswith("data:"):
                full = posixpath.normpath(posixpath.join(base_dir, src))
                paths.append(full)
        elif tag == "image":  # SVG <image xlink:href="...">
            # xlink trong nhiều namespace; quét tất cả attr kết thúc bằng 'href'
            href = None
            for k, v in el.attrib.items():
                if k.lower().endswith("href"):
                    href = v
                    break
            if href and not href.startswith("data:"):
                full = posixpath.normpath(posixpath.join(base_dir, href))
                paths.append(full)
    return paths

def collect_images_by_spine(zf: zipfile.ZipFile, opf_path: str) -> List[str]:
    id_to_href, href_to_mime, spine_ids, special = parse_opf(zf, opf_path)
    ordered = []
    seen = set()

    # thêm cover trước nếu có và tồn tại trong zip
    cover = special.get("cover_href")
    if cover and cover in zf.namelist() and cover not in seen:
        ordered.append(cover)
        seen.add(cover)

    # duyệt từng mục spine -> mở xhtml -> lấy ảnh bên trong
    for iid in spine_ids:
        href = id_to_href.get(iid)
        if not href or href not in zf.namelist():
            continue
        base_dir = posixpath.dirname(href)
        with zf.open(href) as f:
            imgs = iter_images_in_xhtml(f.read(), base_dir)
        for p in imgs:
            if p in zf.namelist() and p not in seen:
                # đảm bảo là ảnh (bằng mime hoặc đuôi)
                mt = href_to_mime.get(p, "")
                if is_image_name(p) or is_image_mime(mt):
                    ordered.append(p)
                    seen.add(p)

    return ordered

def collect_all_images(zf: zipfile.ZipFile) -> List[str]:
    names = [n for n in zf.namelist() if is_image_name(n)]
    names.sort(key=natural_key)
    return names

def save_images(zf: zipfile.ZipFile, paths: List[str], out_dir: str,
                keep_names: bool = False, prefix: str = "", start_index: int = 1) -> None:
    os.makedirs(out_dir, exist_ok=True)
    mapping_lines = ["index,saved_name,internal_path"]

    digits = max(4, len(str(start_index + len(paths) - 1)))
    idx = start_index
    for p in paths:
        ext = os.path.splitext(p)[1]
        if not ext:
            ext = ".jpg"
        if keep_names:
            safe_name = p.replace("/", "_")
        else:
            safe_name = f"{prefix}{str(idx).zfill(digits)}{ext.lower()}"
        out_path = os.path.join(out_dir, safe_name)
        with zf.open(p) as fsrc, open(out_path, "wb") as fdst:
            fdst.write(fsrc.read())
        mapping_lines.append(f"{idx},{safe_name},{p}")
        idx += 1

    # lưu bảng ánh xạ
    with open(os.path.join(out_dir, "_image_map.csv"), "w", encoding="utf-8") as f:
        f.write("\n".join(mapping_lines))

def process_single_epub(epub_path: str, out_dir: str, keep_names: bool,
                        raw_mode: bool, prefix: str, start_index: int) -> int:
    with zipfile.ZipFile(epub_path, "r") as zf:
        try:
            opf_path = find_rootfile_path(zf)
        except Exception:
            opf_path = None

        if not raw_mode and opf_path:
            ordered = collect_images_by_spine(zf, opf_path)
        else:
            ordered = []

        if not ordered:
            # fallback: lấy toàn bộ ảnh
            ordered = collect_all_images(zf)
            if not ordered:
                raise RuntimeError("Không tìm thấy ảnh nào trong EPUB.")

        save_images(zf, ordered, out_dir, keep_names=keep_names,
                    prefix=prefix, start_index=start_index)
    return len(ordered)

def collect_epubs_from_dir(folder: str) -> List[str]:
    epubs = []
    for name in os.listdir(folder):
        full = os.path.join(folder, name)
        if os.path.isfile(full) and name.lower().endswith(".epub"):
            epubs.append(full)
    epubs.sort(key=lambda p: natural_key(os.path.basename(p)))
    return epubs

def main():
    ap = argparse.ArgumentParser(description="Extract images from an EPUB.")
    ap.add_argument("epub", help="Đường dẫn file .epub hoặc thư mục chứa các file .epub")
    ap.add_argument("-o", "--out", required=True, help="Thư mục xuất ảnh")
    ap.add_argument("--keep-names", action="store_true", help="Giữ tên gốc của ảnh trong EPUB")
    ap.add_argument("--raw", action="store_true", help="Bỏ qua spine, trích TẤT CẢ ảnh theo tên file")
    ap.add_argument("--prefix", default="", help="Tiền tố đặt trước tên file khi không --keep-names")
    ap.add_argument("--start", type=int, default=1, help="Số bắt đầu đánh số ảnh (mặc định 1)")
    args = ap.parse_args()

    if os.path.isdir(args.epub):
        epub_files = collect_epubs_from_dir(args.epub)
        if not epub_files:
            raise SystemExit("Không tìm thấy file .epub nào trong thư mục đầu vào.")

        os.makedirs(args.out, exist_ok=True)
        total = 0
        for epub_file in epub_files:
            book_name = os.path.splitext(os.path.basename(epub_file))[0]
            out_dir = os.path.join(args.out, book_name)
            count = process_single_epub(
                epub_path=epub_file,
                out_dir=out_dir,
                keep_names=args.keep_names,
                raw_mode=args.raw,
                prefix=args.prefix,
                start_index=args.start,
            )
            total += count
            print(f"[{book_name}] Đã xuất {count} ảnh vào: {out_dir}")

        print(f"Hoàn tất {len(epub_files)} file EPUB. Tổng số ảnh: {total}")
    else:
        count = process_single_epub(
            epub_path=args.epub,
            out_dir=args.out,
            keep_names=args.keep_names,
            raw_mode=args.raw,
            prefix=args.prefix,
            start_index=args.start,
        )
        print(f"Đã xuất {count} ảnh vào: {args.out}")

    print("Bảng ánh xạ: _image_map.csv")

if __name__ == "__main__":
    main()
