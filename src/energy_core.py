"""Local, bounded chat burst detector; no network or disk access."""
from collections import Counter,deque
import math,re,time,unicodedata

MAX_ROOMS=256
MAX_TEXT=240
CONTEXT_SECONDS=60
EVENT_TTL=600
BASE_WINDOW=30
MAX_EVENTS=100

REACTIONS={
 '惊讶':('？？','??','???','卧槽','我去','什么情况','怎么回事','震惊','离谱','omg','what','wtf','えっ','まじ'),
 '笑闹':('哈哈','笑死','绷不住','草','www','lol','lmao','kekw','lmaoo','笑'),
 '喝彩':('666','牛逼','好强','太强','漂亮','神了','nice','pog','clap','すごい','888'),
 '紧张':('完了','寄了','救命','别死','危险','啊啊','nooo','rip','やばい'),
 '感动':('泪目','哭了','感动','舍不得','泣','tears'),
}
# Each group describes one clue. Synonyms can support each other, but the
# headline always quotes one message, never joins fragments from two people.
TOPICS={
 '游戏战况':(
    'boss|关底|最终关|最后一关', '反杀|丝血反打', '残血|丝血|一滴血|1滴血|一血皮',
    '通关|过关|首通|一遍过', '逆转|翻盘|逆风翻', '团灭|团战|灭队|全灭',
    '五杀|三杀|四杀|双杀', '单杀|击杀|秒杀|打死了|秒了|绝杀', '偷家|拆家|推塔|水晶爆',
    '复活','血量','大招|空大','掉分|上分','吃鸡','夺冠','赢了','输了','翻车','装备','爆头','一穿三'),
 '抽卡/开箱':(
    '单抽|一抽|一发入魂', '十连|10连', '双金|两金|三金|四金|五金|2金|3金|双黄|三黄',
    '出金|金光|出货|出彩|抽到|抽中', '歪了|没歪|又歪|歪出|歪到',
    '保底|吃满定轨', '抽卡|卡池|爆率','开箱|出刀','欧皇','满命|满潜'),
 '节目/表演':(
    '唱歌|开唱|开嗓|歌回|翻唱|合唱|清唱|唱了|唱的|唱得|唱完|点歌|歌名|这首歌',
    '高音|海豚音|转音|飙高音', '破音|跑调|走音|忘词|唱错',
    '跳舞|舞蹈|宅舞','演出|演唱会|安可','弹琴|吉他|钢琴','歌曲','小品','即兴','配音'),
 '直播故障':(
    '黑屏|屏幕黑|画面黑|没画面|画面没了|花屏|绿屏', '断流|掉线|掉了线|断网|直播间炸|闪退|崩了',
    '没声|没有声|听不见|听不到|声音没|声音断|麦没开|没开麦|麦克风没|麦关了|麦坏了|忘开麦|静音了',
    '爆麦|炸麦|电流声|回音|回声|杂音', '音画不同步|声画不同步|延迟好大',
    '卡住|卡死|卡了|卡顿|画面卡|声音卡|一直转圈|掉帧|卡成ppt'),
 '告别/情绪':(
    '毕业|引退|最后一播|最后一次直播|最后一场直播|停播|休眠|退圈',
    '再见|告别|永别|舍不得|不舍得|一路顺风|后会有期|别走|不要走|常回来|感谢陪伴'),
 '公告/信息':(
    '官宣|公告|公布|发布会|新企划|定档|重大通知|重要通知|宣布|好消息',
    '新衣服|新衣装|新衣回|新皮|新模型|新形象|新造型|新立绘|新装扮',
    '联动|合作曲','新歌','新游戏','首次亮相|出道','周年回','生日会','见面会','首播','回归|复播'),
}
CLUES={alias:(category,group) for category,groups in TOPICS.items()
       for group in groups for alias in group.split('|')}
CLUE_PATTERN='|'.join(map(re.escape,sorted(CLUES,key=len,reverse=True)))
REACTION_PATTERN='|'.join(map(re.escape,sorted(
    (x for words in REACTIONS.values() for x in words),key=len,reverse=True)))
REACTION_HEADS={'惊讶':'弹幕一片惊讶','笑闹':'弹幕笑成一片','喝彩':'弹幕齐声喝彩',
                '紧张':'弹幕气氛紧张','感动':'观众纷纷表示感动'}
