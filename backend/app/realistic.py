"""Fictional Aoba sales scenario and reproducible handoff files."""
import csv
from dataclasses import astuple
from io import BytesIO, StringIO
import json
import os
from pathlib import Path

from openpyxl import Workbook

from . import collect, document_render, legal, master_import, owner_documents, sales
from .core import Payment

MONTH, PRIOR, OLDER = "2026-11", "2026-10", "2026-09"
AS_OF = "2026-11-30"
ACTOR = "demo-admin"
ROOT = Path(__file__).resolve().parents[2] / "demo" / "aoba"


def masters():
    owners = [{"id": f"AO{i:02}", "name": f"架空オーナー 青葉{i:02}"} for i in range(1, 31)]
    properties = [{"id": f"AP{i:02}", "name": f"架空・青葉レジデンス{i:02}", "owner_id": f"AO{max(1, i - 1):02}",
                   "fee_rate": 350 + 50 * (i % 7)} for i in range(1, 26)]
    units = []
    for i in range(1, 301):
        building = (i - 1) // 12 + 1
        units.append({"id": f"AU{i:03}", "property_id": f"AP{building:02}", "room": str(101 + (i - 1) % 12),
                      "name": f"架空契約者 青葉{i:03}", "alias": f"アオバ{i:03}",
                      "phone": "" if i % 4 == 0 else f"03-0000-{i:04}" if i % 3 == 2 or i == 13 else f"090-0000-{i:04}",
                      "address": "" if i == 13 else f"架空住所 青葉モデル市 第{building}区画 {i}号",
                      "rent": 57000 + i % 70 * 1000, "common_fee": 2500 + i % 8 * 500, "due_day": 25})
    units[10]["phone"] = "03-0000-0011"
    return {"owners": owners, "properties": properties, "units": units}


def payments(month, units):
    expected = lambda i: units[i - 1]["rent"] + units[i - 1]["common_fee"]
    if month != MONTH:
        omitted = {10, 11, 13, 77} if month == PRIOR else {11}
        return [Payment(f"AB-{month}-{i:03}", f"{month}-24", row["alias"], expected(i))
                for i, row in enumerate(units, 1) if i not in omitted]
    examples = [
        (1, "ｱｵﾊﾞ　００１", expected(1)), (2, "アオバ カゾク（架空）", expected(2)),
        (3, "アオバ003", expected(3) - 15000), (4, "アオバ004", expected(4) + 12000),
        (5, "アオバ005", expected(5)), (6, "アオバ006 複数月分", expected(6) * 2),
        (7, "青葉まとめ 007＋008", expected(7) + expected(8)), (9, "名義不明（架空）", 38400),
    ]
    result = [Payment(f"AB-{month}-{i:03}", f"{month}-24", name, value) for i, name, value in examples]
    result.append(Payment(f"AB-{month}-005-R", f"{month}-24", "アオバ005", expected(5)))
    return result + [Payment(f"AB-{month}-{i:03}", f"{month}-24", row["alias"], expected(i))
                     for i, row in enumerate(units, 1) if i >= 14]


def finance():
    return {"fee": {"kind": "fixed", "value": 18000}, "items": [
        {"kind": "repair", "name": "架空・共用灯交換", "amount": 18500, "reason": "照明器具交換"},
        {"kind": "cleaning", "name": "架空・臨時清掃", "amount": 7200, "reason": "共用廊下"},
        {"kind": "income", "name": "架空・駐輪場収入", "amount": 3600, "reason": "当月分"}]}


def cases():
    base = {"title": "", "seller": "", "buyer": "", "property": "", "price": 32800000, "deposit": 1600000,
            "contract_date": "2026-11-20", "settlement_date": "2026-12-10", "delivery_date": "2026-12-11",
            "area": "72.40㎡", "special": "設備表と鍵の引継ぎを決済時に書面で確認する。",
            "assignee": "demo-accounting", "examiner": "demo-reviewer", "progress": "審査中"}
    return [{**base, "title": f"架空中古マンション {title}", "seller": f"架空売主 青葉売{i}", "buyer": f"架空買主 青葉買{i}",
             "property": f"架空・青葉コート {i}02号室", "location": f"架空住所 青葉モデル市 第{i}街区"}
            for i, title in enumerate(("正常書類", "記載ミス", "外部修正版"), 1)]


