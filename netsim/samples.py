"""Original, reproducible learning examples. Loading is one undoable edit."""
from copy import deepcopy
import json
import shlex
from .model import NetworkLab,LabError

SAMPLES={
 'concept-arp':{'category':'concept','title':'Trace ARP and ICMP','instructions':'Enter Simulation Mode. Send a simple PDU from Client to Server and step through ARP and ICMP events. Inspect how the switch learns MAC addresses.','commands':['add pc Client 120 180','add switch SW1 350 180','add server Server 590 180','connect Client eth0 SW1 fa0/1','connect Server eth0 SW1 fa0/2','ip Client eth0 192.0.2.1/24','ip Server eth0 192.0.2.2/24'], 'checks':[{'source':'Client','target':'192.0.2.2','expect':True}]},
 'skill-dhcp':{'category':'skill','title':'Configure a DHCP client','instructions':'Configure the client to obtain an address from R1 using DHCP. Check the lease and test reachability to 192.168.50.1.','commands':['add pc Client 120 180','add switch SW1 350 180','add router R1 590 180','connect Client eth0 SW1 fa0/1','connect R1 g0/0 SW1 fa0/2','ip R1 g0/0 192.168.50.1/24','dhcp-pool R1 LAN 192.168.50.0/24 192.168.50.1 192.168.50.100 192.168.50.120'], 'checks':[{'source':'Client','target':'192.168.50.1','expect':True}]},
 'design-addressing':{'category':'design','title':'Design a routed addressing plan','instructions':'Choose two non-overlapping IPv4 subnets. Configure R1 and both hosts, including host default gateways, then verify bidirectional connectivity. Multiple valid addressing plans are accepted.','commands':['add pc HostA 120 100','add router R1 350 180','add pc HostB 590 260','connect HostA eth0 R1 g0/0','connect HostB eth0 R1 g0/1'], 'checks':[{'source':'HostA','target_device':'HostB','expect':True},{'source':'HostB','target_device':'HostA','expect':True}]},
 'troubleshoot-link':{'category':'troubleshooting','title':'Restore a disabled link','instructions':'Client cannot reach Server. Inspect the topology and interface state, identify the fault, repair it and verify connectivity.','commands':['add pc Client 120 180','add switch SW1 350 180','add server Server 590 180','connect Client eth0 SW1 fa0/1','connect Server eth0 SW1 fa0/2','ip Client eth0 198.51.100.1/24','ip Server eth0 198.51.100.2/24','down SW1 fa0/2'], 'checks':[{'source':'Client','target':'198.51.100.2','expect':True}]},
}

HTTP_SAMPLE = 'skill-http-acl'
SAMPLES[HTTP_SAMPLE] = {
 'category': 'skill',
 'title': 'Trace and filter simulated HTTP',
 'instructions': (
  'On Client, run curl http://198.51.100.2/lesson.\n'
  'On Web, run cat lesson.html and http-service log. Confirm one HTTP 200 entry. '
  'Use http-service stop and http-service start, retrying curl after each change.\n\n'
  'On R1, enter these commands in its IOS console:\n'
  'enable\nconfigure terminal\nip access-list extended WEB\n'
  '10 deny tcp host 192.0.2.2 host 198.51.100.2 eq www\n'
  '20 permit ip any any\nexit\ninterface g0/0\nip access-group WEB in\nend\n\n'
  'Repeat curl and inspect the failed packet event. The server log should have '
  'no new entry for that request. Select Check current lab with the ACL installed. '
  'To verify recovery, return to interface g0/0 and run no ip access-group WEB in. '
  'Load the sample again to reset the exercise.'
 ),
 'commands': [
  'add pc Client 120 180', 'add router R1 350 180', 'add server Web 590 180',
  'connect Client eth0 R1 g0/0', 'connect Web eth0 R1 g0/1',
  'ip Client eth0 192.0.2.2/24', 'ip R1 g0/0 192.0.2.1/24',
  'ip Web eth0 198.51.100.2/24', 'ip R1 g0/1 198.51.100.1/24',
  'gateway Client 192.0.2.1', 'gateway Web 198.51.100.1',
  'http-service Web on',
  'device-config '+shlex.quote(json.dumps({'device':'Web','action':'file_write',
      'file':'lesson.html','content':'Packet Tracker runtime lesson'})),
  'device-config '+shlex.quote(json.dumps({'device':'Web','action':'host_command',
      'command':'http-service publish /lesson lesson.html'})),
 ],
 'checks': [{'source':'Client','target':'198.51.100.2','expect':True}],
}


