"""Install with adapters.py under a separate trusted UID. No remote debugging port."""
import base64, ipaddress, json, os, socket, sys, urllib.parse
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from adapters import origin, peer


def _page_parts(page_url):
    u=urllib.parse.urlsplit(page_url)
    if u.scheme!='https' or u.port is not None or u.username is not None or u.password is not None or not u.hostname:
        raise PermissionError()
    return origin('https://'+u.hostname),u.path


def _bad_ip(ip):
    if getattr(ip, 'ipv4_mapped', None) is not None and _bad_ip(ip.ipv4_mapped):
        return True
    return not ip.is_global


def _sockets_blocked():
    try:
        with socket.socket():
            return False
    except PermissionError:
        return True
    except OSError:
        return False


def _check_free_url(page_url):
    u=urllib.parse.urlsplit(str(page_url or ''))
    if u.scheme!='https' or u.port is not None or u.username is not None or u.password is not None or not u.hostname:
        raise PermissionError()
    h=u.hostname.lower().rstrip('.')
    if h in ('localhost','ip6-localhost') or h.endswith(('.local','.internal')):raise PermissionError()
    try:
        ip=ipaddress.ip_address(h)
        if _bad_ip(ip):raise PermissionError()
    except ValueError:
        try:
            infos=socket.getaddrinfo(h,None)
            if not infos:raise PermissionError()
            for _,_,_,_,sa in infos:
                ip=ipaddress.ip_address(sa[0].split('%')[0])
                if _bad_ip(ip):
                    raise PermissionError()
        except OSError:
            if not _sockets_blocked():
                raise PermissionError()
        except RuntimeError as e:
            if 'network forbidden' not in str(e):raise
    return origin('https://'+u.hostname),u.path


class Viewer:
    def __init__(self,browser,sites):
        self.browser,self.sites=browser,sites
        self.ctx=None

    def act(self,op,key,expected,extra=None):
        site=self.sites[key]
        free=key=='__free__' and site.get('allow_free') is True
        if free:
            if op=='vault':raise PermissionError()
            if op in ('open','goto'):
                _check_free_url(extra)
                url=str(extra)
            else:url=getattr(getattr(self,'page',None),'url','')
        else:
            url=site['url']
            if origin(url)!=expected:raise PermissionError()
        if op=='open':
            if self.ctx:self.ctx.close()
            self.ctx=self.browser.new_context(no_viewport=True,locale='ko-KR',accept_downloads=False,service_workers='block')
            def restrict(route):
                u=route.request.url
                if free:
                    try:_check_free_url(u);route.continue_()
                    except Exception:route.abort()
                elif u==expected or u.startswith(expected+'/'):route.continue_()
                else:route.abort()
            self.ctx.route('**/*',restrict)
            self.page=self.ctx.new_page();self.key=key
            self.page.set_default_timeout(10000)
            self.page.goto(url,wait_until='domcontentloaded')
        p=self.page
        p_origin,p_path=_check_free_url(p.url) if free else _page_parts(p.url)
        if self.key!=key or self.ctx.pages!=[p] or (not free and (p_origin!=expected or p.evaluate('location.origin')!=expected)):
            raise PermissionError()
        p.bring_to_front()
        if op=='open':return True
        if op=='goto':
            if free:_check_free_url(extra)
            elif _page_parts(str(extra))[0]!=expected:raise PermissionError()
            p.goto(str(extra),wait_until='domcontentloaded')
            return True if free else _page_parts(p.url)[0]==expected
        if op=='read':
            return (p.inner_text('body') or '')[:4000]
        if op=='screenshot':
            raw=p.screenshot(type='jpeg',quality=75)
            return {'image_b64':base64.b64encode(raw).decode()}
        if op=='scroll':
            p.mouse.wheel(0,max(-5000,min(5000,int(extra or 600))))
            return True
        if op=='click':
            p.locator(site['button']).click()
            return True if free else _page_parts(p.url)[0]==expected
        if op=='click_sel':
            if not isinstance(extra,str) or not extra.strip():raise ValueError()
            p.locator(extra).first.click()
            return True if free else _page_parts(p.url)[0]==expected
        if op=='type_sel':
            if not isinstance(extra,(list,tuple)) or len(extra)!=2:raise ValueError()
            sel,val=extra
            if not isinstance(sel,str) or not isinstance(val,str) or 'password' in sel.lower():raise PermissionError()
            loc=p.locator(sel).first
            if (loc.get_attribute('type') or '').strip().lower()=='password':raise PermissionError()
            if 'password' in (loc.get_attribute('autocomplete') or '').strip().lower():raise PermissionError()
            loc.fill(val)
            return True
        if op!='vault' or p_path!=urllib.parse.urlsplit(url).path or len(p.frames)!=1:raise PermissionError()
        cred=Path(os.environ['CREDENTIALS_DIRECTORY'])/('login-'+key)
        item=json.loads(cred.read_text())
        if item['origin']!=expected or not item['password']:raise PermissionError()
        # Atomic origin, form and field check at the point of insertion. No submit.
        return p.evaluate("""([url,o,user,pw])=>{
            const u0=new URL(url), u1=new URL(location.href);
            if(u1.origin!==o || u1.pathname!==u0.pathname || location.origin!==o || top!==self)return false;
            const fields=document.querySelectorAll('input[type=password]');
            const f=fields[0], u=document.querySelector('input[autocomplete=username]');
            if(fields.length!==1||!f.form||!u||u.form!==f.form||f.autocomplete==='new-password'||
               !['text','email'].includes(u.type)||!u.offsetWidth||!f.offsetWidth||
               new URL(f.form.action).origin!==o||f.form.method!=='post')return false;
            const setVal=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
            for(const [el,val] of [[u,user],[f,pw]]){
                setVal.call(el,val);
                el.dispatchEvent(new Event('input',{bubbles:true}));
                el.dispatchEvent(new Event('change',{bubbles:true}));
            }
            return f.type==='password' && f.value===pw;
        }""",[url,expected,item['username'],item['password']]) is True


