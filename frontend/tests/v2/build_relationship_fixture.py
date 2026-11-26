"""P13 actual API fixtures; disposable SQLite and network disabled."""
import json
from pathlib import Path
import socket
import sys
import pytest
from app.finance import service
from tests.test_api_p11 import api
from tests.p13_fixture import seed_relationships, rights13
from tests.p11_fixture import rights11
root = Path(sys.argv[1])
root.mkdir(parents=True, exist_ok=True)
mp = pytest.MonkeyPatch()
def blocked(*args, **kwargs):
    raise AssertionError('P13 frontend fixtures cannot access network')
mp.setattr(socket.socket, 'connect', blocked)
mp.setattr(socket, 'create_connection', blocked)
try:
    env = api.__wrapped__(root, mp)
    seed_relationships(env)
    at = service.now().isoformat()
    def read(entity, **extra):
        result = env.client.get('/api/v2/relationships/explore', params={'entity_id':entity, 'as_known_at':at, **extra})
        assert result.status_code == 200, result.text
        assert result.headers['cache-control'] == 'no-store'
        return result.json()
    output = {'crude':read('macro:crude'), 'fx':read('macro:usd_inr'), 'issuer':read('issuer:iss_a'),
              'empty':read('sector:UNKNOWN'), 'partial':read('macro:usd_inr', max_nodes=2)}
    env.set_rights(rights13(rights11(drop_derived=True)))
    output['revoked'] = read('macro:usd_inr')
    (root / 'p13.json').write_text(json.dumps(output))
    print(json.dumps({'edges':len(output['fx']['edges']), 'revoked':len(output['revoked']['edges'])}))
finally:
    mp.undo()