def template(kind):
    headings = {
        "contract": ("売買対象・当事者", "代金及び決済", "所有権移転・引渡し"),
        "disclosure": ("物件表示", "取引条件", "説明・確認の記録"),
        "special": ("合意の対象", "設備と引渡しの確認", "追認と確認記録"),
        "amendment": ("原案の特定", "変更後の条件", "確認と引継ぎ"),
    }
    sections = headings[kind]
    parts = [
        ["営業デモ専用・架空案件。実務書式としての利用不可。",
         f"第1条 {sections[0]}", *[f"{legal.FIELDS[key]}：{{{key}}}" for key in ("seller", "buyer", "property", "location", "area")],
         "対象住戸：架空の専有部分と共用部の区分を確認する。", "付属資料：架空の物件状況表、設備表、確認書を想定。"],
        [f"第2条 {sections[1]}", *[f"{legal.FIELDS[key]}：{{{key}}}" for key in ("price", "deposit", "remaining", "contract_date", "settlement_date", "delivery_date")],
         "決済時の確認：代金内訳、鍵、資料の引継ぎ順を確認する。", "書類の差替え・精算予定は案件別に確認する。"],
        [f"第3条 {sections[2]}", "特約：{special}", "担当者：{assignee}", "宅建士：{examiner}",
         "引渡資料：設備表、案内冊子、確認表を照合する。",
         "確認欄：売主役・買主役・担当者役・宅建士役によるデモ確認。",
         "文書の確認履歴はRentFlowの案件画面に記録する。"],
    ]
    return "\n".join(line for part in parts for line in part)


def erroneous(text, index):
    substitutions = {
        "売買価格：32800000": "売買価格：33000000",
        "手付金：1600000": "手付金：1800000",
        "残代金：31200000": "残代金：31350000",
        "契約日：2026-11-20": "契約日：2026-12-13",
        "決済日：2026-12-10": "決済日：2026-12-12",
        "引渡日：2026-12-11": "引渡日：2026-12-09",
        f"売主：架空売主 青葉売{index}": "売主：架空売主 要確認",
        f"買主：架空買主 青葉買{index}": "買主：架空買主 要確認",
        f"物件所在地：架空住所 青葉モデル市 第{index}街区": "物件所在地：架空住所 青葉モデル市 別街区",
        f"物件：架空・青葉コート {index}02号室\n": "",
        "専有面積：72.40㎡": "専有面積：69.20㎡",
    }
    for old, new in substitutions.items():
        text = text.replace(old, new)
    return text + "\n専門家確認事項：設備の補修負担と費用精算の範囲を別途確認。"


def initialize(db, organization):
    db.execute("CREATE TABLE IF NOT EXISTS aoba_initialized (mode TEXT NOT NULL)")
    if db.execute("SELECT 1 FROM aoba_initialized").fetchone():
        return
    mode = os.environ["RENTFLOW_REALISTIC_DEMO"]
    if organization == "kaisol":
        profile = {**owner_documents.DEFAULT, "name": "株式会社青葉不動産（架空）"}
        db.execute("INSERT INTO document_settings VALUES (1,?)", (owner_documents.encode(profile),))
        db.executemany("INSERT INTO legal_templates(kind,body) VALUES (?,?)",
                       [(kind, template(kind)) for kind in legal.KINDS])
        if mode == "loaded":
            catalog = masters()
            for name, rows in catalog.items():
                filename = f"{name}.xlsx"
                preview = master_import.inspect(db, name, filename, rows)
                master_import.commit(db, name, filename, rows, ACTOR, preview["token"])
            for month in sales.months():
                rows = payments(month, catalog["units"])
                event = db.execute("INSERT INTO import_log(filename,month,status,row_count,detail) VALUES (?,?,'accepted',?,'架空の紹介用データ')",
                                   (f"bank-{month}.csv", month, len(rows))).lastrowid
                db.executemany("INSERT INTO payments(id,date,payer,amount,import_id) VALUES (?,?,?,?,?)",
                               ((*astuple(row), event) for row in rows))
                db.execute("INSERT INTO import_operators VALUES (?,?,'csv')", (event, ACTOR))
            config = {**collect.DEFAULT, "deadline_month": MONTH, "deadline": "2026-12-08",
                      "bank": "架空・青葉デモ銀行（振込不要。口座番号の登録なし）"}
            db.execute("INSERT INTO collect_settings VALUES (1,?)", (json.dumps(config, ensure_ascii=False),))
            db.execute("INSERT INTO statement_rules VALUES (?,'property','AP01',?)",
                       (MONTH, owner_documents.encode(finance())))
            seed_cases(db)
    db.execute("INSERT INTO aoba_initialized VALUES (?)", (mode,))


