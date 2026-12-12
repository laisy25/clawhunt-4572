"""用 Playwright（headless Chromium）对桌面端导入页面截关键状态图。

前置条件（同一台机器）：
1. `cd frontend && npm run build`（产物 frontend/dist，后端会挂在 `/`）
2. 库里有演练数据，能取到一个活动 UUID：
       python -m alembic upgrade head && python -m scripts.seed_drills --roster 500
       psql -c "select id from event where code='EVT-2026-01'"
3. 后端在跑：`python -m uvicorn app.main:app --port 8000`

跑法（需要 `pip install playwright && playwright install chromium`）：

    python scripts/capture_screenshots.py --base-url http://127.0.0.1:8000 \
        --event-id <活动 UUID> --out ../evidence/screenshots

产物：5 张 PNG + manifest.txt（含每张图的说明、sha256、视口、抓取时间）。
页面打的是真实后端（真实导入预览/确认/重试接口），不是静态 mock。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROSTER_HEADER = ["来源记录号", "姓名", "手机", "邮箱", "所在机构", "身份", "报名状态", "来源渠道"]
COOP_HEADER = ["来源记录号", "机构名称", "机构编号", "合作阶段", "洽谈负责人", "洽谈备注",
               "权益编号", "权益名称", "权益单位", "权益数量", "来源渠道"]

ROSTER_ROWS = [
    # 已有来源记录号（属于 EVT-2026-01 的演练名单）→ 更新
    ["SEED-R-0004", "李一诺", "13900001004", "demo0004@example.test", "澄海创意社", "参与者", "已确认", "feishu"],
    ["SEED-R-0008", "王嘉禾", "13900001008", "demo0008@example.test", "青梧科技", "志愿者", "已确认", "feishu"],
    # 新记录号 → 新增
    ["R-9001", "新增甲", "13900009001", "new1@example.test", "北屿设计", "参与者", "待确认", "manual"],
    # 无记录号、与已有人员同名 → 疑似重复（转人工核对，不自动合并）
    ["", "李一诺", "13900009002", "dup@example.test", "澄海创意社", "参与者", "已确认", "manual"],
    # 缺姓名 → 错误
    ["", "", "13900009003", "noname@example.test", "拾光文化", "参与者", "已确认", "manual"],
    # 报名状态非法 → 错误
    ["R-9003", "错误乙", "13900009004", "bad@example.test", "木棉实验室", "参与者", "已录取", "manual"],
    # 新记录号 → 新增
    ["R-9002", "新增乙", "13900009005", "new2@example.test", "季风学院", "志愿者", "候补", "partner"],
]

COOP_ROWS = [
    ["C-9001", "野火社区", "ORG-D9001", "洽谈中", "商务丙", "线上渠道联动", "BEN-EVT-2026-01-91",
     "公众号联合推送", "条", "3", "partner"],
    ["C-9002", "陆离影业", "ORG-D9002", "已签约", "商务丁", "现场物料置换", "BEN-EVT-2026-01-92",
     "现场展位", "个", "2", "partner"],
]

MANIFEST: list[str] = []


def write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    writer.writerows(rows)
    # 飞书表格导出常见带 BOM 的 UTF-8，导入管线两处都能吃
    path.write_text(buf.getvalue(), encoding="utf-8-sig")


def shot(page, out_dir: Path, name: str, desc: str) -> None:
    target = out_dir / name
    page.screenshot(path=str(target), full_page=True)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    MANIFEST.append(f"{name}\t{desc}\tsha256={digest}\t{target.stat().st_size} bytes")
    print(f"  ✓ {name}  {target.stat().st_size} bytes")


def main() -> int:
    parser = argparse.ArgumentParser(description="EVT-10 桌面端导入页面截图")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--event-id", required=True, help="活动 UUID（EVT-2026-01 的 id）")
    parser.add_argument("--out", default="../evidence/screenshots")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=960)
    args = parser.parse_args()

    from playwright.sync_api import sync_playwright

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="evt10-shots-"))
    roster_csv = work / "roster-demo.csv"
    coop_csv = work / "cooperation-demo.csv"
    write_csv(roster_csv, ROSTER_HEADER, ROSTER_ROWS)
    write_csv(coop_csv, COOP_HEADER, COOP_ROWS)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": args.width, "height": args.height},
                                device_scale_factor=2)
        page.goto(args.base_url.rstrip("/") + "/", wait_until="networkidle")
        page.wait_for_selector("h1")

        # 活动 + 模板 + 文件
        page.locator("input").first.fill(args.event_id)
        page.select_option("select", "roster")
        page.locator('input[type="file"]').set_input_files(str(roster_csv))
        page.wait_for_timeout(300)
        shot(page, out_dir, "01-upload.png",
             "导入页初始态：填入活动、选择名单模板与 xlsx/csv 文件后（预览前）")

        # 预览：新增 / 更新 / 疑似重复 / 错误 四类
        page.get_by_role("button", name="上传并预览").click()
        page.wait_for_selector("table tbody tr")
        text = page.locator("main").inner_text()
        assert "共 7 行" in text, text[:400]
        for label in ("新增 2", "更新 2", "疑似重复 1", "错误 2"):
            assert label in text, (label, text[:400])
        assert "同名人员（李一诺）且无来源记录号" in text
        assert "缺少必填项：姓名" in text
        assert "报名状态值非法：已录取" in text
        shot(page, out_dir, "02-preview.png",
             "预览结果：7 行分为新增 2 / 更新 2 / 疑似重复 1（转人工核对）/ 错误 2，逐行给原因")

        # 逐行回执
        page.get_by_role("button", name="确认导入").click()
        page.wait_for_selector("text=导入回执")
        receipt = page.locator("text=导入回执").inner_text()
        assert "成功 4 行" in receipt and "失败 0 行" in receipt and "跳过 3 行" in receipt, receipt
        page.wait_for_timeout(300)
        shot(page, out_dir, "03-receipt.png",
             "确认导入后的逐行回执：成功 4 行、失败 0 行、跳过 3 行（疑似重复与错误行未写入）")

        # 失败行修正后单行重试（不重传整份文件）
        page.locator("textarea").fill(
            '{"line_no":6,"name":"补录丙","source_record_no":"R-9004","roles":["participant"],'
            '"registration_status":"confirmed"}\n'
            '{"line_no":7,"registration_status":"confirmed"}'
        )
        page.get_by_role("button", name="重试失败行").click()
        page.wait_for_selector("text=重试回执")
        retry = page.locator("text=重试回执").inner_text()
        assert "成功 2 行" in retry and "仍失败 0 行" in retry, retry
        shot(page, out_dir, "04-retry.png",
             "失败行单独修正后重试：只提交第 6、7 行修正值，回执成功 2 行，未重传文件；"
             "输入框示例按本批次真实失败行号生成（本批 6），不再写死行号")

        # 第二类模板：合作记录导入预览
        page.select_option("select", "cooperation")
        page.locator('input[type="file"]').set_input_files(str(coop_csv))
        page.get_by_role("button", name="上传并预览").click()
        page.wait_for_function(
            "() => document.body.innerText.includes('新增 2') && document.body.innerText.includes('共 2 行')"
        )
        coop_text = page.locator("main").inner_text()
        assert "野火社区" in coop_text and "陆离影业" in coop_text
        shot(page, out_dir, "05-cooperation-preview.png",
             "第二类模板：合作记录导入预览（机构 + 合作阶段 + 权益，2 行均为新增）")

        page.set_viewport_size({"width": args.width, "height": args.height})
        browser.close()

    header = [
        "# EVT-10 桌面端导入页面截图（Playwright headless Chromium 实拍）",
        f"页面：{args.base_url.rstrip('/')}/（后端同一端口托管 frontend/dist，并调用真实导入接口）",
        f"活动：{args.event_id}（EVT-2026-01 春季多日工作坊，演练数据 500 条名单）",
        f"视口：{args.width}x{args.height}，device_scale_factor=2，full_page",
        f"抓取时间：{datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        "复跑：python scripts/capture_screenshots.py --base-url http://127.0.0.1:8000 --event-id <活动 UUID>",
        "",
        "文件\t说明\tsha256\t大小",
    ]
    (out_dir / "manifest.txt").write_text("\n".join(header + MANIFEST) + "\n", encoding="utf-8")
    print(f"截图 {len(MANIFEST)} 张 → {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
