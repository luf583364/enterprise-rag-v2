"""Grant only one browser-uploaded test attachment via the existing normal API."""
from contextlib import closing
import re
import sys
ref, prefix = sys.argv[1:]
assert re.fullmatch(r'att_[0-9a-f]{32}', ref)
assert prefix.startswith('dsh-comparison-') and '/' not in prefix and '\\' not in prefix
sys.argv = [sys.argv[0], prefix]
from dsh_comparison_baseline import login
from dsh_comparison_permissions import grant_attachment

with closing(login()) as client:
    grant_attachment(client, ref, prefix)
print('Granted exact test attachment and configured recipient purposes.')
