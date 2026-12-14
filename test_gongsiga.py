""".venv/bin/python -m unittest -v
인터넷 연결이 없으면 Live 시험은 건너뜁니다 (GONGSIGA_OFFLINE=1)."""
import os
import unittest

import gongsiga as g


class Offline(unittest.TestCase):
    def test_parse_jibun(self):
        self.assertEqual(g.parse_jibun("경기도 하남시 덕풍동 469-8"), ("덕풍동", "0", 469, 8))
        self.assertEqual(g.parse_jibun("영주시 조와동 산 12-3번지"), ("조와동", "1", 12, 3))
        self.assertEqual(g.parse_jibun("충주시 교현동 510"), ("교현동", "0", 510, 0))
        self.assertIsNone(g.parse_jibun("경기도 하남시 대성로 313-1"))

    def test_split_jibun(self):
        self.assertEqual(g.split_jibun("469-8"), ("0", 469, 8))
        self.assertEqual(g.split_jibun("산12"), ("1", 12, 0))
        with self.assertRaises(g.GongsigaError):
            g.split_jibun("abc")

    def test_names(self):
        p = {"bjd": "4145010800", "san": "0", "bun": 469, "ji": 8,
             "sido": "경기도", "sgg": "하남시", "emd": "덕풍동"}
        self.assertEqual(g.names(p, "경기도 하남시 덕풍동 469-8"), ("경기하남_덕풍동469", "하남_덕풍동469-8"))
        p2 = {"bjd": "4128110100", "san": "0", "bun": 970, "ji": 0,
              "sido": "경기도", "sgg": "고양시 덕양구", "emd": "화정동"}
        self.assertEqual(g.names(p2, "")[0], "경기고양_화정동970")
        p3 = {"bjd": "4145010800", "san": "0", "bun": 469, "ji": 36, "sido": "", "sgg": "", "emd": ""}
        self.assertEqual(g.names(p3, "경기도 하남시 덕풍동 469-36"), ("경기하남_덕풍동469", "하남_덕풍동469-36"))


@unittest.skipIf(os.environ.get("GONGSIGA_OFFLINE"), "오프라인")
class Live(unittest.TestCase):
    """실제 사이트에서 조회하고 [인쇄] 창을 PDF로 저장한다 (설치된 Chrome 필요)."""

    def test_print_known_parcel(self):
        import tempfile
        from pathlib import Path
        p = g.parcel_from_bjd("4145010800", "469-8")
        with tempfile.TemporaryDirectory() as d:
            pdf = Path(d) / "t.pdf"
            got = g.print_from_site(g.site_codes(p), p, pdf, show=False, header_footer=True)
            self.assertTrue(pdf.exists() and pdf.stat().st_size > 10000)
        self.assertEqual(got["area"], "경기도 하남시 덕풍동 469-8")
        self.assertEqual(len(got["rows"]), got["total"])
        y2026 = [r for r in got["rows"] if r[0] == "2026"][0]
        self.assertEqual(y2026[3], "3,863,000 원/㎡")
        self.assertEqual(y2026[5], "20260123")


if __name__ == "__main__":
    unittest.main()
