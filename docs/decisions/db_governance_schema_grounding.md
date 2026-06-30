# DB governance — real-schema grounding + Codex handoff (P3→P4)

> Companion to [db_governance_plan.md](db_governance_plan.md). That doc fixed the
> staged Governed NL2Query design with **placeholder** (V1 testlink/products)
> catalog seeds. This doc replaces the placeholders with the **real production
> Oracle schema** (discovered live 2026-06-30) and hands Codex a precise build
> list to complete the layered design within the existing contracts.
>
> Division of labor: Claude curated the exposable columns + the catalog/policy
> contracts below (owner-confirmable business truth). **Codex implements** the
> code changes (slots, query types, Oracle-dialect SQL, wiring, tests) inside
> these contracts. Do not invent new columns or free-form SQL.

## 0. Real schema facts (live-verified, not assumed)

Two **Oracle 11.2.0.4** business DBs (thick client / Instant Client 19 required;
thin mode unsupported). Runtime config: `apps/api/config/application.local.yaml`
slots `sales_db` / `express_db` (driver `oracle+oracledb`).

| | sales (`172.16.1.107/diss2`, schema `DISSUSER`) | express (`172.16.1.105/dheexp`, schema `EXPUSER`) |
|---|---|---|
| Order table | `OR_ORDER` (79 cols, 38,142 rows) | `EP_EXPRESSORDER` (103 cols, 179,019 rows) |
| Order-number col | `ORDERNUM` e.g. `RD0001907080038` (**`RD`**+13 digits) | `EXPRESSNUM` e.g. `EP1971811080110` (**`EP`**+digits) |
| Cross-link | — | `ORDERNUMS` holds the linked sales `RD…` order |
| Status col | `ORDERSTATE` ∈ {-1,0..7} (5 dominant ≈ 36661) | `STATE` ∈ {-1,0..9} (8 dominant ≈ 158659) |
| Pay status | `PAYSTATE` ∈ {0,4,5,6} | `PAYSTATE` / `STPAYSTATE` |
| Date col (for ranges) | `ORDERDATE` (下单) | `ADDTIME` (下单, non-null all rows) |

> ⚠️ Status enum meanings (5=?, 8=?) are **owner business truth** — not yet
> decoded. Catalog returns the raw code until the owner supplies a code→label map.
> NB: `diss2.OR_ORDER` is an **old snapshot** (data ends 2022-06); the real
> 2024-2026 sales prod is on a different server (per owner). Wire the catalog to
> whichever server the owner points `sales_db` at; the column contract is the same.

## 1. Schema Registry — curated exposable columns

From the 47 (OR_ORDER) / 86 (EP_EXPRESSORDER) non-junk columns (after dropping
empty+constant columns; see the LF_CESHI cleanup), only the user-facing subset
below may be exposed. Everything not listed = **internal, never exposed** (PKs,
foreign-key ids, file paths, internal flags, staff/audit fields, fee internals).

### 1.1 OR_ORDER (sales) — exposable
**Public (safe to return):**
`ORDERNUM`(订单号), `ORDERSTATE`(订单状态), `ORDERTYPE`(订单类型), `ORDERDATE`(下单时间),
`PAYSTATE`(付款状态), `PAYDATE`(付款时间), `FINISHDATE`(完成时间), `ORDERENDDATE`(订单结束),
`ESTIMATEDSENDDATESTART`/`ESTIMATEDSENDDATEEND`(预计发货起/止), `USERNAME`(买家),
`BUYCOMPANYNAME`(买方公司), `SHOPNAME`(店铺), `SELLERCOMPANYNAME`(卖方公司), `SHIPTO`(收货人),
`ORDERSIGNSTATE`(签约状态), `RETURNSTATE`(退货状态)

**Sensitive (mask by default / role-gated — `sensitive_fields`):**
`CELLPHONE`(收货电话), `MEMBERMOBILE`(会员手机), `SELLERPHONE`(卖家电话),
`TOTALAMOUNT`(订单总额), `REALTOTALPRICE`(实付金额)