DNS_SAMPLE = 'troubleshoot-dns-policy'
SAMPLES[DNS_SAMPLE] = {
 'category': 'troubleshooting',
 'title': 'Restore DNS without weakening network policy',
 'instructions': (
  'Client cannot resolve lesson.example. First run curl http://198.51.100.2/lesson '
  'and nslookup lesson.example on Client. Check the DNS packet events and Web → Services → DNS → DNS query log. '
  'A query denied by the router must not appear in the server log.\n\n'
  'Inspect R1 with show access-lists. Repair the inbound DNS policy without permitting TCP/443: '
  'in privileged configuration mode, enter ip access-list extended POLICY, remove sequence 10 with no 10, '
  'then end. Keep the HTTPS restriction and the general permit rule.\n\n'
  'Retry nslookup. Now the query reaches Web, but returns NXDOMAIN. Add an A record '
  'lesson.example → 198.51.100.2 in Web → Services → DNS. Confirm DNS is On. '
  'Repeat nslookup twice to observe answer and cached outcomes. '
  'Open http://lesson.example/lesson in Client’s simulated Web Browser. '
  'Select Check current lab. Reload the sample to reset all faults and logs.'
 ),
 'commands': [
  *SAMPLES[HTTP_SAMPLE]['commands'],
  'dns-client Client 198.51.100.2',
  'dns-service Web on',
  'ios R1 enable',
  'ios R1 configure terminal',
  'ios R1 ip access-list extended POLICY',
  'ios R1 10 deny udp host 192.0.2.2 host 198.51.100.2 eq 53',
  'ios R1 20 deny tcp host 192.0.2.2 host 198.51.100.2 eq 443',
  'ios R1 30 permit ip any any',
  'ios R1 exit',
  'ios R1 interface g0/0',
  'ios R1 ip access-group POLICY in',
  'ios R1 end',
 ],
 'checks': [{'source':'Client','target':'198.51.100.2','expect':True}],
}

def _dns_policy_checks(candidate):
 source, target = 'Client', '198.51.100.2'
 def row(target, passed, detail):
  return {'source':source,'target':target,'passed':bool(passed),'detail':detail}
 try:
  # Clear cached answers on the grader's isolated copy: a stale positive cache
  # must never pass an exercise with a missing/wrong authoritative record.
  for device in candidate.devices.values():
   device.config.get('services',{}).get('dns',{}).get('cache',{}).clear()
  client=candidate._device(source)
  resolver=candidate._device('Web')
  from .device_services import service
  dns_ready=(client.dns_server==target and resolver.powered and service(resolver,'dns').get('enabled'))
  try:resolved=candidate.resolve_dns(source,'lesson.example')==target
  except LabError:resolved=False
  try:page=candidate.http_request(source,'http://lesson.example/lesson')
  except LabError:page={}
  try:direct=candidate.http_request(source,'http://'+target+'/lesson')
  except LabError:direct={}
  https, path, _=candidate._transit(source,target,'tcp',destination_port=443)
  policy_retained=not https and path[-2:]==['R1','ACL-in-deny(g0/0)']
  return [
   row('Web DNS service',dns_ready,'Client must use the enabled Web resolver.'),
   row('lesson.example',resolved,'The authoritative A record must resolve to 198.51.100.2.'),
   row('HTTP by name',page.get('status')==200 and page.get('server')=='Web','The lesson must load by hostname.'),
   row('HTTP by address',direct.get('status')==200 and direct.get('server')=='Web','Direct HTTP must remain reachable.'),
   row('HTTPS policy',policy_retained,'TCP/443 must still be denied at R1 g0/0.'),
  ]
 except (LabError,KeyError,ValueError):
  return [row(target,False,'Restore Client, Web and the R1 forwarding path.')]


def _http_acl_checks(candidate):
 source, target = 'Client', '198.51.100.2'
 try:
  reachable, path, _ = candidate._transit(source, target, 'tcp', destination_port=80)
  denied = not reachable and path[-2:] == ['R1', 'ACL-in-deny(g0/0)']
  other_tcp_reachable, _, _ = candidate._transit(source, target, 'tcp', destination_port=443)
  router = candidate._device('R1')
  port = router.interfaces['g0/0']
  binding = port.ip_access_group_in
  port.ip_access_group_in = None
  try:
   response = candidate.http_request(source, 'http://' + target + '/lesson')
   healthy = response['status'] == 200 and response['server'] == 'Web'
  except LabError:
   healthy = False
  finally:
   port.ip_access_group_in = binding
  return [
   {'source':source,'target':target,'passed':bool(binding and denied),
    'detail':'TCP/80 must be denied by the inbound ACL on R1 g0/0.'},
   {'source':source,'target':'Web TCP/443','passed':other_tcp_reachable,
    'detail':'TCP/443 must still traverse the router.'},
   {'source':source,'target':'Web /lesson','passed':healthy,
    'detail':'The lesson must return HTTP 200 when the inbound ACL is detached.'},
  ]
 except (LabError, KeyError):
  return [{'source':source,'target':target,'passed':False,
           'detail':'Restore Client, Web, and the R1 g0/0 interface.'}]



def translation_template():
 return {'id':'xxx','name':'Language name','translations':{key:{'title':item['title'],'instructions':item['instructions']} for key,item in SAMPLES.items()}}

