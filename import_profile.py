"""Import a Word or text profile into PineAcam over SSH."""

import argparse
import base64
import json
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile


WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAX_XML_BYTES = 8_000_000
MAX_CHARS = 12_000
DOCUMENT_SUFFIXES = {'.docx','.txt','.md','.pdf'}


def read_pdf(path):
    if path.stat().st_size > 4*1024*1024:
        raise ValueError('PDF 超过 4 MB，请上传较小的文件。')
    here = Path(__file__).resolve().parent
    worker = here/'pdf_text.py'
    if not worker.is_file():
        worker = here/'native/pdf_text.py'
    try:
        process = subprocess.run([sys.executable,str(worker),str(path)],capture_output=True,text=True,timeout=12,check=True)
        result = json.loads(process.stdout)
    except (subprocess.SubprocessError, ValueError):
        raise ValueError('PDF 解析失败或耗时过长。请上传较短的 PDF。') from None
    if 'error' in result:
        raise ValueError(result['error'])
    return result['text']


def read_document(path):
    suffix = path.suffix.lower()
    if suffix == ".docx":
        with ZipFile(path) as document:
            part = document.getinfo("word/document.xml")
            if part.file_size > MAX_XML_BYTES:
                raise ValueError("Word 正文过大，请把背景或近况整理为一个短文档。")
            root = ElementTree.fromstring(document.read(part))
        text = "\n".join("".join(run.text or "" for run in paragraph.iter(WORD + "t"))
                         for paragraph in root.iter(WORD + "p"))
    elif suffix in {".txt", ".md"}:
        if path.stat().st_size > MAX_XML_BYTES:
            raise ValueError("文件过大，请导入一份短文档。")
        raw = path.read_bytes()
        encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        text = raw.decode(encoding)
    elif suffix == '.pdf':
        text = read_pdf(path)
    else:
        raise ValueError("请使用 .docx、.pdf、.txt 或 .md 文件。")
    text = text.strip()
    if not text:
        raise ValueError("文档中没有可导入的正文。")
    if len(text) > MAX_CHARS:
        raise ValueError(f"正文超过 {MAX_CHARS:,} 字符，请先缩短。")
    return text


def make_program(updates):
    payload = base64.b64encode(json.dumps(updates, ensure_ascii=False).encode()).decode("ascii")
    source = Path(__file__).with_name("board_profile.py").read_text(encoding="utf-8")
    return f"{source}\napply_payload({payload!r})\n".encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description="将 LifePanel 背景和近况导入松果 CAM 的实时对话。")
    parser.add_argument("background", nargs="?", type=Path, help="背景文档")
    parser.add_argument("--recent", type=Path, help="近况文档，可单独更新")
    parser.add_argument("--mode", choices=("audio", "video"), help="纯语音或语音加实时画面")
    parser.add_argument("--clear", action="store_true", help="清除已导入的背景和近况")
    parser.add_argument("--board", default="10.186.182.1", help="板子的 SSH 地址")
    parser.add_argument("--ssh", default="ssh", help="OpenSSH 可执行文件路径")
    args = parser.parse_args()
    if not (args.background or args.recent or args.mode or args.clear):
        parser.error("请选择要导入的文档，或指定 --mode / --clear。")
    if args.clear and (args.background or args.recent):
        parser.error("--clear 请与导入分开运行。")
    updates = {"clear": args.clear}
    if args.mode:
        updates["mode"] = "omni" if args.mode == "video" else "audio"
    try:
        for field in ("background", "recent"):
            path = getattr(args, field)
            if path:
                updates[field] = read_document(path)
        return subprocess.run(
            [args.ssh, "-T", "-o", "ConnectTimeout=8", "-o", "StrictHostKeyChecking=accept-new",
             "-l", "root", "--", args.board, "python3", "-"],
            input=make_program(updates), check=False,
        ).returncode
    except (OSError, ValueError, ElementTree.ParseError, BadZipFile, KeyError) as error:
        print(f"导入失败：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