**Drop / never expose (24):** ORDERID, MEMBERID, MEENTERPRISEID, SHOPID,
SELLERENTERPRISEID, SALEAREAID, CONTRACTID, ISLIMITBUY, CLOSETYPE, PRICETYPE,
APPLYCLOSETYPE, ISAPPLYCANCEL, RECORDSTATE, BUYDEPOSITSTATE, ORDERSIGNEDPATH,
ORDERCONTRACTPATH, USERREMARK, COUPONPRICE, HANDPRICE, TRADINGFEECOUPONPRICE,
REALTRADINGFEE, SELLERSIGNTIME, ORDERSIGNENDDATE, ISEVALUATE, SELLERCONTACT

### 1.2 EP_EXPRESSORDER (express) — exposable
**Public:**
`EXPRESSNUM`(运单号), `ORDERNUMS`(关联销售订单号), `STATE`(运单状态), `ADDTIME`(下单时间),
`DISPATCHTIME`(派车时间), `PICKDATE`(提货日期), `SCHEDDATE`(计划日期), `DELIVERYTIME`(送达时间),
`LEAVEHOUSEDATE`(出库时间), `FINISHTIME`(完成时间), `TRANSPORTTONNE`(运输吨数), `PRODUCTS`(产品),
`CATEGORIENAMES`(品类), `PRODUCTSIZE`(规格), `TRANSTYPE`(运输方式), `VEHICLETYPE`(车型),
`EXPCOMPANY`(物流公司), `PROVINCENAME`/`CITYNAME`/`COUNTYNAME`(目的地省/市/县),
`ACCEPTCOMPANY`(收货公司), `SENDERCOMPANY`(发货公司), `HOUSEPROVINCENAME`/`HOUSECITYNAME`/`HOUSECOUNTYNAME`(提货地省/市/县),
`HOUSEADDRESS`(提货地址), `HOUSEPERSON`(提货联系人), `SENDER`(发货人), `PAYSTATE`(付款状态)

**Sensitive (mask / role-gated):**
`CELLPHONE`(收货电话), `SENDERPHONE`/`SENDERMOBILE`(发货电话), `PERSONMOBILE`(联系手机),
`ADDRESS`(收货详址), `SHIPTO`(收货人), `FREIGHT`(运费), `UNITPRICE`(单价)

**Drop / never expose:** all `*ID` (EXPRESSORDERID, ORDERAPPLYID, CATEGORIEIDS,
SHOPID, HOUSEID, SENDERCOMPANYID, SELLERENTERPRISEID, EXPCOMPANYID,
CONFIRMMEMBERID, OPERATEUSERID, RANGEID, PRICEID), all `IS*`/check flags
(ISPRINTPICK, ISPRINTSEND, ISAUTO, ISCONFIRMED, ISSENDERCONFIRMED, OUTHOUSECHECK),
HOUSEDELIVERTYPE, PALLETTYPE, PAYERTYPE, ORDERTYPE, SOURCE, staff/audit
(DISPATCHER, CHECKER, MODIFIER, MODIFYTIME, CHECKSTATE, CHECKTIME) and remark
fields (DISPATCHREMARK, CHECKOPINION, PRODUCTREMARK, REMARK), all `*CODE`
(PROVINCECODE/CITYCODE/COUNTYCODE/PORTCODE/HOUSE*CODE), PORTNAME, QRCODE, BATCHNO,
SENDERQQ, EXPFREIGHT, STPAYFEE, STPAYSTATE, SENDDATE.

## 1.3 Enum / code dictionaries (owner business truth — applied at Result DTO layer)

Status columns store integer codes, not labels. The code→label map is **applied
at the Result DTO / formatting layer** (declarative dict keyed by table.column),
**never** baked into catalog SQL — so labels can change without touching SQL, and
the raw code still flows for logic. The answer layer renders the label.

