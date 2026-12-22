import json
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_delivery as c

DAY = '2026-12-19'
DOC = 'https://my.feishu.cn/docx/example'
MESSAGE = '<!-- message_id: om_example -->'
NEWS = f'# 每日资讯简报｜{DAY}\n今天有一项值得关注的市场和技术变化。\n{DOC}\n{MESSAGE}\n<!-- recipient: ou_test -->'
FRONT = f'# 前端参考日报｜{DAY}\n' + ''.join(
    f'## {key}\n这一项有可用的材料和相关来源说明。\n'
    for key in ('模型状态', '获奖作品', '模型作品', '查过但不收'))
RANK = f'# 涨粉榜日报 {DAY}\n## 观察\n' + ''.join(
    f'### {key}\n已经查过对应日期和榜单中的各项内容。\n'
    for key in ('口径', '教育母婴', 'AI科技', '今日小结'))


class DeliveryTest(unittest.TestCase):
    def news(self, *reports):
        with patch.object(c, 'read', return_value='向原收件人 ou_test 发送一次'):
            return c.news_state(reports, DAY)

    def test_receipt_never_confirms_remote_delivery(self):
        self.assertIn('本地回执匹配', self.news(NEWS))
        self.assertNotIn('已送达', self.news(NEWS))

    def test_wrong_or_missing_fields(self):
        for r in (MESSAGE, NEWS.replace(DAY, '2026-12-18'), NEWS.replace(DOC, ''),
                  NEWS.replace('ou_test', 'ou_other'), NEWS.replace(MESSAGE, ''),
                  NEWS.replace('om_example', 'wrong'), NEWS.split('<!-- recipient')[0]):
            with self.subTest(report=r):
                self.assertNotIn('回执匹配', self.news(r))

    def test_conflict(self):
        self.assertIn('多稿', self.news(NEWS, NEWS))
        self.assertNotIn('回执匹配', self.news(NEWS + '\n<!-- message_id: om_other -->'))

    def test_empty_or_refused(self):
        self.assertIn('先查', self.news())
        for payload in ('', '抱歉，无法提供本轮要求的内容和结论。'):
            self.assertIn('正文待补', self.news(f'# 每日资讯简报｜{DAY}\n{payload}\n{DOC}\n{MESSAGE}'))

    def test_independent(self):
        a = c.check([NEWS], FRONT, RANK, True, DAY, DAY)
        b = c.check([NEWS], '', '', False, DAY)
        self.assertEqual(a[0], b[0])
        self.assertIn('索引有记录', a[1])
        self.assertIn('有观察', a[2])
        self.assertIn('核查涨粉', b[2])
        self.assertIn('采集待核', c.check([], '', RANK, False, DAY)[2])

    def test_front_orig_or_gap(self):
        self.assertIn('索引', c.front_state(FRONT, '', DAY))
        self.assertIn('无新增', c.front_state(FRONT+'今日无新增', '', DAY))
        self.assertIn('核查', c.front_state(FRONT.replace('这一项', '抱歉'), DAY, DAY))
        self.assertIn('错日', c.front_state(FRONT, DAY, '2026-12-18'))

    def test_late_data(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            data = home / DAY / 'run-044000'
            data.mkdir(parents=True)
            (data / 'report.md').write_text(NEWS+'\n<!-- 待补：涨粉采集中 -->')
            r = home / 'Documents/涨粉榜' / DAY / 'report.md'
            r.parent.mkdir(parents=True)
            r.write_text(RANK)
            log = r.parent.parent / f'run-{DAY}.log'
            for line in ('partial', '[]', '{"report":"yesterday"}'):
                log.write_text(line)
                self.assertIn('采集待核', c.inspect_day(DAY, home, home)[2])
            log.write_text(json.dumps({'report':str(r)}))
            result = c.inspect_day(DAY, home, home)
            self.assertIn('日志匹配', result[2])
            self.assertIn('涨粉采集中', result[3])

    def test_local_front_directory(self):
        with TemporaryDirectory() as tmp, patch.object(c, 'HERE', Path(tmp)):
            home = Path(tmp)
            (home / 'state').mkdir()
            (home / 'state/delivery.local.json').write_text('{"front_dir":"sample"}')
            daily = home / 'sample/daily'
            daily.mkdir(parents=True)
            (daily / (DAY + '.md')).write_text(FRONT)
            (daily.parent / 'INDEX.md').write_text(DAY)
            self.assertIn('索引有记录', c.inspect_day(DAY, home, home)[1])
