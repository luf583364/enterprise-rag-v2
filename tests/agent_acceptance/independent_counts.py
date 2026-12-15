"""Independent scalar reconciliation of the approved 2024/2025 order-count rule."""
from datetime import datetime, UTC
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'apps/api')]
from app.core.app_config import get_app_config
from scripts.audit_sales_logistics_readonly import connect_readonly, init_oracle_client, resolve_slot

# Same approved unique-header/state definition, independently expressed as
# grouped scalar counts rather than the production monthly-query template.
SQL="""SELECT COUNT(*) FROM (
 SELECT ORDER_NUM, MIN(ORDER_DATE) AS ORDER_DATE, MIN(STATE_NAME) AS STATE_NAME
 FROM (SELECT DISTINCT ORDER_NUM, ORDER_DATE, ORDER_TYPE, STATE_NAME,
                      BUY_COMPANY_NAME, TOTAL_AMOUNT, REAL_TOTAL_PRICE
       FROM DISSUSER.LF_CESHI)
 WHERE ORDER_NUM IS NOT NULL
 GROUP BY ORDER_NUM HAVING COUNT(*)=1
) WHERE STATE_NAME IN ('已定流向','已完结')
 AND ORDER_DATE >= :month_start AND ORDER_DATE < :month_end"""

def main():
    import oracledb
    slot=resolve_slot(get_app_config(),'sales_db');init_oracle_client(oracledb,(slot,))
    started=datetime.now(UTC).isoformat();rows=[]
    with connect_readonly(oracledb,slot) as connection:
        connection.call_timeout=15000
        with connection.cursor() as cursor:
            for year in (2024,2025):
                for month in range(1,13):
                    start=datetime(year,month,1);end=datetime(year+1,1,1) if month==12 else datetime(year,month+1,1)
                    cursor.execute(SQL,month_start=start,month_end=end)
                    rows.append([f'{year}-{month:02}',int(cursor.fetchone()[0])])
    result={'type':'real readonly business data, independent scalar SQL','source_id':'sales_lf_2024_2025',
            'rule_id':'sales_order_count','sql_sha256':sha256(SQL.encode()).hexdigest(),
            'started_at':started,'ended_at':datetime.now(UTC).isoformat(),'rows':rows}
    path=ROOT/'docs/reports/agent-comprehensive-20261102/evidence/independent-counts.json'
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Reconciled',len(rows),'scalar counts; no detail rows exported')

if __name__=='__main__':main()
