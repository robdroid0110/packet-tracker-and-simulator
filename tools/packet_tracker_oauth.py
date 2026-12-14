"""Experimental local-owner OAuth pairing for Packet Tracker remote MCP.

The MCP SDK implements protocol endpoints and PKCE. This provider handles
explicit owner consent and short-lived, session-local grants. No raw lab API
is mounted by this application. Credentials deliberately do not survive stop.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import re
import secrets
import threading
import time
from urllib.parse import urlsplit, parse_qs

from mcp.server.auth.provider import (
    AccessToken, AuthorizationCode, AuthorizeError, RefreshToken,
    RegistrationError, TokenError, construct_redirect_uri,
)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.auth import OAuthToken
from pydantic import AnyHttpUrl
from starlette.responses import HTMLResponse, RedirectResponse, JSONResponse

SCOPES = ["packet-tracker", "offline_access"]
ACCESS_TTL = 900
REFRESH_TTL = 7 * 86400
PAIR_TTL = 300
MAX_CLIENTS = 64
MAX_PENDING = 32

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def secret():
    return secrets.token_urlsafe(32)

def safe_redirect(value):
    p = urlsplit(str(value))
    return (len(str(value)) <= 2048 and bool(p.hostname) and not p.fragment
            and not p.username and not p.password and
            (p.scheme == "https" or (p.scheme == "http" and p.hostname in {"127.0.0.1","localhost","::1"})))

class PairingProvider:
    def __init__(self, base):
        self.base=base.rstrip("/")
        self.resource=self.base+"/mcp"
        self.lock=threading.RLock()
        self.clients={}
        self.pending={}
        self.codes={}
        self.access={}
        self.refresh={}
        self.pair_hash=None
        self.pair_until=0
        self.active=True

    def prune(self):
        now=time.time()
        for mapping in (self.pending,self.codes,self.access,self.refresh):
            for key,item in list(mapping.items()):
                if item[0]<=now: del mapping[key]

    def new_pairing_code(self):
        with self.lock:
            if not self.active: raise ValueError("remote session stopped")
            code=secret()
            self.pair_hash=digest(code)
            self.pair_until=time.time()+PAIR_TTL
            return code

    def close(self):
        with self.lock:
            self.active=False;self.pair_hash=None;self.pair_until=0
            for mapping in (self.clients,self.pending,self.codes,self.access,self.refresh):mapping.clear()

    async def get_client(self, client_id):
        with self.lock:
            return self.clients.get(client_id) if self.active else None

    async def register_client(self, client_info):
        with self.lock:
            if (not self.active or len(self.clients)>=MAX_CLIENTS
                or not client_info.redirect_uris or len(client_info.redirect_uris)>8
                or any(not safe_redirect(uri) for uri in client_info.redirect_uris)):
                raise RegistrationError("invalid_client_metadata","client registration unavailable or unsafe redirect URI")
            self.clients[client_info.client_id]=client_info

    async def authorize(self, client, params):
        with self.lock:
            self.prune()
            if not self.active or len(self.pending)>=MAX_PENDING:
                raise AuthorizeError("temporarily_unavailable","too many pending requests")
            if params.resource not in (None,self.resource):
                raise AuthorizeError("invalid_target","invalid resource")
            scopes=params.scopes or SCOPES[:]
            if not set(scopes)<=set(SCOPES) or "packet-tracker" not in scopes:
                raise AuthorizeError("invalid_scope","packet-tracker scope required")
            if not re.fullmatch(r"[A-Za-z0-9_-]{43}",params.code_challenge):
                raise AuthorizeError("invalid_request","S256 PKCE required")
            rid=secret()
            self.pending[rid]=(time.time()+PAIR_TTL,client.client_id,params,scopes)
            return self.base+"/pair?request="+rid

    def pending_info(self,rid):
        with self.lock:
            self.prune()
            item=self.pending.get(rid)
            if not self.active or not item:return None
            return str(item[2].redirect_uri)

    def approve(self,rid,pair):
        with self.lock:
            self.prune()
            item=self.pending.get(rid)
            if (not self.active or not item or self.pair_hash is None or time.time()>self.pair_until
                or not isinstance(pair,str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",pair)
                or not hmac.compare_digest(self.pair_hash,digest(pair))):
                return None
            self.pair_hash=None;self.pair_until=0
            # Invalidate other outstanding consent requests after a successful pairing.
            self.pending.clear()
            _,client_id,params,scopes=item
            code=secret();expires=time.time()+120
            entry=AuthorizationCode(code=code,scopes=scopes,expires_at=expires,client_id=client_id,
                 code_challenge=params.code_challenge,redirect_uri=params.redirect_uri,
                 redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,resource=self.resource)
            self.codes[digest(code)]=(expires,entry)
            fields={"code":code}
            if params.state is not None:fields["state"]=params.state
            return construct_redirect_uri(str(params.redirect_uri),**fields)

    async def load_authorization_code(self,client,authorization_code):
        with self.lock:
            self.prune();item=self.codes.get(digest(authorization_code))
            return item[1] if self.active and item and item[1].client_id==client.client_id else None

    def issue(self,client_id,scopes,family,deadline):
        now=int(time.time());access=secret()
        expiration=min(now+ACCESS_TTL,deadline)
        at=AccessToken(token=access,client_id=client_id,scopes=scopes,expires_at=expiration,resource=self.resource)
        self.access[digest(access)]=(expiration,at,family)
        refresh=None
        if "offline_access" in scopes:
            refresh=secret()
            rt=RefreshToken(token=refresh,client_id=client_id,scopes=scopes,expires_at=deadline,resource=self.resource)
            self.refresh[digest(refresh)]=(deadline,rt,family)
        return OAuthToken(access_token=access,refresh_token=refresh,expires_in=expiration-now,scope=" ".join(scopes))

    async def exchange_authorization_code(self,client,authorization_code):
        with self.lock:
            self.prune();item=self.codes.get(digest(authorization_code.code))
            if not self.active or not item or item[1].client_id!=client.client_id:
                raise TokenError("invalid_grant","authorization already used or expired")
            del self.codes[digest(authorization_code.code)]
            return self.issue(client.client_id,item[1].scopes,secret(),int(time.time())+REFRESH_TTL)

    async def load_refresh_token(self,client,refresh_token):
        with self.lock:
            self.prune();item=self.refresh.get(digest(refresh_token))
            return item[1] if self.active and item and item[1].client_id==client.client_id else None

    def revoke_family(self,family):
        for mapping in (self.access,self.refresh):
            for key,item in list(mapping.items()):
                if item[2]==family:del mapping[key]

    async def exchange_refresh_token(self,client,refresh_token,scopes):
        with self.lock:
            self.prune();item=self.refresh.get(digest(refresh_token.token))
            if not self.active or not item or item[1].client_id!=client.client_id:
                raise TokenError("invalid_grant","refresh token invalid or already used")
            if not set(scopes)<=set(item[1].scopes) or "packet-tracker" not in scopes:
                raise TokenError("invalid_scope","invalid scope")
            deadline,_,family=item
            self.revoke_family(family)
            return self.issue(client.client_id,scopes,family,int(deadline))

    async def load_access_token(self,token):
        with self.lock:
            self.prune();item=self.access.get(digest(token))
            return item[1] if self.active and item else None

    async def revoke_token(self,token):
        with self.lock:
            item=self.access.get(digest(token.token)) or self.refresh.get(digest(token.token))
            if item:self.revoke_family(item[2])

# All routes on the public sidecar enforce a fixed origin/host. The local
# control interface is on a different listener and never routed by Funnel.
class OriginGuard:
    def __init__(self,app,base):
        self.app=app;self.base=base;self.host=urlsplit(base).netloc
    async def __call__(self,scope,receive,send):
        if scope["type"]=="http":
            headers={}
            for key,value in scope["headers"]:headers.setdefault(key.lower(),[]).append(value)
            if headers.get(b"host")!=[self.host.encode()] or (b"origin" in headers and headers[b"origin"]!=[self.base.encode()]):
                await JSONResponse({"error":"invalid host or origin"},status_code=403)(scope,receive,send)
                return
        await self.app(scope,receive,send)

def make_app(sim,base):
    from tools.packet_tracker_mcp import create_server
    provider=PairingProvider(base)
    auth=AuthSettings(issuer_url=AnyHttpUrl(base),resource_server_url=AnyHttpUrl(provider.resource),
        required_scopes=["packet-tracker"],validate_token_resource=True,
        client_registration_options=ClientRegistrationOptions(enabled=True,valid_scopes=SCOPES,default_scopes=SCOPES),
        revocation_options=RevocationOptions(enabled=True))
    mcp=create_server(sim,auth=auth,auth_server_provider=provider,log_level="WARNING")
    headers={"Cache-Control":"no-store","Referrer-Policy":"same-origin",
        "Content-Security-Policy":"default-src 'none'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
        "X-Content-Type-Options":"nosniff"}
    @mcp.custom_route("/pair",methods=["GET","POST"])
    async def pair(request):
        if request.method=="GET":
            rid=request.query_params.get("request","")
            target=provider.pending_info(rid)
            if not target:return HTMLResponse("Pairing request expired. Restart the client connection.",status_code=400,headers=headers)
            mode="Configuration and verification" if sim.writable else "Read only"
            page=("<!doctype html><meta charset=utf-8><title>Packet Tracker pairing</title>"
                "<h1>Pair Packet Tracker</h1><p>Client callback: "+html.escape(target)+"</p><p>Access: "+mode+
                "</p><p>Generate a one-time pairing code inside your local Packet Tracker window. "
                "Only continue if you initiated this connection and recognise the callback.</p>"
                "<form method=post action=/pair><input type=hidden name=request value='"+html.escape(rid,quote=True)+"'>"
                "<label>Pairing code <input name=code type=password required autocomplete=off maxlength=64></label>"
                "<button type=submit>Approve connection</button></form>")
            # Permit the registered OAuth callback after the consent POST.
            # The page itself has no scripts or external resources.
            callback=urlsplit(target)
            callback_origin=callback.scheme+"://"+callback.netloc
            consent_headers={**headers,"Content-Security-Policy":
                "default-src 'none'; form-action 'self' "+callback_origin+"; frame-ancestors 'none'; base-uri 'none'"}
            return HTMLResponse(page,headers=consent_headers)
        if request.headers.get("origin")!=base:
            return HTMLResponse("Invalid origin",status_code=403,headers=headers)
        if request.headers.get("content-type","").split(";")[0]!="application/x-www-form-urlencoded":
            return HTMLResponse("Invalid form",status_code=400,headers=headers)
        raw=b""
        async for chunk in request.stream():
            raw+=chunk
            if len(raw)>4096:return HTMLResponse("Form too large",status_code=413,headers=headers)
        try:
            form=parse_qs(raw.decode("utf-8"),strict_parsing=True,max_num_fields=2)
            if set(form)!={"request","code"} or any(len(v)!=1 for v in form.values()):raise ValueError()
            redirect=provider.approve(form["request"][0],form["code"][0])
        except (ValueError,UnicodeError):redirect=None
        if not redirect:return HTMLResponse("Invalid or expired pairing code. Return to the client and try again.",status_code=403,headers=headers)
        return RedirectResponse(redirect,status_code=303,headers=headers)
    security=TransportSecuritySettings(enable_dns_rebinding_protection=True,allowed_hosts=[urlsplit(base).netloc],allowed_origins=[base])
    app=mcp.streamable_http_app(json_response=True,stateless_http=True,transport_security=security,
                                max_request_body_size=512*1024,max_sessions=32)
    return OriginGuard(app,base),provider