FILLER=r'发生(?:了)?(?:什么|啥)|怎[么样]了|什么情况|怎么回事|刚来|谁能解释|没看懂|求解释|前方高能|弹幕护体|晚上好|早上好|下午好|中午好|谢谢老板|下次一定|好久不见|欢迎回来'
URL=r'https?://\S+|www\.\S+'
EMAIL=r'\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b'
MENTION=r'@[\w\u4e00-\u9fff-]{1,35}'
NUMBER=r'(?<!\d)\d{7,}(?!\d)'
SPACE=r'\s+'

def clean(text):
    if not isinstance(text,str):return ''
    t=unicodedata.normalize('NFKC',text[:512]).strip()
    t = re.sub(EMAIL, '[邮箱]', t)
    t = re.sub(URL, '[链接]', t, flags=re.I)
    t = re.sub(MENTION, '[提及]', t)
    t=re.sub(NUMBER, lambda m:m[0][:8] if len(set(m[0]))==1 else '[数字]',t)
    t=''.join(c for c in t if c.isprintable() or c.isspace())
    return re.sub(SPACE, ' ',t).strip()[:140]

def reaction(text):
    a=text.casefold()
    return tuple(k for k,v in REACTIONS.items() if any(x in a for x in v))

def quote_text(text):
    # No contact placeholders, markup, long advertising copy or emote walls
    # in notifications. Keep negations and question marks intact.
    if len(text)>72 or re.search(r'\[(?:邮箱|链接|提及|数字)\]|[<>@]|(?:\d[\s.-]*){7}|加群|进群|关注我|私信我',text):
        return ''
    text=re.sub(r'^(?:\[[^\[\]]{1,12}\]\s*)+|(?:\s*\[[^\[\]]{1,12}\])+$','',text)
    if '[' in text or ']' in text:return ''
    text=re.sub(r'^(?:哈{2,}|6{3,}|卧槽|笑死我了)[,，!！\s]*','',text).strip()
    text=re.sub(r'[,，!\s]*(?:哈{2,}|6{3,})[!！\s]*$','',text).strip()
    # Prefer an intact short clause to clipping the useful part of a long message.
    if len(text)>12:
        parts=re.split(r'[,，。;；]|(?<=[?!])(?=[^?!])',text)
        best=max(parts,key=lambda s:len(re.findall(CLUE_PATTERN,s.casefold())))
        if re.search(CLUE_PATTERN,best.casefold()):text=best.strip()
    return text if len(text)<=36 else ''

# The recent messages are the documents. Local IDF comes from earlier
# messages in the same room. No global corpus or background sampler.
FOCUS_SECONDS=8
MAX_GRAPH=24
FILLER_WORDS=(FILLER+r'|不知道|有没有人|我也想知道|刚进来|啥情况|为什么|好家伙|主播|兄弟们|家人们|好好好|真的吗'
              r'|这也太|这是什么|这什么|我来了|我看到了|打卡|签到|说什么|什么事|什么东西|在干什么|在干嘛|解释一下'
              r'|怎么说|谁能告诉我|真的假的|我嘞个|我的天|你们|我们|他们')
STOP_WORDS=set(('什么 这个 那个 怎么 刚才 就是 真的 还是 一个 一下 可以 已经 不是 刚刚 这么 这是 现在 今天 我也 这就 '
                '结果 原来 一直 直接 那么 这里 出来 感觉 有人 问号 没事 有点 以后 回来 懂了 谢谢 厉害 终于 太好了 '
                '好像 我觉得 我以为 没有 这次 所以 世界 我去 为什么 别急 不要 还有 太牛了 大家 看到 怎么样 好看 声音 画面').split())
EDGE='啊哈嗷哦哇呀呜嘿嘻哎啦诶欸噢嘤嘛呢吧吗罢了的咧哒哟耶6'
WORDS=r'[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]+|[a-z0-9]{2,}'

def tokens(line):
    """Contiguous character n-grams for short Chinese messages; whole Latin words."""
    folded=line.casefold()
    keys={CLUES[m[0]] for m in re.finditer(CLUE_PATTERN,folded)
          if not (CLUES[m[0]][0]=='直播故障' and
                  folded[:m.start()].endswith(('没','没有','不是','并非','并不','不会')))}
    bare=re.sub(REACTION_PATTERN,' ',re.sub(FILLER_WORDS,' ',folded))
    for word in re.findall(WORDS,bare):
        word=word.strip(EDGE)
        if len(word)<2 or len(set(word))<2 or word in STOP_WORDS or word.isdigit():continue
        if word.isascii():
            if len(word)>=3:keys.add(word)
            continue
        for size in range(2,min(len(word),6)+1):
            for start in range(len(word)-size+1):
                term=word[start:start+size]
                if (term[0] not in EDGE and term[-1] not in EDGE and term not in STOP_WORDS
                        and len(set(term))>=min(size,3)):
                    keys.add(term)
    return keys

