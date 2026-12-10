"""Independent January count from unique headers and Python date validation."""
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'apps/api')]
from app.core.app_config import get_app_config
from scripts.audit_sales_logistics_readonly import connect_readonly,init_oracle_client,resolve_slot
SQL="""SELECT TRIM(LEAVE_OUT_DATE), COUNT(*) FROM (
 SELECT MIN(LEAVE_OUT_DATE) LEAVE_OUT_DATE, MIN(STATE_NAME) STATE_NAME FROM (
  SELECT DISTINCT EXPRESS_NUM,ORDER_NUM,TRANSPORT_TONNE,LEAVE_OUT_DATE,EXP_COMPANY,EXP_FREIGHT,STATE_NAME
  FROM EXPUSER.LF_CESHI
 ) WHERE EXPRESS_NUM IS NOT NULL GROUP BY EXPRESS_NUM HAVING COUNT(*)=1
) WHERE STATE_NAME IN ('运输中','已送达','已完结')
 AND SUBSTR(REPLACE(TRIM(LEAVE_OUT_DATE),'/','-'),1,7)='2025-01'
GROUP BY TRIM(LEAVE_OUT_DATE)"""
if __name__=='__main__':
    import oracledb
    slot=resolve_slot(get_app_config(),'express_db');init_oracle_client(oracledb,(slot,))
    total=0
    with connect_readonly(oracledb,slot) as connection:
        connection.call_timeout=15000
        with connection.cursor() as cursor:
            cursor.execute(SQL)
            for value,count in cursor:
                text=value.replace('/','-');fmt='%Y-%m-%d' if len(text)==10 else '%Y-%m-%d %H:%M:%S'
                try:date=datetime.strptime(text,fmt)
                except ValueError:continue
                if date.strftime(fmt)==text and date.year==2025 and date.month==1:total+=int(count)
    expected=json.loads((ROOT/'docs/reports/agent-comprehensive-20261102/evidence/candidate07-logistics.json').read_text(encoding='utf-8'))
    assert next(e['rows'][0][1] for e in expected['events'] if e['type']=='table')==total
    result={'month':'2025-01','count':total,'independent_scalar_match':True,'sql_sha256':sha256(SQL.encode()).hexdigest()}
    (ROOT/'docs/reports/agent-comprehensive-20261102/evidence/independent-logistics.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print('Independent logistics count matched:',total)