**`OR_ORDER.ORDERSTATE` — owner-provided 2026-06-30 (from system enum):**

| code | label | | code | label |
|---|---|---|---|---|
| -1 | 交易取消(确认未通过) | | 4 | 已定流向 |
| 0 | 待确认 | | 5 | 已完结 |
| 1 | 签约中 | | 6 | 交易取消 |
| 2 | 待付款 | | 7 | 订单锁定 |
| 3 | 待定流向 | | | |

(Sanity-checks vs live data: 5=已完结 is dominant ≈36,661; -1 rare ≈5. ✓)

**Owner-provided + live-verified 2026-06-30** (distributions cross-checked):
- `OR_ORDER.ORDERTYPE` (EnumOrderType): 1 长约客户订单 / 2 零售订单 / 3 竞拍订单 /
  4 核心销售订单 / 5 团购订单. ✓ data {1:21790,2:15226,3:682,4:268,5:176}.
- `OR_ORDER.PAYSTATE`: **left RAW — owner deferred 2026-06-30.** Data {0,4,5,6}
  doesn't match the pasted EnumOrderPayState(0/1/2); not mapping until owner confirms.
- `EP_EXPRESSORDER.STATE` (EnumExpressOrderState): see map below. ✓ 8 已完结 dominant.
- `EP_EXPRESSORDER.PAYSTATE` (EnumMoneyPayState): ✓ data {0,2,3,4,5,6}, 4 已支付 dominant.
- `EP_EXPRESSORDER.TRANSTYPE` (EnumTransMode): 0 公路运输 / 1 多式联运. ✓ {0:156123,1:22896}.

**Still raw (no clean map):** `EP_EXPRESSORDER.VEHICLETYPE` — dirty data
(`V1001..V1005` + literal `'cartype'` ~61k + blank/null); leave raw or owner
supplies the vehicle-code dict. Other unmapped: `OR_ORDER.PAYSTATE` (owner-deferred),
`OR_ORDER.RETURNSTATE`/`ORDERSIGNSTATE`.

Registry seed for Codex (config; extend as owner supplies more):
```yaml
enum_labels:
  OR_ORDER.ORDERSTATE:
    "-1": 交易取消(确认未通过)
    "0": 待确认
    "1": 签约中
    "2": 待付款
    "3": 待定流向
    "4": 已定流向
    "5": 已完结
    "6": 交易取消
    "7": 订单锁定
  OR_ORDER.ORDERTYPE:
    "1": 长约客户订单
    "2": 零售订单
    "3": 竞拍订单
    "4": 核心销售订单
    "5": 团购订单
  # OR_ORDER.PAYSTATE: owner-deferred — left raw (pasted EnumOrderPayState 0/1/2
  #   doesn't match live data {0,4,5,6}); add here once owner confirms the enum.
  EP_EXPRESSORDER.STATE:
    "-2": 待卖家调配
    "-1": 已锁定
    "0": 待定向
    "1": 待分配
    "2": 待接单
    "3": 待调配
    "4": 待审核
    "5": 待提货
    "6": 运输中
    "7": 已送达
    "8": 已完结
    "9": 已作废
  EP_EXPRESSORDER.PAYSTATE:        # EnumMoneyPayState (verified)
    "0": 未支付
    "1": 支付失败
    "2": 已冻结
    "3": 已解冻
    "4": 已支付
    "5": 已退还
    "6": 待银行确认
  EP_EXPRESSORDER.TRANSTYPE:
    "0": 公路运输
    "1": 多式联运
```

## 2. Query Catalog seed (real Oracle, replaces the placeholder catalog)

Oracle 11g has **no `LIMIT`** — use `ROWNUM`. Two slots: `sales_db`, `express_db`.

