#!/usr/bin/env python3
"""每天抓淡水信用合作社牌告利率並更新 index.html（含資料更新日期，無異動也更新）；失敗不寫檔。"""
import html as htmlmod
import pathlib
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

URL = "https://tsc.scu.org.tw/tscm042.shtml"
ROOT = pathlib.Path(__file__).resolve().parent.parent
INDEX = ROOT / "index.html"


def fetch():
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
    for enc in ("big5", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("big5", errors="strict")


def parse(page):
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
    m = re.search(r"生效日期：\s*(\d+)年(\d+)月(\d+)日", plain)
    if not m:
        raise ValueError("找不到生效日期")
    effective = f"{int(m.group(1))}/{int(m.group(2)):02d}/{int(m.group(3)):02d}"
    rows = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, flags=re.S | re.I):
        cells = [htmlmod.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                 for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S | re.I)]
        cells = [re.sub(r"\s+", " ", c) for c in cells if c.strip()]
        if cells:
            rows.append(cells)
    demand, term, saving = {}, {}, {}
    section = None
    for cells in rows:
        head = cells[0]
        if head == "定期存款":
            section = term
            cells = cells[1:]
        elif head == "定期儲蓄存款":
            section = saving
            cells = cells[1:]
        elif head in ("活期存款", "活期儲蓄存款", "薪資轉帳優惠利率", "證券戶存款利率"):
            demand[head] = float(cells[1])
            continue
        elif head in ("支票存款", "【利率】", "【類別】") or head.startswith(("基準利率", "定儲指數", "基本放款")):
            continue
        if section is not None and len(cells) >= 3:
            label, fixed, floating = cells[0], cells[1], cells[2]
            section[label] = (None if fixed == "-" else float(fixed), float(floating))
    for k in ("活期存款", "活期儲蓄存款", "薪資轉帳優惠利率", "證券戶存款利率"):
        if k not in demand:
            raise ValueError(f"缺 {k}")
    for label in ("1個月", "3個月", "6個月", "9個月", "一年期", "13個月", "14個月", "二年期", "三年期",
                  "14個月(大額壹百萬)", "14個月(大額伍百萬)", "14個月(大額壹仟萬)"):
        if label not in term:
            raise ValueError(f"定期缺 {label}")
    for label in ("一年期", "13個月", "14個月", "二年期", "三年期"):
        if label not in saving:
            raise ValueError(f"定儲缺 {label}")
    for group in (("1個月", "2個月"), ("3個月", "4個月", "5個月"),
                  ("6個月", "7個月", "8個月"), ("9個月", "10個月", "11個月")):
        if len({term[g] for g in group}) != 1:
            raise ValueError(f"分組利率不一致 {group}")
    all_rates = list(demand.values()) + [v for pair in list(term.values()) + list(saving.values()) for v in pair if v]
    if not all(0 < r < 10 for r in all_rates):
        raise ValueError("利率數值異常")
    return effective, demand, term, saving


def js_block(effective, demand, term, saving):
    def pair(label, months, key, src):
        f, fl = src[key]
        return f'      {{label:"{label}", months:[{months}], fixed:{f:.3f}, floating:{fl:.3f}}}'
    today = datetime.now(timezone(timedelta(hours=8))).strftime("%Y/%m/%d")
    lines = [
        "  /* 淡水信用合作社牌告利率（年息 %）",
        f"     來源：{URL}",
        "     更新利率時只改下面兩個日期，頁尾自動帶入（格式各自保留、不統一） */",
        f'  var RATE_EFFECTIVE = "{effective}";',
        f'  var LAST_SYNC = "{today}";',
        "  var DEMAND = [",
        '    {id:"checking",name:"支票存款", rate:null},',
        f'    {{id:"demand",  name:"活期存款", rate:{demand["活期存款"]:.3f}}},',
        f'    {{id:"savingD", name:"活期儲蓄", rate:{demand["活期儲蓄存款"]:.3f}}},',
        f'    {{id:"salary",  name:"薪資轉帳", rate:{demand["薪資轉帳優惠利率"]:.3f}}},',
        f'    {{id:"stock",   name:"證券戶",   rate:{demand["證券戶存款利率"]:.3f}}}',
        "  ];",
        "  var LARGE = [",
    ]
    for label, short, key, minimum in (
            ("大額14月・100萬", "100萬", "14個月(大額壹百萬)", 1000000),
            ("大額14月・500萬", "500萬", "14個月(大額伍百萬)", 5000000),
            ("大額14月・1,000萬", "1,000萬", "14個月(大額壹仟萬)", 10000000)):
        lines.append(f'    {{label:"{label}", short:"{short}", months:[14], fixed:null, floating:{term[key][1]:.3f}, min:{minimum}}},')
    lines[-1] = lines[-1].rstrip(",")
    lines += ["  ];", "  var TERMS = {", "    term: ["]
    term_items = [("1–2月", "1,2", "1個月"), ("3–5月", "3,4,5", "3個月"),
                  ("6–8月", "6,7,8", "6個月"), ("9–11月", "9,10,11", "9個月"),
                  ("一年", "12", "一年期"), ("13月", "13", "13個月"),
                  ("14月", "14", "14個月"), ("二年", "24", "二年期"), ("三年", "36", "三年期")]
    lines += [pair(*it, term) + "," for it in term_items]
    lines[-1] = lines[-1].rstrip(",")
    lines += ["    ],", "    saving: ["]
    saving_items = [("一年", "12", "一年期"), ("13月", "13", "13個月"),
                    ("14月", "14", "14個月"), ("二年", "24", "二年期"), ("三年", "36", "三年期")]
    lines += [pair(*it, saving) + "," for it in saving_items]
    lines[-1] = lines[-1].rstrip(",")
    lines += ["    ]", "  };"]
    return "\n".join(lines)


def main():
    try:
        effective, demand, term, saving = parse(fetch())
    except Exception as e:
        print(f"抓取/解析失敗，不寫檔：{e}", file=sys.stderr)
        return 1
    old = INDEX.read_text(encoding="utf-8")
    pattern = re.compile(r"  /\* 淡水信用合作社牌告利率.*?^  \};", flags=re.S | re.M)
    if not pattern.search(old):
        print("index.html 找不到利率區塊，不寫檔", file=sys.stderr)
        return 1
    new = pattern.sub(lambda _: js_block(effective, demand, term, saving), old, count=1)
    new = re.sub(r"利率生效：[^・<]+", f"利率生效：{effective}", new, count=1)
    today = datetime.now(timezone(timedelta(hours=8))).strftime("%Y/%m/%d")
    new = re.sub(r"資料更新：\d{4}/\d{2}/\d{2}", f"資料更新：{today}", new, count=1)
    if new == old:
        print(f"無異動（生效日 {effective}，資料更新 {today}），不寫檔")
        return 0
    INDEX.write_text(new, encoding="utf-8")
    print(f"已更新（生效日 {effective}，資料更新 {today}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
