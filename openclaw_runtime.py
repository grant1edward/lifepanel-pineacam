"""Run a dedicated OpenClaw Gateway and LifePanel bridge with demo family roles."""

import argparse
from contextlib import suppress
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from secrets import token_urlsafe
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlsplit

from family_bridge import FamilyBridge, Handler

AGENTS={
    'lifepanel-personal':'你是 LifePanel 的个人 Agent 小龙虾。用自然简短的中文。涉及转达家人的问题时原样转达。',
    'lifepanel-mom':'你是家庭场景中的妈妈 Agent。示例近况：现在在家整理阳台的花盆，晚点去买菜。周六下午三点以后可以视频。只依据这些示例资料。',
    'lifepanel-dad':'你是家庭场景中的爸爸 Agent。示例近况：现在在小区里散步，晚点回家做饭。周六上午有空，下午约了人打球。只依据这些示例资料。',
}
DEFAULT_AGENT=next(iter(AGENTS))


def launch(args,provider_token,device_token):
    with TemporaryDirectory(prefix='lifepanel-openclaw-') as folder:
        root=Path(folder)
        config_path=root/'openclaw.json'
        token=token_urlsafe(32)
        agents=[]
        for name,instruction in AGENTS.items():
            workspace=root/name
            workspace.mkdir()
            (workspace/'AGENTS.md').write_text(instruction+'\n',encoding='utf-8')
            agents.append({'id':name,'workspace':str(workspace),**({'default':True} if name==DEFAULT_AGENT else {})})
        profile={
            'gateway':{'mode':'local','port':args.gateway_port,'bind':'loopback','auth':{'mode':'token','token':token},
                       'http':{'endpoints':{'chatCompletions':{'enabled':True}}}},
            'models':{'mode':'merge','providers':{'lifepanel-map':{'baseUrl':args.provider_url,'api':'openai-completions',
                        'apiKey':provider_token,'models':[{'id':args.model,'name':args.model,'contextWindow':32768,'maxTokens':512}]}}},
            'agents':{'defaults':{'model':{'primary':'lifepanel-map/'+args.model},'skipBootstrap':True},'list':agents},
            'tools':{'profile':'minimal','deny':['session_status']},'update':{'checkOnStart':False},
        }
        config_path.write_text(json.dumps(profile,ensure_ascii=False),encoding='utf-8')
        env={**os.environ,'OPENCLAW_STATE_DIR':str(root/'state'),'OPENCLAW_CONFIG_PATH':str(config_path)}
        bridge=FamilyBridge({'gateway':f'http://127.0.0.1:{args.gateway_port}','gateway_token':token,
                            'owner_agent':DEFAULT_AGENT,'agents':{'mom':'lifepanel-mom','dad':'lifepanel-dad'},
                            'personal_enabled':True})
        with (root/'gateway.log').open('w+',encoding='utf-8') as log:
            process=subprocess.Popen([args.node,str(args.cli),'gateway','run','--port',str(args.gateway_port)],
                    env=env,stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                deadline=monotonic()+80
                health=None
                while monotonic()<deadline and process.poll() is None:
                    with suppress(OSError,ValueError):
                        health=bridge.health()
                        if health.get('personal') and set(health.get('agents',()))=={'mom','dad'}:
                            break
                    sleep(.45)
                else:
                    raise RuntimeError('OpenClaw Gateway did not report the three configured agents.')
                with ThreadingHTTPServer(('127.0.0.1',args.bridge_port),Handler) as server:
                    server.token=device_token
                    server.bridge=bridge
                    print('OpenClaw Gateway verified: personal, mom, dad. LifePanel bridge ready.',flush=True)
                    server.serve_forever()
            except RuntimeError:
                log.seek(0)
                print(log.read()[-5000:].replace(token,'[redacted]').replace(provider_token,'[redacted]'),flush=True)
                raise
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--node',default='node')
    parser.add_argument('--cli',type=Path,required=True,help='Path to the installed OpenClaw entry point')
    parser.add_argument('--provider-url',required=True)
    parser.add_argument('--model',required=True)
    parser.add_argument('--provider-token-file',type=Path,required=True)
    parser.add_argument('--device-token-file',type=Path,required=True)
    parser.add_argument('--gateway-port',type=int,default=18789)
    parser.add_argument('--bridge-port',type=int,default=18791)
    args=parser.parse_args()
    provider=urlsplit(args.provider_url)
    if provider.scheme!='https' and (provider.scheme!='http' or provider.hostname!='127.0.0.1'):
        parser.error('Provider must use HTTPS or loopback HTTP.')
    if provider.username or provider.password or provider.query or provider.fragment:
        parser.error('Set a provider URL without embedded credentials.')
    provider_token=args.provider_token_file.read_text(encoding='ascii').strip()
    device_token=args.device_token_file.read_text(encoding='ascii').strip()
    if not args.cli.is_file() or not provider_token or len(device_token)<24:
        parser.error('Check the OpenClaw entry point and token files.')
    launch(args,provider_token,device_token)


if __name__=='__main__':
    main()