def text_rank(members,features):
    """TextRank over a bounded graph of distinct comments with Dice edges."""
    edges=[[] for _ in members]
    for i,text in enumerate(members):
        left=features[text]
        for j in range(i):
            right=features[members[j]]
            overlap=2*len(left & right)/(len(left)+len(right))
            if overlap:
                edges[i].append((j,overlap))
                edges[j].append((i,overlap))
    totals=[sum(w for _,w in row) for row in edges]
    scores=[1.]*len(members)
    for _ in range(6):
        scores=[.15+.85*sum(w*scores[j]/totals[j] for j,w in row) for row in edges]
    return dict(zip(members,scores))

def full_phrase(term,members,lines):
    """Grow a shared six-character window to the actual phrase in chat."""
    if len(term)!=6 or term.isascii():return term
    phrases=[lines[t].casefold() for t in members]
    source=min(phrases,key=lambda s:(len(s),s))
    start=source.index(term)
    end=start+len(term)
    while start and source[start-1].isalnum() and all(source[start-1:end] in s for s in phrases):
        start-=1
    while end<len(source) and source[end].isalnum() and all(source[start:end+1] in s for s in phrases):
        end+=1
    phrase=source[start:end].strip(EDGE)
    return phrase if len(phrase)<=12 else ''

def topic_cluster(votes,features,lines,earlier):
    """Pick a burst of shared words. Each message votes once per term."""
    groups={}
    for text,keys in features.items():
        for term in keys:groups.setdefault(term,[]).append(text)
    freq={k:sum(votes[t] for t in group) for k,group in groups.items()}
    shared={k for k,n in freq.items() if n>=2 or isinstance(k,tuple)}
    if not shared:return [],[],set()
    old=Counter()
    for text,n in Counter(earlier).items():
        keys=features.get(text)
        if keys is None:keys=tokens(quote_text(text))
        for term in shared.intersection(keys):old[term]+=n
    scores={}
    routine=set()
    total=sum(votes.values())
    for term in shared:
        group=groups[term]
        tf=freq[term]
        named=isinstance(term,tuple)
        if not named and len(term)==2 and tf<3 and term not in CLUES:continue
        # Compare per-message shares, not absolute traffic in unequal windows.
        prior=old[term]/max(1,len(earlier))
        current=tf/total
        if old[term]>=2 and current<=prior*1.3:
            routine.update(group)
            continue
        if tf<2:continue
        idf=1+math.log((len(earlier)+1)/(old[term]+1))
        novelty=current/(current+prior)
        # Discount exact spam. Several different phrasings carry more weight.
        variants=len({lines[t].casefold().strip('?!.,。 ') for t in group})
        tf_weight=math.log1p(variants)+.45*math.log1p(tf)
        specificity=1.05 if named else 1+.18*(min(6,len(term))-2)
        scores[term]=tf_weight*idf*novelty*specificity
    if not scores:return [],[],routine
    ordered=sorted(scores,key=lambda k:(-scores[k],str(k)))
    group=groups[ordered[0]]
    # Retain only phrases supported by this group. Overlapping n-grams from
    # one expression should never fill the whole list with near duplicates.
    keywords=[]
    covered=[]
    selected=set(group)
    for term in ordered:
        if not isinstance(term,str):continue
        matching=set(groups[term])
        if sum(votes[t] for t in selected & matching)<2:continue
        if any(matching<=seen or seen<=matching for seen in covered):continue
        word=full_phrase(term,matching,lines)
        if not word or any(word in other or other in word for other,_ in keywords):continue
        keywords.append((word,freq[term]))
        covered.append(matching)
        if len(keywords)==2:break
    return group,keywords,routine

