"""Extract reviewable profile suggestions from locally parsed document text."""

import re

from personal_status import IDENTITY_FIELDS

LABELS = {
    'name':'姓名|称呼|Name', 'age':'年龄|Age', 'profession':'职业|职位|岗位|Occupation',
    'city':'现居城市|现居地|所在城市|居住地|City', 'interests':'兴趣爱好|兴趣|爱好|Interests',
    'focus':'近期在忙|近期重点|当前关注|当前主线|目前在做',
    'preference':'沟通偏好|交流偏好|回答偏好|希望助手怎么回应',
}


def profile_suggestions(text):
    lines = [line.strip().lstrip('#').strip() for line in text.splitlines() if line.strip()]
    draft = {}
    for key, labels in LABELS.items():
        for line in lines:
            match = re.match(rf'^(?:[-*•]\s*)?(?:{labels})\s*[:：]\s*(.+)$',line,re.IGNORECASE)
            if not match:
                continue
            value = match.group(1).strip()
            if key == 'age':
                age = re.fullmatch(r'(\d{1,3})\s*(?:岁|years?)?[。.]?',value,re.IGNORECASE)
                if age and 0<=int(age.group(1))<=125:
                    draft[key] = int(age.group(1))
            elif len(value)<=IDENTITY_FIELDS[key]:
                draft[key] = value
            break
    if 'name' not in draft and lines:
        name = re.fullmatch(r'([\u3400-\u9fff·]{2,8})\s*(?:的)?个人(?:背景|档案|简历)',lines[0])
        if name:
            draft['name'] = name.group(1).removesuffix('的')
    if 'profession' not in draft and len(lines)>1:
        title = re.split('[，,。；]',lines[1],maxsplit=1)[0]
        if 3<=len(title)<=36 and re.search(r'创始人|负责人|工程师|教师|医生|设计师|研究员|学生|经理$',title):
            draft['profession'] = title
    if 'focus' not in draft:
        match = re.search(r'^当前主线(?:是|为)\s*([^，。\n]{2,90})',text,re.MULTILINE)
        if match:
            draft['focus'] = match.group(1).strip()
    sections = {
        'interests':('个人兴趣','兴趣与爱好','兴趣爱好'),
        'preference':('沟通与协作偏好','沟通偏好','交流偏好'),
    }
    for key, headings in sections.items():
        if key in draft:
            continue
        for index,line in enumerate(lines[:-1]):
            if line.rstrip(':：') in headings:
                example = lines[index+1].split('。',1)[0].strip()
                example = re.sub(r'^(?:运动与自然|效率优先|偏好)[:：]\s*','',example)
                if 2<=len(example)<=IDENTITY_FIELDS[key]:
                    draft[key] = example
                break
    return draft
