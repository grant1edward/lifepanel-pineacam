"""Render LifePanel for the MaixCAM2 touchscreen."""

import argparse
from functools import lru_cache
from pathlib import Path
from sqlite3 import Error as SQLiteError
from subprocess import SubprocessError
from time import monotonic, time

from PIL import Image, ImageDraw, ImageFont

from desk_pet import animated_pet
from desktop import FAMILY_NAMES, PANEL_READY, demo_group, read_desktop, request_desktop, start_family_group
from explore import HERE, MODE_EXIT, MODE_LABEL, imported_context, load_config, load_data, state_update
from life_memory import LifeMemory
from installation import finish_guide, guide_due
from personal_status import load_identity, load_status, save_status
from profile_transfer import ProfileTransfer, qr_image
from recent_context import RecentContext

WIDTH, HEIGHT = 640, 480
FONT = "/maixapp/share/font/SourceHanSansCN-Regular.otf"
INK, MUTED, BLUE = "#17324d", "#456179", "#285887"
PAPER, BG, TINT, LINE = "#fafdff", "#e7f1fa", "#d8e9f7", "#b9cde0"
AMBER = "#845838"
SCROLL_AREAS = {'dashboard':(145,420), 'profile':(145,420), 'home':(145,420)}
SWIPE_THRESHOLD = 8


@lru_cache(maxsize=5)
def guide_picture(key):
    with Image.open(HERE/'guide'/f'{key}.png') as illustration:
        return illustration.resize((246,200),Image.Resampling.LANCZOS)


