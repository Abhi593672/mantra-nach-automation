"""Run one full reconciliation session from the command line (useful for testing).

python tools/run_cli.py BANK.xlsx ALLCLOUD.xlsx WHATSAPP_EXPORT.zip START(YYYY-MM-DD) END(YYYY-MM-DD)
"""
import sys, os
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import service, whatsapp, db

bank, ac, wa, start, end = sys.argv[1:6]
db.init()
sid = service.new_session('cli')
service.upload_bank(sid, bank, os.path.basename(bank), 'cli')
service.upload_allcloud(sid, ac, os.path.basename(ac), 'cli')
print('WhatsApp:', service.download_whatsapp(sid, whatsapp.ExportZipSource(wa), date.fromisoformat(start), date.fromisoformat(end), 'cli'))
s = service.start_matching(sid, 'cli')
print('Session', sid, s)
for f in service.output_files(sid):
    print(' ', f)
