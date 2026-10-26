from html.parser import HTMLParser
from pathlib import Path
import unittest

from server import BLOCKS, ITEMS, data_skeleton, report_events


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, text):
        self.parts.append(text)


class PreviewStreamTests(unittest.TestCase):
    def test_stream_preserves_authored_text_and_delivers_complete_data_blocks(self):
        source = Path(__file__).with_name('index.html').read_text(encoding='utf-8')
        blocks = {match[1]: match for match in BLOCKS.finditer(source)}
        expected = ['heading', 'summary', 'metrics', 'metrics-reading', 'order-reading', 'metric-notes',
                    'chart', 'chart-reading', 'timing-reading', 'analysis', 'findings', 'next-checks',
                    'limitations', 'footer', 'followups']
        self.assertEqual(list(blocks), expected)
        actual_order, text_parts = [], {}
        events = list(report_events(source))
        for kind, data, _ in events:
            if kind == 'block':
                actual_order.append(data['id'])
                if not blocks[data['id']][2] and not ITEMS.search(blocks[data['id']][3]):
                    self.assertEqual(data['html'], blocks[data['id']][3])
            elif kind == 'delta':
                text_parts.setdefault(data['id'], {}).setdefault(data['node'], []).append(data['text'])
        self.assertEqual(actual_order, expected)
        for block_id, nodes in text_parts.items():
            original = VisibleText()
            original.feed(blocks[block_id][3])
            expected_text = ''.join(text for text in original.parts if text.strip())
            self.assertEqual(''.join(''.join(nodes[n]) for n in sorted(nodes)), expected_text)
        self.assertEqual(events[-1][0], 'done')
        self.assertGreater(sum(kind == 'delta' for kind, _, _ in events), 100)

    def test_numeric_data_is_sent_item_by_item_not_in_the_initial_chart_or_table(self):
        source = Path(__file__).with_name('index.html').read_text(encoding='utf-8')
        blocks = {match[1]: match[3] for match in BLOCKS.finditer(source)}
        events = list(report_events(source))
        for block_id in ('metrics', 'metric-notes', 'chart'):
            opening = next(data for kind, data, _ in events if kind == 'block' and data['id'] == block_id)
            self.assertEqual(opening['pending_items'], 4)
            self.assertNotIn('1,280', opening['html'])
            if block_id == 'chart':
                self.assertNotIn('<rect', opening['html'])
                self.assertNotIn('475', opening['html'])
            items = [data for kind, data, _ in events if kind == 'data_item' and data['id'] == block_id]
            self.assertEqual([item['completed'] for item in items], [1, 2, 3, 4])
            self.assertEqual([item['key'] for item in items], [match[1] for match in ITEMS.finditer(blocks[block_id])])
            self.assertEqual([item['html'] for item in items], [match[2] for match in ITEMS.finditer(blocks[block_id])])

    def test_invalid_numeric_item_identity_is_rejected(self):
        for markup in ('<!-- item:a --><td data-stream-item="b">123</td><!-- /item -->',
                       '<!-- item:a --><td data-stream-item="a">1</td><!-- /item --><!-- item:a --><td data-stream-item="a">2</td><!-- /item -->'):
            with self.assertRaises(ValueError):
                data_skeleton(markup)

    def test_incomplete_or_ambiguous_templates_fail_before_streaming(self):
        for source in ('', '<!-- stream:a -->one<!-- /stream --><!-- stream:a -->two<!-- /stream -->'):
            with self.assertRaises(ValueError):
                list(report_events(source))

    def test_report_calculations(self):
        august, september = [270, 260, 310, 330], [220, 285, 300, 475]
        self.assertEqual((sum(august), sum(september)), (1170, 1280))
        self.assertEqual(round((1280 / 1170 - 1) * 100, 1), 9.4)
        self.assertEqual(round((7380 / 7538 - 1) * 100, 1), -2.1)
        self.assertEqual(round((1280 * 7380 - 1170 * 7538) / 10000, 2), 62.69)
        self.assertEqual(round(475 / 1280 * 100, 1), 37.1)
        self.assertEqual((sum(september[:3]), sum(august[:3])), (805, 840))
        self.assertEqual(round(1280 / 86, 1), 14.9)
        self.assertEqual(round(1170 / 78, 1), 15.0)
        self.assertEqual(round((86 / 78 - 1) * 100, 1), 10.3)
        self.assertEqual(september[-1] - august[-1], 145)


if __name__ == '__main__':
    unittest.main()