def seed_cases(db):
    for index, data in enumerate(cases(), 1):
        cid = db.execute("INSERT INTO legal_cases(payload,revision) VALUES (?,1)", (legal.pack(data),)).lastrowid
        for kind in legal.KINDS:
            clean = legal.render_template(db, kind, data)
            altered = erroneous(clean, index) if kind == "contract" and index != 1 else clean
            previous = legal.version(db, cid, kind, altered, "架空デモ原案", "demo-accounting", None)
            if kind == "contract" and index == 3:
                from . import legal_extract
                raw = word(legal.KINDS[kind], clean)
                text, state = legal_extract.extract(raw, "docx")
                version = legal.version(db, cid, kind, text, "架空の外部修正版を取り込み", "demo-accounting", previous, origin=previous)
                db.execute("""
                    INSERT INTO legal_originals(case_id,kind,extension,filename,raw,extraction,version_id)
                    VALUES (?,?,'docx','03-contract-returned.docx',?,?,?)
                """, (cid, kind, raw, state, version))


def workbook(headers, rows):
    book = Workbook()
    sheet = book.active
    sheet.append(list(headers))
    for row in rows:
        sheet.append(list(row))
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def csv_bytes(headers, rows):
    stream = StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(headers)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def segments(body):
    parts = []
    for line in body.splitlines():
        if line.startswith(("第2条", "第3条")):
            parts.append([])
        if not parts:
            parts.append([])
        parts[-1].append(line)
    return parts


def word(title, body):
    return document_render.word(title + "（営業デモ専用）", segments(body), paginate=True)


def pdf(title, body):
    return document_render.pdf([(title + "（営業デモ専用）", part, None) for part in segments(body)])


def assets(output=ROOT):
    rental = output / "rental"
    contracts = output / "legal"
    rental.mkdir(parents=True, exist_ok=True)
    contracts.mkdir(parents=True, exist_ok=True)
    catalog = masters()
    for dataset, rows in catalog.items():
        columns = master_import.COLUMNS[dataset]
        (rental / f"{dataset}.xlsx").write_bytes(workbook(columns.values(), ([row[key] for key in columns] for row in rows)))
    for month in (MONTH, PRIOR, OLDER):
        (rental / f"bank-{month}.csv").write_bytes(csv_bytes(
            ("取引番号", "振込日", "振込名義", "振込金額"),
            map(astuple, payments(month, catalog["units"])),
        ))
    duplicate = payments(MONTH, catalog["units"])[0]
    (rental / "bank-reimport.csv").write_bytes(csv_bytes(("id", "date", "payer", "amount"), [astuple(duplicate)]))
    (rental / "cash-ledger.pdf").write_bytes(document_render.pdf([("架空・現金入金控え", [
        "受付番号：AOBA-CASH-011", "入金日：2026-11-25", "戸別ID：AU011",
        "入金額：10,000円", "用途：11月賃料 一部入金", "営業デモ用の架空控えです。紙入力画面から確認してください。"
    ], None)]))
    (rental / "settlement.xlsx").write_bytes(workbook(
        ("対象月", "物件ID", "種別", "項目名", "金額", "摘要"),
        [(MONTH, "AP01", "固定手数料", "管理費", finance()["fee"]["value"], "月額")] +
        [(MONTH, "AP01", item["kind"], item["name"], item["amount"], item["reason"]) for item in finance()["items"]],
    ))
    for index, case in enumerate(cases(), 1):
        for kind, title in legal.KINDS.items():
            values = {**case, "remaining": case["price"] - case["deposit"]}
            clean = template(kind).format_map(values)
            body = erroneous(clean, index) if index != 1 and kind == "contract" else clean
            for extension, render in (("docx", word), ("pdf", pdf)):
                (contracts / f"{index:02}-{kind}.{extension}").write_bytes(render(title, body))
                if index == 3 and kind == "contract":
                    (contracts / f"03-contract-returned.{extension}").write_bytes(render(title, clean))
    (contracts / "cases.json").write_text(json.dumps(cases(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