def serve(viewer,uid):
    if uid in (0,os.getuid()):raise PermissionError()
    sock_path=Path(os.environ.get('RELAY_BROWSER_SOCK','/run/taemong/browser.sock'))
    if sock_path.is_socket():sock_path.unlink()
    with socket.socket(socket.AF_UNIX) as server:
        os.umask(0o117)
        server.bind(str(sock_path));server.listen(4)
        while True:
            with server.accept()[0] as client:
                try:
                    if peer(client)!=uid:continue
                    client.settimeout(3)
                    ok=viewer.act(*json.loads(client.makefile('rb').readline(8192)))
                except Exception:ok=False
                try:
                    if isinstance(ok,dict):client.sendall(json.dumps(ok,ensure_ascii=False).encode()+b'\n')
                    elif isinstance(ok,str):client.sendall(json.dumps({'text':ok},ensure_ascii=False).encode()+b'\n')
                    else:client.sendall(b'1' if ok else b'0')
                except OSError:pass


if __name__=='__main__':
    from playwright.sync_api import sync_playwright
    cfg=json.loads(Path(os.environ.get('RELAY_BROWSER_CONF','/etc/taemong/browser.json')).read_text())
    os.environ['DISPLAY']=':1'
    with sync_playwright() as pw:
        proxy_url=cfg.get('proxy','socks5://127.0.0.1:1080')
        launch_opts=dict(headless=False,chromium_sandbox=True,
            env={k:os.environ[k] for k in ('HOME','DISPLAY','XAUTHORITY','PATH','LANG') if k in os.environ},
            args=['--start-maximized','--lang=ko-KR','--disable-background-networking','--force-webrtc-ip-handling-policy=disable_non_proxied_udp'])
        if proxy_url:launch_opts['proxy']={'server':proxy_url,'bypass':'<-loopback>'}
        browser=pw.chromium.launch(**launch_opts)
        serve(Viewer(browser,cfg['sites']),int(cfg['relay_uid']))
