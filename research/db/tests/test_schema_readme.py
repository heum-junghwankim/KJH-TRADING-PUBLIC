"""README 열 사전 = schema.py 생성물 (한 곳 정의)."""
import os
import re

import schema as SC

README = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'README.md')


def test_readme_dictionary_in_sync():
    txt = open(README, encoding='utf-8').read()
    m = re.search(r'<!-- BEGIN DICT -->\n(.*?)\n<!-- END DICT -->', txt, re.S)
    assert m, 'README 에 DICT 마커 없음'
    assert m.group(1).strip() == SC.readme_dictionary().strip(), '`python research/db/schema.py --sync-readme` 실행 필요'