def validate_translation(pack):
 import re
 from collections import Counter
 if not isinstance(pack,dict) or set(pack)!={'id','name','translations'} or not isinstance(pack['id'],str) or not re.fullmatch('[a-z]{3}',pack['id']) or pack['id']=='eng':raise LabError('translation id must be a three-letter code other than eng')
 if not isinstance(pack['name'],str) or not pack['name'].strip() or len(pack['name'])>80:raise LabError('invalid language name')
 translations=pack['translations']
 if not isinstance(translations,dict) or not set(SAMPLES)-{HTTP_SAMPLE,DNS_SAMPLE} <= set(translations) <= set(SAMPLES):raise LabError('translation must include every original sample and may include the HTTP and DNS exercises')
 for key,entry in translations.items():
  if not isinstance(entry,dict) or set(entry)!={'title','instructions'}:raise LabError('translation needs title and instructions')
  for field in ('title','instructions'):
   value=entry[field]
   if not isinstance(value,str) or not value.strip() or len(value)>4000:raise LabError('invalid translation '+field)
   pattern=r'%[1-9][0-9]*|%n|\[\[[A-Z_0-9]+\]\]|\{[a-zA-Z_][a-zA-Z_0-9]*\}'
   if Counter(re.findall(pattern,value))!=Counter(re.findall(pattern,SAMPLES[key][field])):raise LabError('translation must preserve placeholders')
 return deepcopy(pack)

def available_languages():
 import json
 from pathlib import Path
 packs={}
 for path in sorted((Path(__file__).parent/'data'/'sample_languages').glob('*.json')):
  pack=validate_translation(json.loads(path.read_text(encoding='utf-8')))
  if path.stem!=pack['id'] or pack['id'] in packs:raise LabError('translation filename/id mismatch')
  packs[pack['id']]=pack
 return packs

def catalog(language='eng'):
 packs=available_languages()
 if language!='eng' and language not in packs:raise LabError('unknown sample language')
 samples=[]
 for ident,data in SAMPLES.items():
  translation=packs[language]['translations'].get(ident,data) if language!='eng' else data
  samples.append({'id':ident,'category':data['category'],'title':translation['title'],'instructions':translation['instructions'],'checks':deepcopy(data['checks'])})
 return {'ok':True,'language':language,'languages':[{'id':'eng','name':'English'}]+[{'id':p['id'],'name':p['name']} for p in packs.values()],'samples':samples,'format':'Native Packet Tracker and Simulator JSON examples; vendor PKT and PKA import is partial (see File import); PKZ is unsupported'}

def load(lab,ident):
 if ident not in SAMPLES:raise LabError('unknown sample')
 from .cli import CommandProcessor
 candidate=NetworkLab();processor=CommandProcessor(candidate)
 for line in SAMPLES[ident]['commands']:
  result=processor.execute(line)
  if result.startswith('ERROR:'):raise LabError('sample failed: '+result)
 lab.__dict__.clear();lab.__dict__.update(candidate.__dict__)
 return 'Loaded sample '+ident+'. Use Undo to restore the previous lab.'

def check(lab,ident):
 if ident not in SAMPLES:raise LabError('unknown sample')
 candidate=deepcopy(lab);candidate.simulation['mode']='realtime';results=[]
 for item in SAMPLES[ident]['checks']:
  target=item.get('target')
  try:
   if 'target_device' in item:
    d=candidate._device(item['target_device']);target=next((str(i.ipv4.ip) for i in d.interfaces.values() if i.ip),None)
   if not target:raise LabError('destination needs an IPv4 address')
   ok,detail=candidate.ping(item['source'],target)
  except (LabError,ValueError) as exc:ok=False;detail=str(exc)
  results.append({'source':item['source'],'target':target,'passed':ok==item['expect'],'detail':detail})
 if ident==HTTP_SAMPLE:
  results.extend(_http_acl_checks(candidate))
 if ident==DNS_SAMPLE:
  results.extend(_dns_policy_checks(candidate))
 if ident=='design-addressing':
  try:
   a=candidate._device('HostA');b=candidate._device('HostB');router=candidate._device('R1')
   left=next(i.ipv4 for i in a.interfaces.values() if i.ip);right=next(i.ipv4 for i in b.interfaces.values() if i.ip)
   interfaces=[i.ipv4 for i in router.interfaces.values() if i.ip]
   passed=not left.network.overlaps(right.network) and any(x.network==left.network and str(x.ip)==a.default_gateway for x in interfaces) and any(x.network==right.network and str(x.ip)==b.default_gateway for x in interfaces)
   detail='Two distinct subnets and matching R1 gateways' if passed else 'Use two non-overlapping subnets and R1 as both host gateways'
  except (LabError,StopIteration,ValueError):passed=False;detail='Configure both hosts, R1 interfaces and gateways'
  results.append({'source':'Addressing','target':'R1 gateways','passed':passed,'detail':detail})
 return {'sample':ident,'passed':all(r['passed'] for r in results),'checks':results,'note':'Connectivity checks are guidance; design solutions may vary.'}
