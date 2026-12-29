"""Offline examples for burst subjects, evidence, timing and privacy."""
import unittest

from src import energy_core as core


def analyze(lines):
    return core.summarize([core.clean(line) for line in lines])


class SummaryTests(unittest.TestCase):
    def test_result_only_and_context_from_chat(self):
        result=['居然出金了。','这次是三金啊！']
        self.assertEqual(analyze(result)['headline'],'疑似出了三金')
        for draw in ('十连','这发十连','10连','一发十连'):
            info=analyze([draw]+result+['666']*36)
            self.assertEqual(info['headline'],'疑似出了三金')
            self.assertEqual(info['category'],'抽卡/开箱')
            self.assertEqual(info['evidence'],list(map(core.clean,result)))
            self.assertNotIn('「',info['summary'])
        self.assertEqual(analyze(['这一发十连出金了','是三金'])['headline'],'疑似十连出三金')
        self.assertEqual(analyze(['刚刚拿到了奖杯','这次是三座奖杯'])['headline'],'疑似拿到了三座奖杯')

    def test_without_a_topic_label(self):
        for words,title in (
            (['天文台架好了','架好了望远镜','三架望远镜'],'疑似天文台架好了三架望远镜'),
            (['志愿者收到了','收到了明信片','两张明信片'],'疑似志愿者收到了两张明信片'),
            (['奶奶织好了','织好了围巾','两条围巾'],'疑似奶奶织好了两条围巾')):
            with self.subTest(words=words):
                info=analyze(words+['哈哈哈']*25+['666']*15)
                self.assertEqual(info['headline'],title)
                self.assertEqual(info['evidence'],words)
                self.assertEqual(info['category'],'')

    def test_overlap_and_novel_verbs(self):
        for words,title in (
            (['小猫撞倒了','撞倒了摄像头'],'疑似小猫撞倒了摄像头'),
            (['主播官宣了','官宣了新衣装'],'疑似主播官宣了新衣装'),
            (['残血反杀','反杀了BOSS'],'疑似残血反杀了BOSS'),
            (['主播的纸飞机','纸飞机飞出窗外了'],'疑似主播的纸飞机飞出窗外了'),
            (['主持人临时改了','临时改了比赛规则'],'疑似主持人临时改了比赛规则'),
            (['耳机里传来','传来一声猫叫'],'疑似耳机里传来一声猫叫'),
            (['小狗叼来了拖鞋','两只拖鞋'],'疑似小狗叼来了两只拖鞋'),
            (['小熊解锁了','解锁了隐藏结局'],'疑似小熊解锁了隐藏结局')):
            self.assertEqual(analyze(words)['headline'],title)
            self.assertEqual(analyze(words[::-1])['headline'],title)
        self.assertFalse(analyze(['小猫撞倒了摄像头']*6)['evidence'])

    def test_contradictions_and_speaker_mix(self):
        for lines in (
            ['十连','没出金','三金'],['十连','出金了吗','三金'],
            ['出金了','三金？'],['十连','三金'],['出金了','希望三金'],
            ['十连','出金','三金','不是三金啊'],['十连','出金','三金','双金'],
            ['十连','出金','三金','假的'],['十连','出金了','三金','单抽'],
            ['十连','出金了','上次三金'],['出金了','下一轮','三金'],
            ['十连','出金了','这次是三金','再来一发十连'],
            ['小猫撞倒了','小狗撞倒了水杯'],['小猫撞倒了','撞倒了水杯','撞倒了摄像头'],
            ['小猫撞倒了','撞倒了摄像头','小猫没撞倒啊'],
            ['小猫撞倒了','撞倒了摄像头','不是小猫'],
            ['杯子打翻了','打翻了水杯'],['小猫跳上了桌子','两只拖鞋'],
            ['小狗叼来了拖鞋','两只拖鞋','三只拖鞋'],
            ['快递员送来了面包','两个包'],['唱了新歌','三首歌'],
            ['收到了明信片','12张明信片','13张明信片'],
            ['@name 出金了','三金'],['出金了 https://example.com','三金'],
            ['我抽出金了','三金'],['十连','出金','三金','双金才对'],
            ['小熊解锁了','解锁了隐藏结局吗']):
            with self.subTest(lines=lines):
                self.assertFalse(analyze(lines)['evidence'])

    def test_time_room_and_corrections(self):
        self.assertFalse(core.context_at([(92.5,'出金'),(99.9,'三金')],100)['evidence'])
        e=core.Engine()
        e.sync({'1':('甲',True,'在线'),'2':('乙',True,'在线')},0)
        for i in range(10):
            e.ingest('1',dict(text='居然出金了'),99.5)
            e.ingest('2',dict(text='三金'),99.5)
        e.ingest('1',dict(kind='speech',text='十连'),99.6)
        first,second=e.tick(100)
        self.assertFalse(first['evidence'] or second['evidence'])
        e.ingest('1',dict(text='三金'),100.6)
        self.assertFalse(e.tick(101))
        self.assertEqual(first['headline'],'疑似出了三金')
        e.ingest('1',dict(text='看错了，不是三金'),101.5)
        self.assertFalse(e.tick(102))
        self.assertFalse(first['evidence'])
        self.assertNotIn('疑似',first['headline'])
        self.assertEqual((first['count'],first['time'],len(e.events)),(10,100,2))

    def test_reactions_do_not_bury_the_six_topics(self):
        cases = [
            ('游戏战况', '反杀', ['残血反杀', '一滴血反杀了', '这都能反杀']),
            ('抽卡/开箱', '双金', ['十连双金', '十连双金！', '十连居然出了双金', '两金']),
            ('节目/表演', '破音', ['高音唱破音了', '这高音破音了', '高音太高', '破音了哈哈哈']),
            ('直播故障', '没声', ['听不见了', '主播没声音', '没声音了', '麦克风没开吗']),
            ('告别/情绪', '毕业', ['她要毕业了吗', '真的毕业吗', '毕业舍不得', '泪目']),
            ('公告/信息', '新衣', ['官宣新衣装了', '新衣回终于官宣', '新衣装公布了', '新皮好看']),
        ]
        for category, term, chat in cases:
            with self.subTest(category=category):
                info=analyze(chat+['哈哈哈']*50+['？？？']*30)
                self.assertEqual(info['category'],category)
                self.assertIn(term,info['headline'])
                self.assertTrue(info['summary'].startswith('「'))
                self.assertTrue(any(info['headline'][1:-1] in core.clean(t) for t in chat))
                self.assertEqual(info['examples'][0],('哈哈哈',50))

    def test_new_phrases_without_topic_vocabulary(self):
        chat=['猫猫外交','猫猫外交开始了','这就是猫猫外交啊','什么是猫猫外交','猫猫外交成功']
        info=analyze(chat+['666']*20)
        self.assertEqual(info['category'],'')
        self.assertEqual(info['keywords'],[('猫猫外交',5)])
        self.assertIn('猫猫外交',info['headline'])
        self.assertEqual(info['mentions'],5)
        long=analyze(['全自动奶茶贩卖机','全自动奶茶贩卖机来了','这是全自动奶茶贩卖机吗'])
        self.assertIn(('全自动奶茶贩卖机',3),long['keywords'])

    def test_old_frequent_phrases_lose_to_a_new_burst(self):
        earlier=[(65,'老板大气')]*24+[(78,'别忘了点餐')]*2
        recent=[(98,'老板大气')]*12+[(99,t) for t in ('水母上岸了','这就是水母上岸','水母上岸可还行')]
        result=core.context_at(earlier+recent,100)
        self.assertIn('水母上岸',result['headline'])
        self.assertIn(('水母上岸',3),result['keywords'])
        self.assertEqual(result['examples'][0],('老板大气',12))
        self.assertNotIn('老板大气',core.context_at(earlier+recent[:12],100)['summary'])

    def test_reaction_only_and_insufficient_evidence(self):
        info=analyze(['哈哈哈','？？','666','别死','泪目']*5+['说什么呢','这是发生什么事了']*3)
        self.assertEqual({tag.split('×')[0] for tag in info['reactions']},
                         {'笑闹','喝彩','惊讶','紧张','感动'})
        self.assertEqual(info['level'],0)
        self.assertIn('主题待确认',info['summary'])
        single=analyze(['黑屏了吗']+['？？']*15)
        self.assertEqual(single['badge'],'单条线索')
        self.assertIn('黑屏了吗',single['summary'])
        self.assertNotIn('直播故障',analyze(['我这没黑屏']*5)['summary'])
        self.assertNotIn('黑屏',core.context_at([(76,'黑屏')]*12+[(99,'哈哈哈')]*9,100)['summary'])

    def test_examples_are_anonymous_counted_and_bounded(self):
        chat=['@user 惊天反杀','https://example.org','发邮件到foo@example.org','号码13800138000',
              '一二三','四五六','七八九','哈哈哈','哇哦','好耶']
        info=analyze(chat+['哈哈哈']*12+['四五六']*7)
        self.assertEqual(len(info['examples']),6)
        self.assertEqual(info['examples'][:2],[('哈哈哈',13),('四五六',8)])
        for raw in ('@user','example.org','13800138000','惊天反杀'):
            self.assertNotIn(raw,info['summary'])
        self.assertNotIn('黑屏',analyze(['<b>黑屏</b>']*4)['summary'])
        self.assertIn('十连双金',analyze(['[笑哭]十连双金[doge]']*4)['summary'])

    def test_delayed_context_keeps_one_marker_and_original_metrics(self):
        engine=core.Engine()
        engine.sync({'1':('测试',True,'在线')},0)
        for _ in range(10):engine.ingest('1',{'text':'？？'},99)
        event,=engine.tick(100)
        self.assertEqual(event['level'],0)
        for t in ('小猫把摄像头打翻了','摄像头又被猫打翻了','猫把摄像头撞倒了'):
            engine.ingest('1',{'text':t},100.5)
        self.assertFalse(engine.tick(101))
        self.assertIs(engine.events[0],event)
        self.assertEqual((event['time'],event['count'],len(engine.events)),(100,10,1))
        self.assertIn('摄像头',event['headline'])
        title=event['summary']
        for _ in range(50):engine.ingest('1',{'text':'十连双金'},107)
        engine.tick(108)
        self.assertEqual(event['summary'],title)