class Panel:
    def __init__(self, dashboard, imported, font, note="", memory=None, first_run=False):
        self.data = dashboard
        self.imported = imported
        self.font_path = font
        self.page = "explore" if note else "tutorial" if first_run else "dashboard"
        self.memory = memory
        self.recent_context = RecentContext() if memory is not None else None
        self.history_page = self.tour_page = 0
        self.tour_return = 'dashboard'
        self.tour_first_run = first_run
        self.range = "day"
        self.metric = "heart"
        self.event_page = 0
        self.family_view = 'chat'
        self.family_count = 0
        self.family_chat_height = 0
        self.transfer = ProfileTransfer()
        self.upload_kind = 'identity'
        self.upload_return = 'dashboard'
        self.upload_note = ''
        self.qr = None
        self.pet_greeted = None
        self.addon_index = 0
        self.note = note
        self.status_note = ''
        self.action = None
        self.controls = []
        self.scroll_offsets = dict.fromkeys(SCROLL_AREAS,0)
        self.scroll_limit = 0
        self.document_targets = {}
        self.pointer = None
        self.pointer_down = False
        self.swiping = False
        self.desktop_pet_pos = (580,121)
        self.desktop_pet_hit = None
        self.desktop_pet_drag = None
        self.dismissed_caption = ''

    @lru_cache(maxsize=20)
    def font(self, size):
        return ImageFont.truetype(self.font_path, size)

    def rect(self, box, fill=PAPER, radius=12, outline=None):
        self.draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline)

    def text(self, x, y, value, size=20, fill=INK, anchor="lt"):
        self.draw.text((x, y), value, font=self.font(size), fill=fill, anchor=anchor)

    @lru_cache(maxsize=32)
    def wrap(self, value, max_width, size):
        font = self.font(size)
        estimate = max(1,int(max_width/max(1,font.getlength('田'))))
        lines = []
        for paragraph in value.splitlines():
            if not paragraph:
                lines.append('')
                continue
            start = 0
            while start < len(paragraph):
                remaining = len(paragraph)-start
                low,high = 0,min(estimate,remaining)
                step = 1
                while font.getlength(paragraph[start:start+high]) <= max_width:
                    low = high
                    if high == remaining:
                        break
                    high = min(remaining,high+step)
                    step *= 2
                while high-low > 1:
                    middle = (low+high)//2
                    if font.getlength(paragraph[start:start+middle]) <= max_width:
                        low = middle
                    else:
                        high = middle
                count = max(1,low)
                lines.append(paragraph[start:start+count].rstrip())
                start += count
                if start < len(paragraph):
                    estimate = count
        return lines

    def block(self, x, y, value, width, size=20, lines=2, fill=INK):
        wrapped = self.wrap(value, width, size)
        for i, line in enumerate(wrapped[:lines]):
            if i == lines - 1 and len(wrapped) > lines:
                line = line[:-1] + "…"
            self.text(x, y + i * (size + 7), line, size, fill)

    def button(self, box, label, action, active=False, size=20):
        self.rect(box, BLUE if active else TINT, 10)
        x0, y0, x1, y1 = box
        self.text((x0+x1)//2, (y0+y1)//2, label, size, PAPER if active else BLUE, "mm")
        self.controls.append((box, action))

    def heading(self, title, subtitle):
        self.rect((16, 12, 624, 89), TINT)
        self.text(33, 22, title, 30)
        self.text(34, 62, subtitle, 17, MUTED)

    def back_button(self, target):
        self.button((501,29,606,70),'返回上一级',('page',target),size=16)

    def scroll_to(self, position):
        offset = max(0,min(self.scroll_limit,round(position)))
        changed = offset != self.scroll_offsets[self.page]
        self.scroll_offsets[self.page] = offset
        return changed

    def scroll_view(self, content_height, render):
        top,bottom = SCROLL_AREAS[self.page]
        view_height = bottom-top
        self.scroll_limit = max(0,content_height-view_height)
        self.scroll_to(self.scroll_offsets[self.page])
        offset = self.scroll_offsets[self.page]
        view = Image.new('RGB',(WIDTH,view_height),BG)
        outer_draw = self.draw
        first_control = len(self.controls)
        self.draw = ImageDraw.Draw(view)
        try:
            render(-offset,view)
        finally:
            self.draw = outer_draw
        self.frame.paste(view,(0,top))
        clipped = []
        for (x0,y0,x1,y1),action in self.controls[first_control:]:
            first,last = max(top,top+y0), min(bottom-1,top+y1)
            if first <= last:
                clipped.append(((x0,first,x1,last),action))
        self.controls[first_control:] = clipped
        if self.scroll_limit:
            thumb = max(27,round(view_height*view_height/content_height))
            thumb_top = top+round((view_height-thumb)*offset/self.scroll_limit)
            self.rect((628,top,633,bottom-1),TINT,3)
            self.rect((628,thumb_top,633,thumb_top+thumb-1),'#688cac',3)

    def reading_layout(self, sections, start=0):
        cards = []
        top = start
        for title,value in sections:
            lines = self.wrap(value,565,18)
            bottom = top+54+len(lines)*27
            cards.append((top,bottom,title,lines))
            top = bottom+10
        return cards,top

    @lru_cache(maxsize=64)
    def reading_line(self, value):
        mask = Image.new('L',(570,27))
        ImageDraw.Draw(mask).text((0,0),value,255,self.font(18),anchor='lt')
        return mask

    def reading_cards(self, cards, shift, view):
        view_height = view.height
        for top,bottom,title,lines in cards:
            y = top+shift
            if bottom+shift<0 or y>=view_height:
                continue
            self.rect((18,y,619,bottom+shift),PAPER,12,LINE)
            if y+12 > -20:
                self.text(33,y+12,title,17,BLUE)
            text_y = y+39
            first = max(0,(-text_y)//27)
            last = min(len(lines),(view_height-text_y+26)//27)
            for index in range(first,last):
                view.paste(INK,(33,text_y+index*27),self.reading_line(lines[index]))

    def nav(self):
        self.rect((16, 423, 624, 468), PAPER, 12, LINE)
        current = {"profile": "dashboard", "health": "dashboard", "timeline": "dashboard", "history": "dashboard", "recent": "dashboard", "upload": "dashboard", "status_page": "dashboard", "addon": "shop"}.get(self.page, self.page)
        for i, (key, label) in enumerate((("dashboard", "我的档案"), ("home", "家庭"), ("explore", "实时探索"), ("shop", "百宝商城"))):
            self.button((22+i*122,428,139+i*122,463),label,("page",key),key == current,18)
        self.button((510,428,617,463),'退出',('exit',None),size=18)

    def dashboard(self):
        identity=load_identity()
        status=load_status().get('text')
        self.heading("我的档案", "上滑查看完整档案")
        self.button((370,29,468,70),"使用指南",("guide",None),size=17)
        self.button((478,29,606,70),"编辑档案",("upload","identity"),True,18)
        self.profile_tabs()
        self.desktop_controls()
        age = f"{identity['age']} 岁" if 'age' in identity else ''
        details,height = self.reading_layout((
            ('姓名或称呼',identity.get('name') or '待填写'),
            ('年龄',age or '待填写'),
            ('职业',identity.get('profession') or '待填写'),
            ('所在城市',identity.get('city') or '待填写'),
            ('兴趣爱好',identity.get('interests') or '待填写'),
            ('近期在忙',identity.get('focus') or '待填写'),
            ('沟通偏好',identity.get('preference') or '待填写'),
            ('当前状态',status or '待记录'),
        ),279)

        def render(shift, view):
            if shift+262 >= 0:
                self.dashboard_summary(identity,status,age,shift)
            self.reading_cards(details,shift,view)

        self.scroll_view(height,render)

    def desktop_controls(self):
        desktop=read_desktop()
        state=desktop.get('state','off')
        status={
            'off':'点龙虾说话','starting':'正在准备','waiting':'喊「小龙虾」',
            'connecting':'语音连接中','listening':'我在听','speaking':'小龙虾在说',
            'camera':'摄像头使用中','recognizing':'已取景·识别中','error':'点龙虾重试','paused':'桌面语音暂停',
        }.get(state,'点龙虾说话')
        self.block(283,112,status,117,15,1,BLUE)
        enabled=desktop.get('enabled',False)
        self.button((397,98,530,141),'语音唤醒开' if enabled else '启用语音唤醒',('desktop','toggle'),enabled,15)

    def desktop_overlay(self):
        state=read_desktop()
        cx,cy=self.desktop_pet_pos
        now=monotonic()
        mood='speaking' if state.get('state')=='speaking' else 'listening' if state.get('state') in ('listening','camera','recognizing') else 'idle'
        bob=(0,-2,-4,-2,0,2)[int(now*6)%6] if self.desktop_pet_drag is None else 0
        pet=animated_pet(76,now,mood=mood)
        self.frame.paste(pet,(cx-38,cy-38+bob),pet)
        self.desktop_pet_hit=(cx-35,cy-32,cx+35,cy+32)
        caption=state.get('caption','')
        key=state.get('caption_id','')
        if not caption or not key or self.dismissed_caption==key:
            return
        x=cx-385 if cx>=410 else cx+36
        x=max(12,min(WIDTH-360-12,x))
        rows=self.wrap(caption,325,17)
        height=43+min(10,len(rows))*22
        y=max(9,min(418-height,cy+30))
        box=(x,y,x+359,y+height)
        if y>=cy+18:
            tip=max(x+15,min(x+344,cx))
            self.draw.polygon(((tip-8,y+4),(tip,y-10),(tip+8,y+4)),fill='#fdfdff',outline='#87a9c8')
        self.rect(box,'#fdfdff',14,'#87a9c8')
        self.text(x+14,y+10,'小龙虾',15,BLUE)
        self.text(x+345,y+9,'×',17,MUTED,'rt')
        for index,line in enumerate(rows[-10:]):
            self.text(x+14,y+34+index*22,line,17)
        self.controls.insert(0,((x+315,y,x+359,y+37),('dismiss_caption',key)))

    def dashboard_summary(self, identity, status, age, shift):
        self.rect((18,6+shift,619,105+shift),PAPER,13,LINE)
        self.rect((33,23+shift,99,89+shift),TINT,16)
        initial = identity.get('name','')[:1] or '我'
        self.text(66,55+shift,initial,30,BLUE,'mm')
        self.block(115,15+shift,identity.get('name') or '填写你的称呼',485,28,1)
        summary = ' · '.join(filter(None,(identity.get('profession'),age,identity.get('city'))))
        self.block(116,52+shift,summary or '添加职业、年龄和所在城市',486,17,1,MUTED)
        self.block(116,76+shift,identity.get('interests') or '也可以记下你的兴趣',486,16,1,MUTED)
        for x,label,value,action in (
            (18,'近期在忙',identity.get('focus') or '添加一个最近在做的事',('upload','identity')),
            (324,'当前状态',status or '点一下，记录今天的感受',('page','status_page')),
        ):
            box=(x,118+shift,x+295,202+shift)
            self.rect(box,PAPER,12,LINE)
            self.text(x+13,129+shift,label,18,BLUE)
            self.text(x+280,132+shift,'更新',15,MUTED,'rt')
            self.block(x+13,154+shift,value,270,16,2,MUTED)
            self.controls.append((box,action))
        self.button((18,216+shift,315,262+shift),'背景资料',('page','profile'))
        self.button((324,216+shift,619,262+shift),'个人记忆',('page','recent'))

    def profile_tabs(self):
        self.button((18,98,148,141),"基本信息",("page","dashboard"),self.page=="dashboard",18)
        self.button((158,98,268,141),"健康",("page","health"),self.page=="health",18)

    def health(self):
        self.heading("健康面板", "生理读数为演示数据")
        self.back_button('dashboard')
        self.profile_tabs()
        for i, (key, entry) in enumerate(self.data["metrics"].items()):
            x, y = 18 + i % 2 * 306, 150 + i // 2 * 53
            box = (x, y, x+298, y+47)
            self.rect(box, PAPER if key != self.metric else "#f8fdf9", 11, LINE if key != self.metric else BLUE)
            self.text(x+12, y+16, entry["name"], 17, MUTED)
            self.text(x+145, y+10, entry["display"], 22, entry["color"],"mt")
            self.text(x+286, y+18, f"{entry['time']} · 模拟", 14, AMBER, "rt")
            self.controls.append((box, ("metric", key)))
        self.trend()

    def trend(self):
        key = self.metric
        entry = self.data["metrics"][key]
        self.rect((18, 257, 622, 414), PAPER, 12, LINE)
        self.text(31, 268, f"{entry['name']}趋势", 22)
        self.text(151, 275, "模拟读数", 16, AMBER)
        for i, (item, label) in enumerate((("day", "24 小时"), ("week", "7 天"))):
            self.button((432+i*88, 265, 514+i*88, 299), label, ("range", item), item == self.range, 16)
        x0, x1, top, bottom = 72, 599, 308, 385
        minimum, maximum = entry["min"], entry["max"]
        for level in (minimum, (minimum+maximum)/2, maximum):
            y = round(bottom - (level-minimum)/(maximum-minimum)*(bottom-top))
            self.draw.line((x0, y, x1, y), LINE)
            self.text(x0-9, y, f"{level:g}", 14, MUTED, "rm")
        week = self.range == "week"
        labels = [date[5:].replace("-", "/") for date in self.data["days"]] if week else ["00:00", "04:00", "08:00", "12:00", "16:00", "20:00", "24:00"]
        for i, label in enumerate(labels):
            self.text(x0 + (x1-x0)*i/(len(labels)-1), 392, label, 14, MUTED, "mt")
        previous = None
        for index, value in entry[self.range]:
            if key == "sleep":
                value /= 60
            x = x0 + (x1-x0)*index/(6 if week else 1440)
            y = bottom - (value-minimum)/(maximum-minimum)*(bottom-top)
            if key == "sleep":
                if week:
                    self.draw.rectangle((x-8, y, x+8, bottom), fill="#dfdaee")
                else:
                    start = x0 + (x1-x0)*max(0, index - value*60)/1440
                    self.draw.rectangle((start, y, x, bottom), fill="#dfdaee")
            elif key != "glucose" and previous and (week or index-previous[2] <= 150):
                self.draw.line((previous[0], previous[1], x, y), entry["color"], width=2)
            self.draw.ellipse((x-3, y-3, x+3, y+3), PAPER, entry["color"], width=2)
            previous = x, y, index

    def profile(self):
        self.heading("背景资料", "上下滑动查看完整正文" if self.imported else "上传资料后，实时探索会参考")
        self.button((281,29,382,70),"使用指南",("guide",None),size=17)
        self.button((391,29,492,70),"上传资料",("upload","background"),True,17)
        self.back_button('dashboard')
        cards,height = self.reading_layout((
            ("本人背景",self.imported.get("background","可导入 PDF、Word、TXT、Markdown。")),
            ("本人近况",self.imported.get("recent","可单独导入近况，或在探索时直接说。")),
        ),6)
        self.document_targets = {'background':0,'recent':cards[1][0]-6}
        self.button((18,98,148,141),'背景正文',('document','background'),size=18)
        self.button((158,98,288,141),'近况正文',('document','recent'),size=18)
        self.scroll_view(height,lambda shift,view:self.reading_cards(cards,shift,view))

    def status_page(self):
        self.heading('我的当前状态','点选常用状态，或扫码输入自定义状态。')
        self.back_button('dashboard')
        status=load_status()
        self.rect((18,101,622,196),PAPER,13,LINE)
        if status:
            self.text(32,111,status['updated_at'][0:16].replace('T',' ')+' · '+status.get('source','本人填写'),16,MUTED)
            self.block(32,141,status['text'],564,20,2)
        else:
            self.text(32,136,'还没有填写当前状态。',22,MUTED)
        for i, label in enumerate(('精力不错','有点累','心情不错','想早点休息')):
            x=18+(i%2)*307
            y=212+(i//2)*51
            self.button((x,y,x+298,y+43),label,('save_status',label),status.get('text')==label)
        self.text(24,326,self.status_note or '保存后，下一轮实时探索会参考这条状态。',17,MUTED)
        self.button((344,363,621,407),'扫码输入自定义状态',('upload','status'),True,18)

    def tutorial(self):
        tour = self.data['guide']
        current = tour[self.tour_page]
        self.heading('认识 LifePanel', f'{current["scene"]}  ·  {self.tour_page+1} / {len(tour)}')
        self.button((518,29,605,70),'退出',('exit',None),size=18)
        self.rect((18,104,622,359),PAPER,15,LINE)
        self.frame.paste(guide_picture(current['key']),(35,128))
        self.block(301,125,current['title'],302,25,1,BLUE)
        self.block(302,167,current['value'],291,18,3)
        self.rect((297,245,604,339),TINT,9)
        self.text(309,255,'场景示例',15,BLUE)
        self.block(309,280,current['example'],280,18,2)
        self.block(23,375,current['hint'],594,17,1,MUTED)
        self.button((20,417,153,468),'跳过' if self.tour_first_run else '返回上一级',('finish_guide',None),size=17)
        if self.tour_page:
            self.button((280,417,425,468),'上一页',('tour',-1))
        last = self.tour_page == len(tour)-1
        self.button((439,417,621,468),'进入 LifePanel' if last else '下一页',('finish_guide' if last else 'tour',1),True)

    def upload(self):
        titles = {'identity':'编辑基础档案', 'background':'上传背景资料', 'status':'填写当前状态'}
        hint = '手机识别文档后，可核对并填写档案' if self.upload_kind=='background' else '使用与松果 CAM 连接同一个 Wi-Fi 的手机或电脑'
        self.heading(titles[self.upload_kind],hint)
        self.back_button(self.upload_return)
        if self.transfer.complete:
            result = self.transfer.complete
            if result in ('background','recent'):
                updated = imported_context(load_config())
                if updated != self.imported:
                    self.imported = updated
                    self.scroll_offsets['profile'] = 0
            self.text(42,162,'已保存到松果 CAM',26,BLUE)
            self.text(42,213,'下一轮探索会参考刚更新的内容。',20,MUTED)
        else:
            if self.qr and self.transfer.code and time() <= self.transfer.expires:
                self.frame.paste(self.qr,(44,105))
                self.text(360,135,'手机扫码打开',24)
                self.text(360,177,'也可在电脑打开以下地址',17,MUTED)
                url = self.transfer.url()+'?kind='+self.upload_kind
                self.block(360,205,url,243,16,2,BLUE)
                self.block(360,257,'编辑码 '+self.transfer.code,243,16,2,BLUE)
                self.text(360,310,'编辑码一次有效，十分钟过期。',16,MUTED)
            else:
                self.text(42,164,self.upload_note or '编辑码已过期。',20,AMBER)
                self.button((43,222,227,272),'重新生成',('upload',self.upload_kind),True)
        if self.transfer.complete:
            self.button((340,354,606,402),'完成并返回',('page',self.upload_return),True)

    def recent(self):
        self.heading('个人记忆','聊天要点 · 每条保留 60 分钟')
        self.button((378,29,492,70),'已归档',('page','history'),size=17)
        self.back_button('dashboard')
        try:
            notes = self.recent_context.recent(limit=4,offset=self.history_page*3) if self.recent_context else []
        except SQLiteError:
            self.text(32,145,'暂时读不到最近对话，请稍后再看。',20,MUTED)
            return
        if not notes:
            self.text(32,142,'近一小时暂无对话要点',25)
            self.block(32,189,'去「实时探索」说说刚做的事、接下来的计划，或者有什么难处。',555,20,2,MUTED)
        for i,item in enumerate(notes[:3]):
            y=103+i*84
            self.rect((18,y,622,y+77),PAPER,11,LINE)
            self.text(33,y+9,f"{item['minutes_ago']} 分钟前" if item['minutes_ago'] else '刚刚',15,MUTED)
            self.block(33,y+31,item['text'],570,17,2)
        if self.history_page:
            self.button((19,365,145,408),'上一页',('history',-1))
        if len(notes)>3:
            self.button((493,365,621,408),'下一页',('history',1))

    def history(self):
        self.heading('已归档记忆','本人饮食和活动 · 已完成与计划')
        self.button((376,29,491,70),'演示时间线',('page','timeline'),size=17)
        self.back_button('recent')
        records = self.memory.history(limit=4,offset=self.history_page*3) if self.memory else []
        if not records:
            self.text(32,147,'还没有个人记录',26)
            self.block(32,194,'进入实时探索，说“我中午吃了面”或“我今晚打算去散步”。',545,21,3,MUTED)
        for i,item in enumerate(records[:3]):
            y = 99+i*84
            self.rect((18,y,622,y+77),PAPER,11,LINE)
            at = item['event_date'] + (f"  {item['event_time']}" if item['event_time'] else '')
            self.text(32,y+9,at,16,MUTED)
            label = ('饮食' if item['kind'] == 'meal' else '活动') + (' · 已完成' if item['state'] == 'done' else ' · 计划')
            self.text(604,y+10,label,16,BLUE if item['state'] == 'done' else AMBER,'rt')
            self.block(32,y+33,item['summary'],568,21,1)
        if self.history_page:
            self.button((19,365,145,408),'上一页',('history',-1))
        if len(records)>3:
            self.button((493,365,621,408),'下一页',('history',1))

    def timeline(self):
        events = [entry for entry in self.data["events"] if self.range == "week" or entry["day"] == self.data["lastDay"]]
        start = self.event_page * 3
        self.heading("生活时间线", f"{'最近 7 天' if self.range == 'week' else '最近 24 小时'}  /  {len(events)} 条演示记录")
        self.back_button('history')
        for i, item in enumerate(events[start:start+3]):
            y = 100+i*85
            self.rect((18, y, 622, y+77), PAPER, 10, LINE)
            time = f"{item['minute']//60:02}:{item['minute']%60:02}"
            self.text(31, y+11, f"{item['day'][5:]}  {time}", 16, MUTED)
            self.text(158, y+10, item["title"], 22)
            self.text(607, y+13, item["source"], 16, AMBER, "rt")
            self.block(32, y+45, item["note"], 560, 18, 1, MUTED)
        if self.event_page > 0:
            self.button((19, 362, 145, 406), "上一页", ("events", -1))
        if start+3 < len(events):
            self.button((494, 362, 620, 406), "下一页", ("events", 1))

    def home(self):
        desktop=read_desktop()
        jobs=desktop.get('jobs',[])
        subtitle='爸爸、妈妈和我的小龙虾 · OpenClaw 已连接' if desktop.get('agent_backend')=='openclaw' else '爸爸、妈妈和我的小龙虾'
        self.heading('家庭',subtitle)
        for index,(key,label) in enumerate((('chat','家庭群'),('questions','代问记录'))):
            x=20+index*130
            self.button((x,98,x+120,136),label,('family_view',key),key==self.family_view,17)
        if self.family_view=='questions':
            self.family_questions(jobs)
            return
        demo=desktop.get('family_demo')
        if demo and self.memory and not self.family_count:
            start_family_group()
        group=demo_group() if demo else []
        self.family_count=len(group)
        if not group:
            self.block(31,169,'群里暂时没有消息。你可以和小龙虾聊聊家人的近况。',552,20,3,MUTED)
            return
        viewport=SCROLL_AREAS['home'][1]-SCROLL_AREAS['home'][0]
        height=84*len(group)
        if height>viewport:
            height+=viewport%84
        if height!=self.family_chat_height:
            if self.scroll_offsets['home']>=self.family_chat_height-viewport-4:
                self.scroll_offsets['home']=max(0,height-viewport)
            self.family_chat_height=height

        def render(shift,view):
            for index,(_,role,_,text) in enumerate(group):
                y=4+index*84+shift
                if y+75>=0 and y<view.height:
                    self.bubble(y,FAMILY_NAMES.get(role,'我的小龙虾'),text,role)

        self.scroll_view(height,render)

    def family_questions(self, jobs):
        if not jobs:
            self.block(31,165,'直接问小龙虾「妈妈在做什么」或「我父母今天怎么安排」。家人的答复会显示在这里。',552,20,3,MUTED)
            return

        def render(shift,view):
            for index,job in enumerate(reversed(jobs)):
                y=4+134*index+shift
                if y+125<0 or y>=view.height:
                    continue
                self.rect((18,y,622,y+125),PAPER,12,LINE)
                caption='我的小龙虾 → '+FAMILY_NAMES.get(job.get('role'),'家人')+'的 Agent'
                self.text(33,y+9,caption,16,BLUE)
                self.block(33,y+35,job.get('question',''),555,18,1)
                status=job.get('reply','') if job.get('state') in ('done','failed') else '等待家人回复'
                self.block(33,y+64,status,555,17,2,MUTED)

        self.scroll_view(134*len(jobs),render)

    def bubble(self, y, name, body, role):
        fill={'owner':TINT,'mom':'#fff8ef'}.get(role,PAPER)
        self.rect((18,y,622,y+75),fill,11,LINE)
        self.text(31,y+8,name,16,MUTED)
        self.block(31,y+31,body,572,18,2)

    def shop(self):
        self.heading('百宝商城', '为生活准备的可选服务 · 筹备中')
        for i, addon in enumerate(self.data['addons']):
            x, y = 18+306*(i%2), 100+106*(i//2)
            box = (x,y,x+298,y+99)
            self.rect(box,PAPER,12,LINE)
            self.text(x+14,y+16,addon['name'],22,BLUE)
            self.text(x+14,y+60,addon['summary'],17,MUTED)
            self.controls.append((box,('addon',i)))

    def addon(self):
        item = self.data['addons'][self.addon_index]
        self.heading(item['name'], '百宝商城 · 筹备中')
        self.back_button('shop')
        self.rect((18,111,622,338),PAPER,13,LINE)
        self.text(42,137,'服务内容',24,BLUE)
        self.block(42,191,item['detail'],546,23,3)

    def explore(self):
        self.heading('实时探索', '用语音聊天，也可以把镜头对准你看到的东西。')
        for i,(label,value) in enumerate((
            ('纯语音','聊天、记饮食，或者问问近况'),
            ('语音＋画面','把镜头对准物品，直接开口提问'),
            ('本轮资料','参考背景和近一小时对话要点'),
        )):
            y = 102+i*66
            self.rect((18,y,405,y+57),PAPER,10,LINE)
            self.text(32,y+19,label,18,BLUE)
            self.block(151,y+20,value,240,16,1)
        now = monotonic()
        pet = animated_pet(150,now,self.pet_greeted)
        self.frame.paste(pet,(445,106),pet)
        if self.pet_greeted is not None and now-self.pet_greeted < 2:
            self.text(520,273,'嗨，我在呢！',20,BLUE,'mm')
        self.controls.append(((445,106,595,256),('pet',None)))
        self.block(28,316,self.note or '要换模式，先退出当前对话。',584,17,1,AMBER if self.note else MUTED)
        self.button((19,365,310,409),'开始纯语音',('explore','audio'),True)
        self.button((321,365,621,409),'开始语音＋画面',('explore','video'),True)

    def starting(self):
        self.heading('正在启动' + MODE_LABEL[self.action], '正在连接新的实时会话')

    def paint(self):
        self.controls.clear()
        frame = Image.new("RGB", (WIDTH, HEIGHT), BG)
        self.frame = frame
        self.draw = ImageDraw.Draw(frame)
        getattr(self,self.page)()
        if self.page not in ('tutorial','starting'):
            self.nav()
        self.desktop_pet_hit=None
        if self.page not in ('tutorial','starting','upload','explore'):
            self.desktop_overlay()
        return frame

    def touch_sample(self, x, y, pressed):
        if not pressed:
            self.pointer_down = False
            if self.desktop_pet_drag is not None:
                _,_,_,_,dragged=self.desktop_pet_drag
                self.desktop_pet_drag=None
                if not dragged:
                    state=read_desktop().get('state')
                    request_desktop('stop' if state in ('listening','camera','connecting') else 'talk')
                return True
            pointer,self.pointer = self.pointer,None
            if pointer is not None and not self.swiping and pointer[0]==self.page:
                return self.touch(pointer[1],pointer[2])
            return False

        if not self.pointer_down:
            self.pointer_down = True
            if self.desktop_pet_hit is not None:
                x0,y0,x1,y1=self.desktop_pet_hit
                if x0<=x<=x1 and y0<=y<=y1:
                    cx,cy=self.desktop_pet_pos
                    self.desktop_pet_drag=(x,y,cx,cy,False)
                    return False
            area = SCROLL_AREAS.get(self.page)
            if area is None or not (0<=x<WIDTH and area[0]<=y<area[1]):
                return self.touch(x,y)
            self.pointer = (self.page,x,y,self.scroll_offsets[self.page])
            self.swiping = False
        if self.desktop_pet_drag is not None:
            start_x,start_y,origin_x,origin_y,dragged=self.desktop_pet_drag
            dx,dy=x-start_x,y-start_y
            if dragged or max(abs(dx),abs(dy))>=SWIPE_THRESHOLD:
                self.desktop_pet_drag=(start_x,start_y,origin_x,origin_y,True)
                self.desktop_pet_pos=(round(max(43,min(597,origin_x+dx))),round(max(62,min(379,origin_y+dy))))
                return True
            return False
        if self.pointer is None or self.pointer[0]!=self.page:
            return False

        _,start_x,start_y,start_offset = self.pointer
        delta = y-start_y
        if max(abs(x-start_x),abs(delta))>=SWIPE_THRESHOLD:
            self.swiping = True
        if not self.swiping:
            return False
        if start_x>=623 and self.scroll_limit:
            top,bottom = SCROLL_AREAS[self.page]
            span = bottom-top
            thumb = max(27,round(span*span/(span+self.scroll_limit)))
            return self.scroll_to(start_offset+delta*self.scroll_limit/max(1,span-thumb))
        return self.scroll_to(start_offset-delta)

    def touch(self, x, y):
        for (x0,y0,x1,y1), (action,value) in self.controls:
            if not (x0 <= x <= x1 and y0 <= y <= y1):
                continue
            if action == "page":
                previous_page = self.page
                if previous_page == 'upload':
                    self.transfer.revoke()
                self.page = value
                if value == 'home':
                    self.family_view = 'chat'
                    self.family_chat_height = 0
                if value in ('history','recent') and previous_page != 'timeline':
                    self.history_page = 0
            elif action == 'guide':
                self.tour_page = 0
                self.tour_return = self.page
                self.tour_first_run = False
                self.page = 'tutorial'
            elif action == 'tour':
                self.tour_page += value
            elif action == 'finish_guide':
                if self.memory:
                    finish_guide()
                self.page = self.tour_return
            elif action == 'upload':
                if self.page != 'upload':
                    self.upload_return = self.page
                self.page = 'upload'
                self.upload_kind = value
                self.upload_note = ''
                self.qr = None
                try:
                    self.transfer.start()
                    link = self.transfer.issue(value)
                    self.qr = qr_image(link)
                except (OSError, ValueError, SubprocessError):
                    self.upload_note = '请先连接 Wi-Fi，再生成编辑码。'
            elif action == 'document':
                self.scroll_to(self.document_targets[value])
            elif action == 'desktop':
                request_desktop(value)
            elif action == 'family_view':
                self.family_view=value
                self.scroll_offsets['home']=0
                self.family_chat_height=0
            elif action == 'dismiss_caption':
                self.dismissed_caption=value
            elif action in {"metric", "range"}:
                setattr(self,action,value)
                if action == "range":
                    self.event_page = 0
            elif action == "events":
                self.event_page += value
            elif action == 'history':
                self.history_page += value
            elif action == 'addon':
                self.addon_index = value
                self.page = 'addon'
            elif action == 'pet':
                self.pet_greeted = monotonic()
            elif action == 'explore':
                self.action = value
            elif action == 'save_status':
                try:
                    save_status(value)
                    self.status_note = '已保存。'
                except (ValueError,OSError):
                    self.status_note = '未保存，请重试。'
            elif action == 'exit':
                self.action = 'exit'
            return True
        return False


def icon(path):
    image = Image.new("RGBA", (96,96), (0,0,0,0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0,0,95,95), radius=25, fill=BLUE)
    for i, height in enumerate((24,43,32)):
        x = 28 + i*16
        draw.rounded_rectangle((x,48-height//2,x+8,48+height//2),radius=4,fill="#aee7c9")
    image.save(path)


def run_device(panel):
    from maix import app, display, image, touchscreen
    from maix import time as maix_time

    lcd = display.Display()
    touch = touchscreen.TouchScreen()
    width, height = lcd.width(), lcd.height()
    scale = min(width/WIDTH,height/HEIGHT)
    draw_width, draw_height = round(WIDTH*scale), round(HEIGHT*scale)
    left, top = (width-draw_width)//2, (height-draw_height)//2
    dirty, last_render, last_screen = True, 0, ""
    panel.pointer_down = True
    last_desktop = None
    next_desktop_check = 0
    desktop_ready = False
    state_update(f"panel ready {width}x{height}")
    def show_frame():
        frame = panel.paint()
        if (width,height) != (WIDTH,HEIGHT):
            output = Image.new("RGB", (width,height), BG)
            output.paste(frame.resize((draw_width,draw_height),Image.Resampling.LANCZOS),(left,top))
            frame = output
        lcd.show(image.from_bytes(width,height,image.Format.FMT_RGB888,frame.tobytes()))

    try:
        while not app.need_exit() and not panel.action:
            now = monotonic()
            interval = {'explore':0.17,'upload':0.75,'recent':15}.get(panel.page)
            if now>=next_desktop_check and panel.page not in ('tutorial','starting','upload','explore'):
                next_desktop_check=now+.25
                desktop=read_desktop()
                if desktop!=last_desktop:
                    last_desktop=desktop
                    dirty=True
                if (panel.page=='home' and panel.family_view=='chat' and desktop.get('family_demo')
                        and len(demo_group())!=panel.family_count):
                    dirty=True
            if panel.page == 'explore' and panel.pet_greeted is not None and now-panel.pet_greeted < 2:
                interval = 0.08
            if interval and now-last_render > interval:
                dirty = True
            if dirty:
                show_frame()
                if not desktop_ready and panel.page not in ('tutorial','starting'):
                    PANEL_READY.touch(mode=0o600)
                    desktop_ready=True
                if panel.page != last_screen:
                    state_update(f"panel {panel.page} {width}x{height}")
                    last_screen = panel.page
                last_render = monotonic()
                dirty = False
            x,y,pressed = touch.read()
            dirty = panel.touch_sample((x-left)/scale,(y-top)/scale,pressed) or dirty
            maix_time.sleep_ms(22)
        if panel.action in MODE_EXIT and not app.need_exit():
            panel.page = 'starting'
            show_frame()
            deadline = monotonic()+0.35
            while monotonic() < deadline and touch.read()[2] and not app.need_exit():
                maix_time.sleep_ms(20)
    finally:
        PANEL_READY.unlink(missing_ok=True)
        panel.transfer.close()
        touch.close()
        lcd.close()
    return MODE_EXIT.get(panel.action,0) if not app.need_exit() else 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--preview", type=Path)
    parser.add_argument("--font", default=FONT)
    parser.add_argument("--page", default="dashboard")
    parser.add_argument("--icon", type=Path)
    parser.add_argument("--note", default="")
    parser.add_argument("--resume-explore", action="store_true")
    args = parser.parse_args()
    if args.icon:
        icon(args.icon)
        return 0
    try:
        imported = {} if args.preview else imported_context(load_config())
    except (OSError,ValueError):
        imported = {}
    memory = None if args.preview else LifeMemory()
    panel = Panel(load_data(), imported, args.font, args.note, memory, guide_due())
    if args.resume_explore:
        panel.page = 'explore'
    if args.preview:
        panel.page = args.page
        panel.home_time -= 13
        panel.paint().save(args.preview)
        return 0
    return run_device(panel)


if __name__ == "__main__":
    raise SystemExit(main())
