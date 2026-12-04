"""Extract text PDFs in a short-lived, resource-bounded process."""

import json
from pathlib import Path
import sys


def extract(path):
    if sys.platform.startswith('linux'):
        import resource

        resource.setrlimit(resource.RLIMIT_AS,(160*1024**2,160*1024**2))
        resource.setrlimit(resource.RLIMIT_CPU,(8,8))

    vendor = Path(__file__).with_name('vendor')
    sys.path[:0] = [str(item) for item in vendor.glob('pypdf-*.whl')]
    from pypdf import PdfReader

    with path.open('rb') as document:
        reader = PdfReader(document)
        if reader.is_encrypted:
            return {'error':'此 PDF 有密码保护，请先导出可读取的版本。'}
        if len(reader.pages) > 80:
            return {'error':'此 PDF 超过 80 页，请选取与背景有关的部分。'}
        pages = []
        chars = 0
        for page in reader.pages:
            text = (page.extract_text() or '').strip()
            if text:
                pages.append(text)
                chars += len(text)+1
                if chars > 12001:
                    return {'error':'PDF 正文超过 12,000 字符，请选取与背景有关的部分。'}
        if not pages:
            return {'error':'PDF 没有可提取的文字。扫描件请先做文字识别，再上传。'}
        return {'text':'\n'.join(pages)}


try:
    result = extract(Path(sys.argv[1]))
except Exception:
    result = {'error':'暂时无法读取这份 PDF，请检查文件是否完整。'}
print(json.dumps(result))