def summarize(samples,recent=None,earlier=()):
    counts=Counter(samples)
    latest={text:i for i,text in enumerate(samples)}
    reactions=Counter()
    for text,n in counts.items():reactions.update({k:n for k in reaction(text)})
    votes=Counter(samples if recent is None else recent)
    lines={}
    features={}
    for text in votes:
        line=quote_text(text)
        keys=tokens(line) if line else None
        if keys:
            lines[text]=line
            features[text]=keys
    group,keywords,routine=topic_cluster(votes,features,lines,earlier)
    level=2 if group else 0
    if not group:
        # A lone specific clue is a quote, not a consensus. Ignore repeated
        # background chatter rejected by the burst comparison above.
        group=[t for t in features if t not in routine and votes[t]==1 and any(isinstance(k,tuple) for k in features[t])]
        if group:level=1
    tags=[f'{k}×{v}' for k,v in reactions.most_common()]
    headline='主题待确认'
    if reactions and reactions.most_common(1)[0][1]>=max(2,len(samples)/5):
        headline=REACTION_HEADS[reactions.most_common(1)[0][0]]
    category=''
    winner=None
    mentions=0
    if group:
        candidates=sorted(group,key=lambda t:(votes[t],latest[t]),reverse=True)[:MAX_GRAPH]
        central=text_rank(candidates,features) if level==2 else {}
        def rank(text):
            length=len(lines[text])
            detail=sum(isinstance(k,tuple) for k in features[text])
            score=(central.get(text,0)+.5*math.log1p(votes[text])+.55*min(3,detail)
                   +.5*(4<=length<=14)-.1*max(0,length-14))
            if re.search(FILLER_WORDS,lines[text]):score-=.4
            return score,-len(re.findall(r'[!?.,。]',lines[text])),latest[text]
        winner=max(candidates,key=rank)
        headline='「'+lines[winner]+'」'
        members=group if level==2 else [winner]
        mentions=sum(votes[t] for t in members)
        categories=Counter()
        for t in members:
            for topic in sorted({k[0] for k in features[t] if isinstance(k,tuple)}):
                categories[topic]+=votes[t]
        if categories:
            category,n=categories.most_common(1)[0]
            if n*2<mentions:category=''
    badge=category or (f'{mentions} 条相关' if winner else '主题待确认')
    if level==1:badge='单条线索'
    if not winner and headline==badge:badge=''
    summary=headline+(' · '+badge if badge else '')
    if level==1:summary+=' · '+category
    related=set(group)
    ranked=sorted(counts,key=lambda t:(-counts[t],t!=winner,t not in related,-latest[t]))
    return dict(headline=headline,category=category,badge=badge,summary=summary,
                level=level,mentions=mentions,reactions=tags,keywords=keywords,
                examples=[(t,counts[t]) for t in ranked[:6]])

def context_at(samples,now):
    lines=[text for at,text in samples if now-BASE_WINDOW<at<=now]
    recent=[text for at,text in samples if now-FOCUS_SECONDS<at<=now]
    span=FOCUS_SECONDS if len(recent)>=3 else BASE_WINDOW
    earlier=[text for at,text in samples if now-CONTEXT_SECONDS<at<=now-span]
    return summarize(lines,recent if span==FOCUS_SECONDS else lines,earlier)

def label_context(samples):
    info=summarize(samples)
    return info['summary'],info['reactions'],info['examples']

