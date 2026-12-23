#!/usr/bin/env python3
# 單組影片壓縮樣本(給子 session 平行處理用):
#   GRAPH_CLIENT_ID=<應用程式 id> python3 onedrive_compress_sample.py login
#   GRAPH_CLIENT_ID=<應用程式 id> python3 onedrive_compress_sample.py run <樣本編號> <crf> <OneDrive 項目 id>
# 登入憑證只存 ~/.cache/vj_ms.json(權限 600);腳本內沒有任何憑證。
import sys,os,json,csv,time,subprocess,re,requests,urllib.parse as up
CID=os.environ.get('GRAPH_CLIENT_ID','').strip() or sys.exit('請先設定環境變數 GRAPH_CLIENT_ID(OneDrive 應用程式 id,不是密碼)');AUTH='https://login.microsoftonline.com/common/oauth2/v2.0'
SC='Files.ReadWrite.All offline_access';B='https://graph.microsoft.com/v1.0/me/drive'
CP=os.path.expanduser('~/.cache/vj_ms.json');_t={}
def login():
    d=requests.post(AUTH+'/devicecode',data={'client_id':CID,'scope':SC}).json();print(d['message'],flush=True)
    while True:
        time.sleep(d.get('interval',5));r=requests.post(AUTH+'/token',data={'client_id':CID,'grant_type':'urn:ietf:params:oauth:grant-type:device_code','device_code':d['device_code']}).json()
        if 'access_token' in r:break
        if r.get('error')!='authorization_pending':sys.exit('login failed: '+str(r.get('error')))
    os.makedirs(os.path.dirname(CP),exist_ok=True);open(CP,'w').write(json.dumps({'refresh_token':r['refresh_token']}));os.chmod(CP,0o600);print('登入完成')
def tok():
    if _t.get('x') and time.time()<_t['exp']:return _t['x']
    rt=json.load(open(CP))['refresh_token'];r=requests.post(AUTH+'/token',data={'client_id':CID,'grant_type':'refresh_token','refresh_token':rt,'scope':SC}).json()
    if 'access_token' not in r:sys.exit('token error')
    if r.get('refresh_token'):open(CP,'w').write(json.dumps({'refresh_token':r['refresh_token']}));os.chmod(CP,0o600)
    _t['x']=r['access_token'];_t['exp']=time.time()+int(r.get('expires_in',3600))-120;return _t['x']
def req(m,url,**kw):
    for i in range(10):
        try:r=requests.request(m,url,headers={'Authorization':'Bearer '+tok()},timeout=120,**kw)
        except Exception:time.sleep(5);continue
        if r.status_code in(429,500,502,503,504):time.sleep(min(90,int(r.headers.get('Retry-After',2**i))));continue
        return r
    return r
def probe(p):return json.loads(subprocess.run(['ffprobe','-v','error','-print_format','json','-show_streams','-show_format',p],capture_output=True,text=True).stdout)
def upload(parent,name,path,ct=None,mt=None):
    item={'@microsoft.graph.conflictBehavior':'replace'}
    if ct:item['fileSystemInfo']={'createdDateTime':ct,'lastModifiedDateTime':mt}
    su=req('POST',f"{B}/items/{parent}:/{up.quote(name)}:/createUploadSession",json={'item':item}).json()['uploadUrl'];n=os.path.getsize(path);f=open(path,'rb');pos=0;CH=327680*32;res=None
    while pos<n:
        d=f.read(CH)
        for t in range(8):
            try:rr=requests.put(su,data=d,headers={'Content-Length':str(len(d)),'Content-Range':f'bytes {pos}-{pos+len(d)-1}/{n}'},timeout=300)
            except Exception:time.sleep(5);continue
            if rr.status_code in(200,201,202):break
            time.sleep(5)
        pos+=len(d)
        if rr.status_code in(200,201):res=rr.json()
    assert res and res['size']==n;return res['id']
def run(idx,crf,iid):
    meta=req('GET',f"{B}/items/{iid}?select=name,size,fileSystemInfo,@microsoft.graph.downloadUrl").json()
    size=meta['size'];fs=meta['fileSystemInfo'];stem=os.path.splitext(meta['name'])[0];newname=stem+'_h265.mp4'
    src='src.mp4';out='out.mp4'
    with requests.get(meta['@microsoft.graph.downloadUrl'],stream=True,timeout=300) as r:
        r.raise_for_status();f=open(src,'wb')
        for ch in r.iter_content(1<<20):f.write(ch)
        f.close()
    assert os.path.getsize(src)==size
    pm=probe(src);od=float(pm['format']['duration'])
    subprocess.run(['ffmpeg','-v','error','-y','-i',src,'-map','0','-c:v','libx265','-preset','medium','-crf',str(crf),'-pix_fmt','yuv420p10le','-x265-params','log-level=error','-c:a','copy','-c:s','copy','-tag:v','hvc1','-map_metadata','0',out],check=True)
    nm=probe(out);nd=float(nm['format']['duration']);ns=os.path.getsize(out)
    ve=subprocess.run(['ffmpeg','-v','error','-i',out,'-f','null','-'],capture_output=True,text=True);errs=len([l for l in ve.stderr.splitlines() if l.strip()])
    st='ok';note=''
    if abs(nd-od)>1.0:st='bad';note=f'duration {od:.1f}->{nd:.1f}'
    if errs:st='bad';note+=f' decode errors {errs}'
    na=lambda m:len([x for x in m['streams'] if x['codec_type']=='audio'])
    if na(nm)!=na(pm):st='bad';note+=' audio streams'
    fl='[0:v]format=yuv420p10le[a];[1:v]format=yuv420p10le[b];[a]split[a1][a2];[b]split[b1][b2];[a1][b1]psnr=stats_file=ps.log;[a2][b2]ssim=stats_file=ss.log'
    subprocess.run(['ffmpeg','-v','error','-y','-i',src,'-i',out,'-filter_complex',fl,'-f','null','-'],check=True)
    ps=[min(float(x),60) for x in re.findall(r'psnr_y:([\d.inf]+)',open('ps.log').read())];ss=[float(x) for x in re.findall(r'Y:([\d.]+)',open('ss.log').read())]
    pa=round(sum(ps)/len(ps),2);sa=round(sum(ss)/len(ss),4);cid=''
    root=req('GET',f"{B}/root:/{up.quote('FromGoogleDrive/Drive整理紀錄/預覽與計畫/影片壓縮正式樣本_20261223')}").json()['id']
    sub=req('GET',f"{B}/items/{root}:/{up.quote('CRF%d'%crf)}").json()['id']
    if st=='ok':cid=upload(sub,newname,out,fs['createdDateTime'],fs['lastModifiedDateTime'])
    row=[idx,'(見 sel)',meta['name'],size,crf,newname,ns,round((ns/size-1)*100,1),round(od,1),round(nd,1),errs,pa,sa,'',cid,st,note]
    with open('row.csv','w',newline='',encoding='utf-8-sig') as f:csv.writer(f).writerow(row)
    upload(root,f'紀錄_樣本{idx}_CRF{crf}.csv','row.csv');print(row[3:],flush=True)
if __name__=='__main__':
    if sys.argv[1]=='login':login()
    else:run(int(sys.argv[2]),int(sys.argv[3]),sys.argv[4])
