"""A one-time profile editor reached by QR on the device's Wi-Fi."""

from base64 import b64encode
from hmac import compare_digest
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
import json
from pathlib import Path
from secrets import token_urlsafe
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import RLock, Thread
from time import time
from urllib.parse import parse_qs, urlencode, urlsplit
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from board_profile import apply_payload
from explore import HERE
from import_profile import DOCUMENT_SUFFIXES, read_document
from language import english_strings, translate
from personal_status import load_identity, normalize_identity, save_identity, save_status
from wake_words import load_wake_words, save_wake_words
from profile_extract import profile_suggestions

WHEEL=HERE/'vendor/qrcode-8.2-py3-none-any.whl'


def wifi_address():
    result=subprocess.run(['ip','-j','-4','address','show','dev','wlan0'],capture_output=True,text=True,check=True,timeout=2)
    for interface in json.loads(result.stdout):
        for address in interface.get('addr_info',[]):
            if address.get('scope')=='global' and ip_address(address['local']).is_private:
                return address['local']
    raise OSError('请先连接 Wi-Fi')


class ProfileTransfer:
    def __init__(self):
        self.lock=RLock()
        self.code=''
        self.expires=0
        self.complete=''
        self.pending_background=None
        self.server=None

    def start(self, host=None, port=8765):
        if self.server is None:
            self.server=ThreadingHTTPServer((host or wifi_address(),port),Handler)
            self.server.daemon_threads=True
            self.server.transfer=self
            Thread(target=self.server.serve_forever,daemon=True).start()

    def url(self):
        host,port=self.server.server_address
        return f'http://{host}:{port}/profile'

    def link(self, kind, language):
        return self.url()+'?'+urlencode({'kind':kind,'lang':language})

    def issue(self, kind, language='zh'):
        with self.lock:
            self.code=token_urlsafe(18)
            self.expires=time()+600
            self.complete=''
            self.pending_background=None
            return self.link(kind,language)+'#'+self.code

    def validate(self,code):
        if not self.code or time()>self.expires or not code.isascii() or not compare_digest(self.code,code):
            raise PermissionError('编辑码无效或已使用，请重新生成。')

    def revoke(self):
        with self.lock:
            self.code=''
            self.pending_background=None

    def read_identity(self,code):
        with self.lock:
            self.validate(code)
            return load_identity()

    def read_wake(self,code):
        with self.lock:
            self.validate(code)
            return load_wake_words()

    def save_text(self,code,kind,data):
        with self.lock:
            self.validate(code)
            if kind=='identity':
                save_identity(data)
            elif kind=='wake':
                save_wake_words(data)
            else:
                save_status(data.get('text'))
            self.code=''
            self.pending_background=None
            self.complete=kind
            return {'ok':True,'kind':kind}

    def save_file(self,code,kind,suffix,body):
        if kind not in ('background','recent') or suffix not in DOCUMENT_SUFFIXES:
            raise ValueError('请选择背景或近况，以及 PDF、Word、TXT 或 Markdown 文件。')
        with TemporaryDirectory(prefix='lifepanel-import-') as directory:
            path=Path(directory)/('document'+suffix)
            path.write_bytes(body)
            content=read_document(path)
        with self.lock:
            self.validate(code)
            if kind=='background':
                self.pending_background=content
                return {'ok':True,'kind':kind,'chars':len(content),'needs_review':True,
                        'suggested':profile_suggestions(content),'current':load_identity()}
            return self.store_document(kind,content)

    def save_background(self,code,data):
        with self.lock:
            self.validate(code)
            if self.pending_background is None:
                raise ValueError('请先选择背景文档。')
            fields=data.get('identity')
            clean=normalize_identity(fields) if fields is not None else None
            return self.store_document('background',self.pending_background,clean)

    def store_document(self,kind,content,identity=None):
        try:
            apply_payload(b64encode(json.dumps({kind:content},ensure_ascii=False).encode()).decode())
        except SystemExit as error:
            raise ValueError(str(error)) from None
        if identity is not None:
            save_identity(identity)
        self.code=''
        self.complete=kind
        self.pending_background=None
        return {'ok':True,'kind':kind,'chars':len(content)}

    def close(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server=None


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(8)
        super().setup()

    def log_message(self,*_args):
        pass

    def reply(self,status,body,content_type='application/json; charset=utf-8'):
        if status >= 400 and self.headers.get('X-UI-Language')=='en' and 'error' in body:
            original = body['error']
            message = translate(original,'en')
            if message == original:
                message = 'Could not save the changes. Check the edit code and the information you entered.'
            body = {'error':message}
        content=body if isinstance(body,bytes) else json.dumps(body,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(content)))
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        url=urlsplit(self.path)
        if url.path!='/profile':
            self.reply(404,{'error':'页面不存在'})
            return
        page=(HERE/'profile-upload.html').read_text(encoding='utf-8')
        if parse_qs(url.query).get('lang')==['en']:
            markup, script = page.split('<script>',1)
            markup = markup.replace('lang="zh-CN"','lang="en"')
            messages = english_strings()
            for source in sorted(messages, key=len, reverse=True):
                markup = markup.replace(source,escape(messages[source],quote=True))
            translations = json.dumps({key:messages[key] for key in messages if key in script},ensure_ascii=False)
            page = markup+'<script>'+script.replace('/* editor translations */ {}',translations,1)
        self.reply(200,page.encode('utf-8'),'text/html; charset=utf-8')

    def do_POST(self):
        try:
            code=self.headers.get('X-Upload','')
            transfer=self.server.transfer
            size=int(self.headers.get('Content-Length','0'))
            if self.path=='/api/profile':
                if self.headers.get_content_type()!='application/octet-stream' or not 0<size<=4*1024*1024:
                    raise ValueError('请选择 4 MB 以内的文件。')
                transfer.validate(code)
                body=self.rfile.read(size)
                if len(body)!=size:
                    raise ValueError('文件上传不完整，请重试。')
                result=transfer.save_file(code,self.headers.get('X-Profile-Kind',''),self.headers.get('X-Extension',''),body)
            elif self.path in ('/api/identity','/api/status-upload','/api/identity-read','/api/background-confirm','/api/wake-read','/api/wake'):
                if self.headers.get_content_type()!='application/json' or not 0<size<=4096:
                    raise ValueError('请求格式无效。')
                data=json.loads(self.rfile.read(size))
                if not isinstance(data,dict):
                    raise ValueError('请求格式无效。')
                if self.path=='/api/identity-read':
                    result=transfer.read_identity(code)
                elif self.path=='/api/wake-read':
                    result=transfer.read_wake(code)
                elif self.path=='/api/wake':
                    result=transfer.save_text(code,'wake',data)
                elif self.path=='/api/background-confirm':
                    result=transfer.save_background(code,data)
                else:
                    result=transfer.save_text(code,'identity' if self.path=='/api/identity' else 'status',data)
            else:
                self.reply(404,{'error':'页面不存在'})
                return
            self.reply(200,result)
        except (ValueError,UnicodeError) as error:
            self.reply(400,{'error':str(error)})
        except (BadZipFile,ParseError,KeyError):
            self.reply(400,{'error':'无法读取此文档。请检查文件格式。'})
        except PermissionError as error:
            self.reply(403,{'error':str(error)})
        except OSError:
            self.reply(503,{'error':'设备暂时无法保存，请重试。'})


def qr_image(data):
    if str(WHEEL) not in sys.path:
        sys.path.insert(0,str(WHEEL))
    import qrcode

    code=qrcode.QRCode(box_size=6,border=4)
    code.add_data(data)
    code.make(fit=True)
    return code.make_image(fill_color='black',back_color='white').convert('RGB')
