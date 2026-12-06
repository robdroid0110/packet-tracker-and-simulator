"""Host command prompt uses the same device services as forms and agents."""
import json,shlex
from .model import HttpTransitError, LabError

HOST_RUNTIME_COMMANDS = (
    'curl URL',
    'cat FILE',
    'write FILE "TEXT"',
    'http-service status|start|stop|log',
    'http-service publish PATH FILE',
    'dns-service status|start|stop|log',
    'runtime',
    'ps',
    'who',
    'app list|install|start|stop|remove [PACKAGE]',
    'session close SERVER ID',
)

def execute(lab,device,text):
 from .device_services import transfer,apply,snmp
 from .device_config import action,settings
 from .host_reference import execute as reference_execute
 result=reference_execute(lab,device,text)
 if result is not None:return result
 parts=shlex.split(text);op=parts.pop(0).lower() if parts else 'help';d=lab._device(device)
 if op in ('help','?'):return ', '.join(HOST_RUNTIME_COMMANDS) + ', ipconfig [ /renew ], ipv6config, arp -a, ping IP, tracert IP, nslookup NAME, dir, delete FILE, netstat, ftp SERVER USER PASSWORD [list|get|put|delete|rename] [FILE] [NEWNAME], ssh|telnet SERVER USER PASSWORD COMMAND, snmpget|snmpset SERVER COMMUNITY OID [VALUE]'
 if op in ('ipconfig','ipv6config'):
  if parts and parts[0]=='/renew':lab.dhcp_request(device,next(p.name for p in d.interfaces.values() if p.media in ('copper','wifi','fiber-mm','fiber-sm')))
  return {name:vars(p).copy() for name,p in d.interfaces.items()}
 if op=='arp':return d.arp_table.copy()
 if op in ('ping','tracert','traceroute') and parts:return (lab.ping if op=='ping' else lab.traceroute)(device,parts[0])[1]
 if op=='nslookup' and parts:
  try:return lab.resolve_dns(device,parts[0])
  except LabError as exc:return {'ok':False,'error':str(exc)}
 if op=='curl':
  if len(parts)!=1:raise LabError('usage: curl URL')
  try:
   return lab.http_request(device,parts[0])
  except HttpTransitError as exc:
   return exc.result()
  except LabError as exc:
   # Return a modeled failure so the command transaction keeps its packet evidence.
   return {'ok':False,'error':str(exc)}
 if op=='cat':
  if len(parts)!=1:raise LabError('usage: cat FILE')
  files=settings(d)['files']
  if parts[0] not in files:raise LabError('unknown simulated file')
  return files[parts[0]]
 if op=='write':
  if len(parts)!=2:raise LabError('usage: write FILE "TEXT"')
  return action(lab,{'device':device,'action':'file_write','file':parts[0],'content':parts[1]})
 if op in ('http-service','dns-service'):
  from .device_services import service
  protocol=op.split('-')[0]
  if d.kind!='server':raise LabError(op+' requires a server')
  if parts==['log']:
   key='http_access_log' if protocol=='http' else 'dns_query_log'
   return {'entries':settings(d).get(key,[])}
  if parts==['status']:return {'running':d.powered and service(d,protocol)['enabled']}
  if parts in (['start'],['stop']):
   enabled=parts==['start']
   apply(lab,{'device':device,'action':'service','service':protocol,'enabled':enabled})
   return {'running':d.powered and enabled}
  if protocol=='http' and len(parts)==3 and parts[0]=='publish':
   lab.publish_http_file(device,parts[1],parts[2])
   return {'path':parts[1],'file':parts[2]}
  usage=op+' status|start|stop|log'
  if protocol=='http':usage+=' or http-service publish PATH FILE'
  raise LabError('usage: '+usage)
 if op=='dir':return sorted(settings(d)['files'])
 if op=='delete' and parts:return action(lab,{'device':device,'action':'file_delete','file':parts[0]})
 if op in ('runtime','ps','who','netstat') or op=='app' and parts==['list']:
  from .runtime import view
  data=view(lab,device)
  if op=='runtime':return data
  if op=='ps':return data['processes']
  if op=='who':return [row for row in data['connections'] if row['target']==device]
  if op=='app':return data['applications']
  return {'listeners':data['listeners'],'connections':data['connections'],
          'pdus':{key:{k:p.get(k) for k in ('protocol','status','source','destination_ip')} for key,p in lab.simulation['pdus'].items() if p['source']==device},
          'vpn':d.config.get('vpn_session'),'pppoe':d.config.get('pppoe_session')}
 if op=='app' and len(parts)==2:
  return action(lab,{'device':device,'action':'runtime_package','operation':parts[0],'package':parts[1]})
 if op=='session' and len(parts)==3 and parts[0]=='close':
  return action(lab,{'device':device,'action':'runtime_session_close','server':parts[1],'session_id':parts[2]})
 if op=='ftp' and len(parts)>=3:
  server,user,password,*args=parts
  return transfer(lab,{'device':device,'protocol':'ftp','server':server,'username':user,'password':password,'operation':args[0] if args else 'list','file':args[1] if len(args)>1 else '',**({'new_name':args[2]} if len(args)>2 else {})})
 if op in ('ssh','telnet') and len(parts)>=4:
  server,user,password,*command=parts
  return apply(lab,{'action':'remote_cli','device':device,'protocol':op,'server':server,'username':user,'password':password,'command':' '.join(command)})
 if op in ('snmpget','snmpgetbulk','snmpset') and len(parts)>=3:
  server,community,oid,*value=parts
  return snmp(lab,{'device':device,'server':server,'community':community,'oid':oid,'operation':'set' if op=='snmpset' else 'get','value':int(value[0]) if value and oid.startswith('ifAdminStatus') else ' '.join(value)})
 raise LabError('invalid host command; type help for syntax')