```yaml
governed_query:
  default_role: system
  catalog:
    - id: sales_order_detail
      query_type: sales_order        # NEW query_type (see §3)
      db_slot: sales_db
      description: 按订单号(RD…)查销售订单概览
      required_slots: [order_no]
      roles: [system, admin, sales, logistics]
      max_rows: 1
      sql: |
        SELECT ORDERNUM, ORDERSTATE, ORDERTYPE, ORDERDATE, PAYSTATE, PAYDATE,
               FINISHDATE, USERNAME, BUYCOMPANYNAME, SHOPNAME, SELLERCOMPANYNAME,
               SHIPTO, CELLPHONE, TOTALAMOUNT, REALTOTALPRICE,
               ESTIMATEDSENDDATESTART, ESTIMATEDSENDDATEEND
        FROM DISSUSER.OR_ORDER
        WHERE ORDERNUM = :order_no AND ROWNUM <= 1
      result_fields: [ORDERNUM, ORDERSTATE, ORDERTYPE, ORDERDATE, PAYSTATE, PAYDATE,
        FINISHDATE, USERNAME, BUYCOMPANYNAME, SHOPNAME, SELLERCOMPANYNAME, SHIPTO,
        CELLPHONE, TOTALAMOUNT, REALTOTALPRICE, ESTIMATEDSENDDATESTART, ESTIMATEDSENDDATEEND]
      sensitive_fields: [CELLPHONE, TOTALAMOUNT, REALTOTALPRICE]

    - id: express_order_detail
      query_type: express_order      # NEW query_type
      db_slot: express_db
      description: 按运单号(EP…)查物流运单概览
      required_slots: [express_no]
      roles: [system, admin, sales, logistics]
      max_rows: 1
      sql: |
        SELECT EXPRESSNUM, ORDERNUMS, STATE, ADDTIME, DISPATCHTIME, PICKDATE,
               SCHEDDATE, DELIVERYTIME, FINISHTIME, TRANSPORTTONNE, PRODUCTS,
               CATEGORIENAMES, TRANSTYPE, VEHICLETYPE, EXPCOMPANY,
               PROVINCENAME, CITYNAME, COUNTYNAME, SHIPTO, CELLPHONE, FREIGHT
        FROM EXPUSER.EP_EXPRESSORDER
        WHERE EXPRESSNUM = :express_no AND ROWNUM <= 1
      result_fields: [EXPRESSNUM, ORDERNUMS, STATE, ADDTIME, DISPATCHTIME, PICKDATE,
        SCHEDDATE, DELIVERYTIME, FINISHTIME, TRANSPORTTONNE, PRODUCTS, CATEGORIENAMES,
        TRANSTYPE, VEHICLETYPE, EXPCOMPANY, PROVINCENAME, CITYNAME, COUNTYNAME,
        SHIPTO, CELLPHONE, FREIGHT]
      sensitive_fields: [CELLPHONE, FREIGHT]

    - id: express_by_sales_order
      query_type: express_by_order   # NEW query_type
      db_slot: express_db
      description: 按销售订单号(RD…)查其物流运单
      required_slots: [order_no]
      roles: [system, admin, sales, logistics]
      max_rows: 20
      sql: |
        SELECT * FROM (
          SELECT EXPRESSNUM, ORDERNUMS, STATE, ADDTIME, DELIVERYTIME,
                 TRANSPORTTONNE, EXPCOMPANY, PROVINCENAME, CITYNAME
          FROM EXPUSER.EP_EXPRESSORDER
          WHERE ORDERNUMS = :order_no
          ORDER BY ADDTIME DESC
        ) WHERE ROWNUM <= 20
      result_fields: [EXPRESSNUM, ORDERNUMS, STATE, ADDTIME, DELIVERYTIME,
        TRANSPORTTONNE, EXPCOMPANY, PROVINCENAME, CITYNAME]
      sensitive_fields: []
```

## 3. Codex task list (inside the above contracts)

