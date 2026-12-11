"""Generate only fictional public showcase data, without a database or network."""

import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/api"))
from app.domain.retrieval.lexical import lexical_scores


def generate():
    # Each citation resolves to one numbered paragraph in the bundled document.
    documents = [
        ("KB-01", "出口订单交接规范", "销售运营", [
            "订单确认后，销售应在两个工作日内提交交接单，注明产品、数量、目的港和承诺发运日期。",
            "出口交接单需要附商业发票、装箱清单及客户确认的规格单。缺少规格单时暂停发运。",
            "变更目的港需要销售与物流共同确认，并在交接单中记录变更时间。"]),
        ("KB-02", "物流异常与签收指引", "物流调度", [
            "运输延误超过两个工作日，调度应创建异常记录并通知销售。记录预计到港日期和承运方反馈。",
            "货物签收后一个工作日内归档签收凭证，并回填订单号和运单号。",
            "部分签收的批次应分开登记实收数量；剩余数量继续保留在途状态。"]),
        ("KB-03", "销售指标口径说明", "经营分析", [
            "销售额按订单日期统计，以人民币计价，计算方式为销售数量乘以单价。运费独立核算。",
            "销售订单数按订单号去重。已签收数量只统计已签收运单；同一订单可以分批发运。",
            "月度分析按自然月汇总。展示台的销售、物流及外贸明细共享同一批模拟订单。"]),
        ("KB-04", "外贸线索复核手册", "外贸运营", [
            "外贸采购线索先按目的地和产品筛选，再核对订单批次和公开样本的计量单位。",
            "采购重量以吨记录。不同市场的样本量应分别统计，不能由单笔采购推断全年需求。",
            "演示贸易记录由模拟出口订单生成，交易发生日期取订单确认日。"]),
        ("KB-05", "经营月报核验指引", "报告治理", [
            "经营月报应列明统计期间、数据截止日和来源版本。销售按订单日汇总，物流按发运日汇总。",
            "报告生成前核对金额单位、记录数和期间。报告同时交付业务发现、异常跟进和数据限制。",
            "尚未到期或仍在途的批次需单列。缺少签收日期时不得将计划到货日当成实际签收日。"]),
        ("KB-06", "资料分级与发布指引", "报告治理", [
            "模拟经营数据只供演示。含客户名称明细的正式报告依照授权范围交付。",
            "业务事实应引用已发布版本。发现快照结构变化或缺少期间时，应确认后再生成正式报告。",
            "初稿必须保留核对说明和证据引用。正式发布由负责人确认，历史版本可以回查。"]),
    ]
    docs = [
        dict(id=key, title=title, team=team, paragraphs=paras,
             kb="demo-reporting" if team == "报告治理" else "demo-trade")
        for key, title, team, paras in documents
    ]
    passages = [(doc["id"], i, p) for doc in docs for i, p in enumerate(doc["paragraphs"])]
    suggestions = []
    for question in ["出口交接单需要哪些材料？", "运输延误怎么处理？", "销售额如何计算？", "外贸采购线索怎么筛选？"]:
        scores = lexical_scores(question, [p for _, _, p in passages])
        best = max(range(len(scores)), key=scores.__getitem__)
        assert scores[best] > 0
        doc_id, index, _ = passages[best]
        suggestions.append(dict(question=question, docId=doc_id, paragraph=index))
    buyers = [("青屿制造", "中国", "苏州"), ("Atlas 样本商行", "新加坡", "新加坡港"),
              ("北岸包装", "中国", "宁波"), ("Sora 样本商社", "日本", "大阪港"),
              ("Luma 样本公司", "越南", "海防港"), ("湾桥材料", "中国", "杭州")]
    products = [("PP 注塑料", 7250), ("PP 编织制品", 9600), ("PE 薄膜料", 8120), ("ABS 通用料", 10800)]
    orders, shipments, trades = [], [], []
    until = date(2025, 12, 31)
    for month in range(1, 13):
        for n in range(25 + month % 7):
            i = len(orders)
            buyer, market, port = buyers[(n + month) % len(buyers)]
            product, price = products[(n + month // 2) % len(products)]
            quantity = 12 + (n * 7 + month * 3) % 46
            placed = date(2025, month, 1 + (n * 5 + month) % 28)
            order_id = f"DEMO-S{i + 1:03}"
            orders.append(dict(id=order_id, date=str(placed), buyer=buyer, market=market,
                               product=product, tonnes=quantity, unitPrice=price, amount=quantity * price))
            batches = [quantity] if i % 4 else [quantity // 2, quantity - quantity // 2]
            for batch, tonnes in enumerate(batches):
                shipped = placed + timedelta(days=1 + batch * 3)
                arrival = shipped + timedelta(days=3 if market == "中国" else 12)
                state = "待发运" if shipped > until else "已签收" if arrival <= until else "在途"
                shipments.append(dict(id=f"DEMO-L{len(shipments) + 1:03}", orderId=order_id,
                                      port=port, tonnes=tonnes, depart=str(shipped), arrival=str(arrival), status=state))
            if market != "中国":
                trades.append(dict(id=f"DEMO-T{len(trades) + 1:03}", orderId=order_id,
                                   market=market, port=port, buyer=buyer, product=product,
                                   date=str(placed), tonnes=quantity))
    scenarios = [
        dict(id="cross-library", label="跨库知识问答",
             question="运输延误超过两天怎么处理？经营月报里又该怎么记录？"),
        dict(id="quarter-report", label="多 Agent 生成报告",
             question="汇总 2025 年第四季度销售和发运，参考月报指引生成经营报告。"),
        dict(id="sales-comparison", label="业务指标比较",
             question="比较 2025 年第三季度和第四季度的销售额，说明指标口径。"),
        dict(id="missing-period", label="缺少期间时先澄清",
             question="帮我查一下销售额。"),
    ]
    orders.sort(key=lambda row: (row["date"], row["id"]))
    shipments.sort(key=lambda row: (row["depart"], row["id"]))
    trades.sort(key=lambda row: (row["date"], row["id"]))
    return dict(asOf=str(until), documents=docs, questions=suggestions, scenarios=scenarios,
                orders=orders, shipments=shipments, trades=trades)


if __name__ == "__main__":
    data = generate()
    for order in data["orders"]:
        assert order["amount"] == order["tonnes"] * order["unitPrice"]
        assert sum(s["tonnes"] for s in data["shipments"] if s["orderId"] == order["id"]) == order["tonnes"]
    target = ROOT / "apps/web/showcase/trade-sample.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print({key: len(data[key]) for key in ("documents", "orders", "shipments", "trades")})
