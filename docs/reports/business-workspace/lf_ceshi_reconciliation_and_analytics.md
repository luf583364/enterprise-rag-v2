# LF_CESHI 双库对账与描述性分析验证报告

日期：2026-07-14
范围：销售库 `172.16.1.107/diss2` 的 `DISSUSER.LF_CESHI`；物流库
`172.16.1.105/dheexp` 的 `EXPUSER.LF_CESHI`。

## 1. 安全边界

- 凭据仅从仓库 `.env` 的 `SALES_DB_*` / `EXPRESS_DB_*` 变量读取，未写入代码、报告或命令输出。
- 表、主机、服务名与所有动态标识符均使用固定白名单；拒绝 `SYS` / `SYSTEM` 账号。
- `probe`、`schema`、`profile`、`plan`、`analytics` 全部执行 `SET TRANSACTION READ ONLY`。
- `apply` 必须同时提供确认词、两侧完整键多重集 SHA-256 和 eligible-key SHA-256；任一
  指纹不一致立即回滚。
- 两库删减使用 Oracle two-phase commit；提交前重新读取两边键集合并检查非空、唯一、完全一致。
- 未执行 `DROP COLUMN`，未修改 `.env`，未输出订单号、姓名、地址、电话等明细值。

实现入口：`scripts/reconcile_lu_lf_test_tables.py`。

## 2. 关联关系核实

候选字段全组合比对后，唯一存在有效交集的关系为：

```text
sales.ORDERNUM = logistics.ORDERNUMS（去除首尾空白后的精确匹配）
```

`ORDERID` 与物流侧 `EXPRESSORDERID`、`EXPRESSNUM`、`ORDERAPPLYID`、`ORDERNUMS`
均无交集；`ORDERNUM` 与其余物流候选字段也无交集。因此未使用同名字段猜测关联。

严格保留规则：关联键必须非空，且在两张表中都恰好出现一次。零匹配、重复匹配、复合
`ORDERNUMS` 均不满足一一对应要求，整组舍弃。

## 3. 删减记录

| 项目 | 销售表 | 物流表 |
|---|---:|---:|
| 删减前行数 | 38,142 | 179,019 |
| 删除行数 | 23,943 | 164,820 |
| 删减后行数 | 14,199 | 14,199 |
| 删减后非空唯一键 | 14,199 | 14,199 |
| 未匹配行 | 0 | 0 |
| 重复关联键 | 0 | 0 |

删减前精确交集为 27,331 个订单号，其中 13,132 个键因物流侧重复而不满足一一对应；
最终保留 14,199 对。提交后两边 key multiset SHA-256 均为
`258ca0e17b286cca67b9f357a778325f3e14e7ef109f6731a74bc5a9274b1a3c`，eligible-key
集合 SHA-256 为
`3723adc80896ee279a407de6f5ba4a2b09829467a3fc427a2aa92104c0781d43`。

提交后再次执行 `plan`，计划删除数量为两边各 `0`；再次执行 `profile`，精确交集、单 token
匹配数及两侧行数均为 `14,199`，证明操作幂等目标已经达到。

## 4. 空列处理

删减前没有整列全空字段。删减后的保留数据中出现以下整列全空字段，测试映射应排除，
但本次没有物理删除列：

- 销售：`ORDERSIGNEDPATH`
- 物流：`PRODUCTSIZE`、`STPAYSTATE`、`ISSENDERCONFIRMED`、`ORDERTYPE`、
  `STPAYFEE`、`PALLETTYPE`、`BATCHNO`、`OUTHOUSECHECK`、`PAYERTYPE`

## 5. 描述性分析对拍

口径：销售 `ORDERDATE` 在 `[2018-01-01, 2023-01-01)`，候选业务规则
`ORDERSTATE=5 -> completed`。该状态语义仍需业主确认；金额和数量均用 `Decimal` 计算，
客单价由 `SUM(REALTOTALPRICE) / COUNT(order)` 派生。

| 年份 | 完成订单数 | 销售额 | 客单价 | 物流吨数 | 运费 |
|---|---:|---:|---:|---:|---:|
| 2018 | 4,647 | 1,424,450,102 | 306,531.12 | 124,185 | 9,995,398 |
| 2019 | 8,241 | 2,299,145,758 | 278,988.69 | 218,449 | 16,055,715 |
| 2020 | 847 | 182,188,180 | 215,098.21 | 23,026 | 1,716,860 |

2020 月度完成订单仅覆盖 1–4 月；销售额依次为 `106,729,710`、`54,964,660`、
`16,354,310`、`4,139,500`。Python 成对聚合与 Oracle 直接 SQL 的年度订单数和销售额
逐项完全一致（`direct_sql_matches_python=true`）。

### 数据一致性与质量

- 2018–2022 范围内成对数据 13,736 行，物流缺失 0。
- `SELLERENTERPRISEID`：13,736 行一致，0 行不一致或缺失。
- `SHOPID`：13,735 行一致，1 行不一致。
- 负销售额、负运费、负物流吨数均为 0。
- 物流 `ADDTIME < ORDERDATE` 为 0。
- 1 行 `SENDDATE` 早于 2000 年，应在使用发货日期做时效分析时拒绝或单独标记。
- 匹配数据的销售日期范围为 2017-11-01 至 2020-08-17；因此这份测试表不能验证
  2021–2022 年分析，不能把“无结果”解释成那两年真实无销售。

## 6. 可靠性结论

在当前一一对应测试样本和冻结口径下，确定性描述性计算是可靠的：关联完整、年度聚合可重复、
Python 与 Oracle 直算完全一致。仍不能宣称生产端到端分析已经可靠，原因有三点：

1. `ORDERSTATE=5` 是否等价于“已完成”仍属于待业主确认的业务语义。
2. `SHOPID` 有 1 条跨库不一致，`SENDDATE` 有 1 条明显异常；涉及店铺或发货时效的分析必须暴露限制。
3. 应用当前若仍绑定 Smoke Dataset，则前端展示并非这两张 Oracle 测试表的结果；生产绑定需走既定
   Database Analytics Readiness Gate，不能通过本次测试表删减静默启用。

结论分级：**计算内核可靠；该测试数据可用于 2018–2020 销售/物流描述性验证；生产数据绑定与
2021–2022 覆盖尚未就绪。**

## 7. 复现命令

```powershell
apps/api/.venv/Scripts/python.exe scripts/reconcile_lu_lf_test_tables.py probe
apps/api/.venv/Scripts/python.exe scripts/reconcile_lu_lf_test_tables.py schema
apps/api/.venv/Scripts/python.exe scripts/reconcile_lu_lf_test_tables.py profile
apps/api/.venv/Scripts/python.exe scripts/reconcile_lu_lf_test_tables.py plan
apps/api/.venv/Scripts/python.exe scripts/reconcile_lu_lf_test_tables.py analytics
```

`apply` 命令有意不写入报告，避免复制粘贴误执行；脚本自身要求确认词与本次 dry-run 的三项指纹。
