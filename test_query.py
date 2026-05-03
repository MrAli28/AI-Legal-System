import requests, json, sys
url = 'http://127.0.0.1:5510/api/query'
payload = {'query': 'What is an FIR?', 'language': 'en'}
print('POST', url)
try:
    r = requests.post(url, json=payload, timeout=30)
    print('STATUS:', r.status_code)
    print('HEADERS:', dict(r.headers))
    print('BODY:', r.text)
except Exception as e:
    print('ERROR:', str(e))
    import traceback
    traceback.print_exc()
    sys.exit(1)