class Room:
    def __init__(self,rid,now):
        self.rid=rid;self.connected=False;self.since=now;self.last_msg=0.
        self.buckets={};self.samples=deque(maxlen=MAX_TEXT);self.dedup=deque(maxlen=512);self.dedup_keys=set()
        self.last_alert=-1e9;self.burst=False;self.quiet_since=None;self.name=rid;self.status='未连接'
        self.recent_counts=deque(maxlen=12)
    def reset(self,now):
        self.buckets.clear();self.samples.clear();self.dedup.clear();self.dedup_keys.clear()
        self.since=now;self.burst=False;self.quiet_since=None;self.last_msg=0
    def set_connected(self,yes,now,status=''):
        if yes!=self.connected:
            self.reset(now);self.connected=yes
        if status:self.status=status
    def ingest(self,raw,now,msg_key=None):
        if not self.connected:self.set_connected(True,now,'已接收弹幕')
        text=clean(raw)
        if not text:return
        if msg_key is not None:
            if msg_key in self.dedup_keys:return
            if len(self.dedup)==self.dedup.maxlen:self.dedup_keys.discard(self.dedup[0])
            self.dedup.append(msg_key);self.dedup_keys.add(msg_key)
        self.last_msg=now
        second=int(now)
        b=self.buckets.setdefault(second,[0,0]);b[0]+=1;b[1]+=bool(reaction(text))
        self.samples.append((now,text))
    def trim(self,now):
        for sec in list(self.buckets):
            if sec<int(now)-360 or sec>now+5:del self.buckets[sec]
        while self.samples and self.samples[0][0]<now-CONTEXT_SECONDS:self.samples.popleft()
    def metric(self,now,ratio_threshold,absolute_threshold,min_count):
        self.trim(now)
        age=max(0,now-self.since)
        windows=min(8,max(0,int((age-30)//30)))
        current=0;reactions=0;previous=[0]*windows;bars=[0]*6
        for sec,(count,react) in self.buckets.items():
            delta=now-sec
            if not 0<=delta<30*(windows+1):continue
            if delta<30:
                current+=count;reactions+=react;bars[5-int(delta//5)]+=count
            else:previous[int(delta//30)-1]+=count
        # Exclude the current detection window from baseline; learn only complete preceding windows.
        baseline=0.
        if previous:
            baseline=float(previous[-1])
            for count in reversed(previous[:-1]):baseline=.25*count+.75*baseline
        ratio=current/max(2.,baseline)
        enough=windows>=2 and age>=90
        # Don't mistake startup chat backlog, a quiet room, or sustained normal traffic for a highlight.
        spike=self.connected and enough and current>=min_count and (
            (enough and ratio>=ratio_threshold and current-baseline>=min_count-2) or
            (current>=absolute_threshold and ratio>=1.5))
        if not self.connected:score=0
        elif not enough:score=0
        else:
            intensity=min(1.,max(0.,(ratio-1)/max(1.,ratio_threshold-1)))
            volume=min(1.,current/max(1,absolute_threshold))
            reaction_share=reactions/current if current else 0.
            score=round(100*(.7*intensity+.2*volume+.1*min(1.,reaction_share*2)))
            if not spike:score=min(59,score)
        return {'room':self.rid,'name':self.name,'connected':self.connected,'status':self.status,
                'count':current,'baseline':round(baseline,1) if enough else None,'ratio':round(ratio,1) if enough else None,
                'score':score,'spike':spike,'age':age,'bars':bars,'last_msg':self.last_msg}

class Engine:
    def __init__(self):
        self.rooms={};self.events=deque(maxlen=MAX_EVENTS);self.ratio=3.;self.absolute=50;self.min_count=8
        self.last_tick=0.;self.metrics=[]
    def room(self,rid,now):
        if not rid:return None
        if rid not in self.rooms:
            if len(self.rooms)>=MAX_ROOMS:
                old=next((r for r in self.rooms.values() if not r.connected),None)
                if old is None:return None
                del self.rooms[old.rid]
            self.rooms[rid]=Room(rid,now)
        return self.rooms[rid]
    def sync(self,states,now):
        # Only the host's existing clients are observed. Absence means no measurement.
        for rid,(name,connected,status) in states.items():
            r=self.room(rid,now)
            if not r:continue
            r.name=name or rid
            r.set_connected(bool(connected),now,status)
        for rid,r in list(self.rooms.items()):
            if rid not in states and r.connected:r.set_connected(False,now,'未监听')
            if not r.connected and now-r.since>EVENT_TTL:del self.rooms[rid]
    def ingest(self,rid,message,now=None):
        now=time.time() if now is None else now
        if not isinstance(message,dict) or (message.get('kind') or 'danmaku')!='danmaku' or message.get('self_sent'):return
        raw=message.get('text')
        if not isinstance(raw,str) or not raw.strip():return
        r=self.room(str(rid),now)
        if r:
            mid=message.get('message_id') or message.get('common_message_id')
            r.ingest(raw,now,hash(str(mid)) if mid else None)
    def tick(self,now=None):
        now=time.time() if now is None else now
        if now<self.last_tick:
            for r in self.rooms.values():r.reset(now)
            self.events.clear()
        self.last_tick=now
        while self.events and now-self.events[0]['time']>EVENT_TTL:self.events.popleft()
        new=[];metrics=[]
        for r in self.rooms.values():
            m=r.metric(now,self.ratio,self.absolute,self.min_count)
            metrics.append(m)
            if m['spike']:
                r.quiet_since=None
                if not r.burst and now-r.last_alert>=90:
                    event=dict(m,time=now,**context_at(r.samples,now))
                    self.events.append(event);new.append(event);r.last_alert=now;r.burst=True
            elif r.burst:
                if r.quiet_since is None:r.quiet_since=now
                elif now-r.quiet_since>=15:r.burst=False;r.quiet_since=None
        # Sometimes the first wave is all "???" and the explanation follows.
        # Improve a weak headline in place, without re-alerting or moving the marker.
        for event in reversed(self.events):
            age=now-event['time']
            if age>2.5:break
            if age<=0 or event.get('level',2)>=2:continue
            r=self.rooms.get(event['room'])
            if not r or not r.connected or r.since>event['time'] or r.last_msg<=event['time']:continue
            updated=context_at(r.samples,now)
            if updated['level']>event['level']:event.update(updated)
        self.metrics=sorted(metrics,key=lambda m:(not m['connected'],-m['score'],-m['count'],m['room']))
        return new
    def clear(self):
        self.rooms.clear();self.events.clear();self.metrics=[]
