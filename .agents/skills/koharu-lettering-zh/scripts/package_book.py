"""Build or check an offline, image-only reading ZIP from an approved zh-cn export."""
import argparse
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import tempfile
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED

from PIL import Image
from book_check import pages
from review import data_block


def package_name(title):
    title = title.strip().removesuffix("[中国翻訳]").strip()
    if (not title or "[中国翻訳]" in title or title.lower().endswith((".", ".zip"))
            or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in title)):
        raise ValueError("请给出可作文件名的日文原题，不含路径或扩展名。")
    return title + "[中国翻訳].zip"


def file_digest(path):
    """Avoid holding an entire anthology or a large scan in memory."""
    digest = sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def plain_file(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"需要本地常规文件 {path}")


def inventory(root, expected, *, first=1):
    folder = root / "zh-cn"
    if not 1 <= expected <= 999:
        raise ValueError("三位页码适用于 1 至 999 页。更多页请先明确分卷或位数。")
    if not folder.is_dir() or folder.is_symlink() or getattr(folder, "is_junction", lambda: False)():
        raise ValueError(f"缺少实际阅读图目录 {folder}")
    if first not in (0, 1):
        raise ValueError("起始页号应为 0 或 1。")
    names = [f"{i:03d}.jpg" for i in range(first, first + expected)]
    present = {f.name for f in folder.iterdir()}
    missing, extra = set(names) - present, present - set(names)
    if missing or extra:
        raise ValueError(f"zh-cn 与预定页数不符。缺少 {sorted(missing)[:8]}，多出 {sorted(extra)[:8]}")
    result = [folder / n for n in names]
    for file in result:
        plain_file(file)
    return result


def inspect_pages(files, snapshot=None, reader=None):
    """Bind the source export to page dimensions and, when supplied, the actual reviewed pair."""
    project = pages(snapshot) if snapshot else None
    proof = data_block(reader, "kr-config")["pages"] if reader else None
    if reader:
        artwork = reader.parent / "工程" / "原稿"
        if not artwork.exists():
            artwork = reader.parent / "工程" / "原图"
        if (not artwork.is_dir() or artwork.is_symlink()
                or getattr(artwork, "is_junction", lambda: False)()):
            raise ValueError("找不到读本的本地原稿目录，检查 工程/原稿 或 工程/原图。")
    if any(data is not None and len(data) != len(files) for data in (project, proof)):
        raise ValueError("工程、读本和预计页数不一致。")
    hashes = []
    for i, file in enumerate(files):
        raw = file.read_bytes()
        digest = sha256(raw).hexdigest()
        with Image.open(BytesIO(raw)) as image:
            if image.format != "JPEG":
                raise ValueError(f"{file.name} 并非 JPEG。请从定稿重新导出，勿改后缀。")
            image.load()
            size = image.size
        if project is not None:
            s = project[i]["size"]
            if size != (s["width"], s["height"]):
                raise ValueError(f"{file.name} 尺寸与工程不符。")
        if proof is not None:
            p = proof[i]
            if (p["page"] != i + 1 or p["final"] != file.name or tuple(p["size"]) != size
                    or (project is not None and project[i]["id"] != p["pageId"])):
                raise ValueError(f"{file.name} 与对照页的页码、图名、尺寸或页 ID 不符。")
            name = p["source"]
            if not name or any(c in name for c in "/\\:") or Path(name).name != name:
                raise ValueError("读本中的原稿名必须是本地文件名。")
            source = artwork / name
            plain_file(source)
            pair = sha256((file_digest(source) + digest).encode("ascii")).hexdigest()
            if p["imageId"] != pair:
                raise ValueError(f"{file.name} 原稿或成图与对照页稿次不一致。")
        hashes.append(digest)
    return hashes


def verify(archive, files, hashes):
    """Check archive structure, CRC and the bytes inside and outside the ZIP."""
    plain_file(archive)
    names = ["zh-cn/" + f.name for f in files]
    with ZipFile(archive) as z:
        if z.namelist() != ["zh-cn/"] + names or z.comment:
            raise ValueError("要求首项为 zh-cn/，其后只收录按序的阅读图。")
        directory = z.infolist()[0]
        if (directory.file_size or directory.flag_bits & 1 or directory.compress_type != ZIP_STORED
                or z.read(directory) != b""):
            raise ValueError("zh-cn/ 必须是空目录项。")
        for key, path, digest in zip(names, files, hashes):
            plain_file(path)
            entry = z.getinfo(key)
            if (entry.compress_type != ZIP_DEFLATED or entry.flag_bits & 1
                    or entry.file_size != path.stat().st_size):
                raise ValueError(f"{key} 应使用无密码的 Deflate 压缩，且字节数须与原文件一致。")
            # Reading to the end verifies the member CRC.
            data = z.read(entry)
            if sha256(data).hexdigest() != digest or data != path.read_bytes():
                raise ValueError(f"{key} 内容有变化，请核对导出版本。")


def package(root, title, expected, snapshot=None, reader=None, verify_only=False, *, first=1):
    root = Path(root).resolve(strict=True)
    destination = root / package_name(title)
    files = inventory(root, expected, first=first)
    hashes = inspect_pages(files, snapshot, reader)
    if verify_only or destination.exists() or destination.is_symlink():
        # An unrelated or outdated package must never be silently replaced.
        verify(destination, files, hashes)
        return destination, False
    with tempfile.TemporaryDirectory(prefix=".pack-", dir=root) as tmp:
        working = Path(tmp) / destination.name
        with ZipFile(working, "x", compression=ZIP_DEFLATED, compresslevel=6) as z:
            z.write(root / "zh-cn", "zh-cn/", compress_type=ZIP_STORED)
            for f in files:
                z.write(f, "zh-cn/" + f.name)
        verify(working, files, hashes)
        if inventory(root, expected, first=first) != files:
            raise ValueError("打包过程中目录改变。")
        if os.name == "nt":
            working.rename(destination)  # Windows refuses to overwrite an existing file.
        else:
            os.link(working, destination)  # Atomic and exclusive on the same volume.
    verify(destination, files, hashes)
    return destination, True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path, help="含 zh-cn 的作品目录")
    parser.add_argument("--title", required=True, help="核对过的原题，如 彩葉！えっちしよ！")
    parser.add_argument("--expected", type=int, required=True, help="从原稿和交付范围核定的页数")
    parser.add_argument("--snapshot", type=Path, help="按页序的 Koharu 成稿印字.json")
    parser.add_argument("--reader", type=Path, help="本版对照页，从同级 工程/原稿 或 工程/原图 核验稿次")
    parser.add_argument("--verify-only", action="store_true", help="只读核对实际交付位置")
    parser.add_argument("--first", type=int, choices=(0, 1), default=1, help="合稿从 000 开始，旧版和分稿从 001 开始")
    args = parser.parse_args()
    try:
        file, created = package(args.root, args.title, args.expected, args.snapshot, args.reader, args.verify_only, first=args.first)
    except (OSError, BadZipFile, ValueError, TypeError, KeyError, RuntimeError) as exc:
        parser.error(str(exc))
    print("已生成并复核" if created else "已复核现有包", file)
    print(f"zh-cn/{args.first:03d}.jpg 至 {args.first + args.expected - 1:03d}.jpg，共 {args.expected} 页，{file.stat().st_size} 字节。")
    print("SHA-256", file_digest(file))


if __name__ == "__main__":
    main()
