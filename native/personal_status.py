"""The latest status supplied by the person using LifePanel."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from explore import STATE

STATUS = STATE / 'personal-status.json'
IDENTITY = STATE / 'identity.json'
IDENTITY_FIELDS = {'name':24,'profession':36,'city':30,'interests':90,'focus':100,'preference':100}


def load_status(path=None):
    try:
        value = json.loads((path or STATUS).read_text(encoding='utf-8'))
        return value if isinstance(value,dict) and isinstance(value.get('text'),str) else {}
    except (OSError,ValueError):
        return {}


def save_status(text, source='本人填写', path=None):
    if not isinstance(text,str) or not 1 <= len(text.strip()) <= 120:
        raise ValueError('请填写 1 至 120 字的当前状态。')
    text = ' '.join(text.split())
    text.encode('utf-8')
    path = path or STATUS
    now = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='minutes')
    data = {'text':text,'source':source,'updated_at':now}
    return save_value(path,data)


def save_value(path, data):
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as file:
        temporary = Path(file.name)
        json.dump(data,file,ensure_ascii=False)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return data


def load_identity(path=None):
    try:
        value=json.loads((path or IDENTITY).read_text(encoding='utf-8'))
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):
        return {}


def normalize_identity(data):
    if not isinstance(data,dict):
        raise ValueError('档案格式无效。')
    fields={}
    for key,limit in IDENTITY_FIELDS.items():
        value=data.get(key,'')
        if not isinstance(value,str) or len(value.strip())>limit:
            raise ValueError('基础信息太长，请缩短后保存。')
        if value.strip():
            clean=' '.join(value.split())
            clean.encode('utf-8')
            fields[key]=clean
    age=data.get('age')
    if age not in (None,''):
        if type(age) is not int or not 0<=age<=125:
            raise ValueError('年龄请填 0 至 125 的整数。')
        fields['age']=age
    return fields


def save_identity(data, path=None):
    return save_value(path or IDENTITY,normalize_identity(data))
