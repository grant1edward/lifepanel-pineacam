"""Offer the device's authorized MiniCPM-O5 text turns to a local OpenClaw provider."""

import argparse
import asyncio
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
from time import time
from urllib.parse import urlencode
from uuid import uuid4


def text_messages(sources):
    messages=[]
    if not isinstance(sources,list) or len(sources)>24:
        raise ValueError('Invalid message list')
    for message in sources:
        if message.get('role') not in ('system','user','assistant'):
            continue
        content=message.get('content','')
        if isinstance(content,list):
            content='\n'.join(item['text'] for item in content if item.get('type')=='text' and isinstance(item.get('text'),str))
        if isinstance(content,str) and content.strip():
            messages.append({'role':message['role'],'content':content[:24000]})
    if not any(message['role']=='user' for message in messages):
        raise ValueError('A user message is required')
    return messages


async def reply(messages):
    from explore import load_config
    from playout import HOST, MAX_PENDING, MODEL, ROUTE, decode_event, upstream_headers, websockets

    key=load_config()['foreground'].get('apiKey') or ''
    route=ROUTE+'?'+urlencode({'model':MODEL,'mode':'chat'})
    async with asyncio.timeout(24):
        headers=await asyncio.to_thread(upstream_headers,route,key)
        async with websockets.connect('wss://'+HOST+route,additional_headers=headers,open_timeout=6,max_size=MAX_PENDING) as socket:
            chunks=[]
            async for raw in socket:
                event=decode_event(raw)
                kind=event.get('type')
                if kind=='session.queue_done':
                    await socket.send('{"type":"session.init","payload":{}}')
                elif kind=='session.created':
                    args={'messages':messages,'streaming':True,'enable_thinking':False,
                          'tts':{'enabled':False},'generation':{'max_new_tokens':260}}
                    await socket.send(json.dumps({'type':'input.append','input':args},ensure_ascii=False))
                elif kind=='response.output.delta' and event.get('kind')=='text':
                    chunks.append(event.get('text',''))
                elif kind=='response.done':
                    answer=(event.get('text') or ''.join(chunks)).strip()
                    for marker in ('<|im_end|>','<|endoftext|>','<|eot_id|>'):
                        answer=answer.removesuffix(marker).rstrip()
                    if answer:
                        return answer
                    break
                elif kind in ('error','session.closed'):
                    break
    raise OSError('MAP did not return text')


class ProviderHandler(BaseHTTPRequestHandler):
    def log_message(self,*_args):
        pass

    def send_content(self,status,body,mime='application/json'):
        self.send_response(status)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Content-Type',mime)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path!='/v1/chat/completions':
            self.send_error(404)
            return
        authorization=self.headers.get('Authorization','')
        if not authorization.isascii() or not compare_digest(authorization,'Bearer '+self.server.token):
            self.send_error(403)
            return
        try:
            self.request.settimeout(5)
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=120_000:
                raise ValueError('Invalid input length')
            args=json.loads(self.rfile.read(size))
            if not isinstance(args,dict) or args.get('model')!='minicpm-o5-text':
                raise ValueError('Invalid model')
            messages=text_messages(args.get('messages'))
        except (ValueError,TypeError,AttributeError,OSError):
            self.send_content(400,b'{"error":{"message":"Invalid voice-provider request"}}')
            return
        try:
            answer=asyncio.run(reply(messages))
        except Exception as error:
            print('MAP service error:',type(error).__name__,flush=True)
            self.send_content(502,b'{"error":{"message":"Device MAP inference is unavailable"}}')
            return
        base={'id':'oc-'+uuid4().hex,'created':int(time()),'model':'minicpm-o5-text'}
        if args.get('stream') is True:
            start={**base,'object':'chat.completion.chunk','choices':[{'index':0,'delta':{'role':'assistant','content':answer},'finish_reason':None}]}
            stop={**start,'choices':[{'index':0,'delta':{},'finish_reason':'stop'}]}
            payload=''.join('data: '+json.dumps(event,ensure_ascii=False)+'\n\n' for event in (start,stop))+'data: [DONE]\n\n'
            self.send_content(200,payload.encode(),'text/event-stream')
        else:
            answer={**base,'object':'chat.completion','choices':[{'index':0,'message':{'role':'assistant','content':answer},'finish_reason':'stop'}]}
            self.send_content(200,json.dumps(answer,ensure_ascii=False).encode())


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--native',type=Path,default=Path('/maixapp/apps/lifepanel_cam'))
    parser.add_argument('--token-file',type=Path,required=True)
    parser.add_argument('--port',type=int,default=18792)
    args=parser.parse_args()
    sys.path.insert(0,str(args.native))
    token=args.token_file.read_text(encoding='ascii').strip()
    if len(token)<24:
        parser.error('Provider token is too short')
    with ThreadingHTTPServer(('127.0.0.1',args.port),ProviderHandler) as server:
        server.token=token
        print('LifePanel MAP adapter ready.',flush=True)
        server.serve_forever()


if __name__=='__main__':
    main()