1. **`domain/db/slots.py`** — order-number regex now covers both prefixes and
   routes to the right table:
   - `_ORDER_RE = re.compile(r"(?:RD|EP)\d{8,16}", re.IGNORECASE)`.
   - On match: `RD…` → `query_type="sales_order"`, slot `order_no`; `EP…` →
     `query_type="express_order"`, slot `express_no`. Keep order numbers escaping
     the model (iron law #5) — never overridden.
   - Add `express_by_order` selection: an `RD…` order number **plus** a logistics
     keyword (物流/运单/发货/到哪/承运) → `query_type="express_by_order"`.
   - The 牌号/型号 (brand) branch is V1 testlink/products only — these Oracle
     tables have no brand axis. Keep it behind the (still MySQL) business_db seam
     or remove if business_db is dropped; do not point it at OR_ORDER.
2. **`domain/db/slots.py` DbSlots** — add `express_no: str | None`; populate the
   `(column,value)` filter with the real column (`ORDERNUM` / `EXPRESSNUM` /
   `ORDERNUMS`). `has_valid_slot` logic unchanged.
3. **`domain/db/sql_builder.py::_slot_params`** — map `order_no`→ORDERNUM value,
   `express_no`→EXPRESSNUM value (drop the brand_number/product_model mapping for
   the Oracle path; keep for MySQL seam if retained).
4. **`core/app_config.py` + `domain/db/catalog.py`** — extend the allowed
   `query_type` set with `sales_order` / `express_order` / `express_by_order`
   (keep the old ones for the MySQL seam/back-compat tests).
5. **Catalog SQL validator (`catalog._validate_catalog_sql`)** — it already
   forbids `;`/DML/DDL/`SELECT *`. Add: for `oracle+oracledb` slots reject a
   trailing `LIMIT` (must be `ROWNUM`/`FETCH FIRST`). Note: the
   `express_by_sales_order` SQL uses `SELECT *` **inside a subquery** over an
   explicit projection — adjust the `SELECT *` check to ignore the outer
   `SELECT * FROM ( … )` wrapper, or rewrite without `*`.
6. **`infrastructure/db/factory.py`** — ensure the DB-slot router builds
   `OracleSqlExecutor` for `driver == "oracle+oracledb"` slots (sales_db,
   express_db) and `MySqlSqlExecutor` for mysql slots. (oracle_executor.py exists;
   wire it in the factory if not already.)
7. **`application/config/application.example.yaml`** — replace the 3 placeholder
   catalog entries with the §2 seed. Keep `enabled: false` on the slots; real
   creds come from `application.local.yaml` only.
8. **Result Policy** — already masks `sensitive_fields` + caps rows; nothing new,
   the seed now populates `sensitive_fields` (phones/amounts/freight).
9. **Enum label mapping (Result DTO layer)** — add a declarative `enum_labels`
   registry (config, keyed `TABLE.COLUMN` → {code: label}; seed = §1.3
   `OR_ORDER.ORDERSTATE`). Apply it in `result_policy`/formatter **after** masking:
   for a mapped column, attach the label (e.g. return both raw code and
   `*_label`, or render label in the answer layer). Never put the map in SQL.
   Unmapped codes pass through raw. Extend as the owner supplies more enums.
10. **Access Policy** — stays all-open (`roles` include all) until P4 auth threads
   a real `role` from the request (owner decision 2026-06-29). Keep the seam.
11. **Audit (Stage 3, with P4 observability)** — emit per attempt: query_id,
    db_slot, query_type, slot keys (not raw PII values — hash/omit), row count,
    allow/deny + reason, latency. One structured sink shared with the P4 flywheel.
12. **Tests** — `test_db_and_routing.py`: RD→sales_order_detail, EP→
    express_order_detail, RD+物流keyword→express_by_order, sensitive masking on
    CELLPHONE/amounts, Oracle bind conversion (`:p0`) via a fake executor.

> Status enum decode (ORDERSTATE/STATE/PAYSTATE → human labels) and any role→
> query/field matrix remain **owner business truth** — leave as raw codes / all-open
> until the owner supplies them. Update this doc + the ledger DB rows when wired.
