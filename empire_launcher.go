//go:build windows

package main

import (
 "bytes"
 "encoding/json"
 "fmt"
 "io"
 "net/http"
 "net/url"
 "os"
 "path/filepath"
 "runtime"
 "strings"
 "sync"
 "syscall"
 "time"
 "unsafe"
)
var u32=syscall.NewLazyDLL("user32.dll")
var k32=syscall.NewLazyDLL("kernel32.dll")
var sh32=syscall.NewLazyDLL("shell32.dll")
var cw=u32.NewProc("CreateWindowExW")
var send=u32.NewProc("SendMessageW")
var hwnd,inst,font,serverEdit,pwEdit,statusText,botList,tradeList uintptr
var client=&http.Client{Timeout:12*time.Second,CheckRedirect:func(req *http.Request,via []*http.Request)error{return http.ErrUseLastResponse}}
var base,password string
var busy bool
var current []Bot
var mu sync.Mutex
var pending result
var generation uint64
const updateMsg=0x8001

type wc struct { Size,Style uint32; Proc uintptr; ClsExtra,WndExtra int32; Instance,Icon,Cursor,Background uintptr; Menu,Class *uint16; IconSmall uintptr }
type point struct{X,Y int32}
type message struct{Window uintptr; Message uint32; WParam,LParam uintptr; Time uint32; Point point; Private uint32}
type Bot struct {Name string; Enabled,Configured bool; Provider string; Balance,Pnl float64; Counts map[string]int}
type Trade struct{Bot,Name,Direction,Result string; Target int64; Pnl float64}
type Snapshot struct {Status string; Asset *struct{Name string}; Bots []Bot; Trades []Trade; DemoOnly bool `json:"demo_only"`}
type result struct{snapshot Snapshot; err error; gen uint64}
func wide(s string)*uint16{p,_:=syscall.UTF16PtrFromString(strings.ReplaceAll(s,"\x00",""));return p}
func ptr(s string)uintptr{return uintptr(unsafe.Pointer(wide(s)))}
func set(h uintptr,s string){u32.NewProc("SetWindowTextW").Call(h,ptr(s))}
func get(h uintptr)string{b:=make([]uint16,4096);u32.NewProc("GetWindowTextW").Call(h,uintptr(unsafe.Pointer(&b[0])),uintptr(len(b)));return syscall.UTF16ToString(b)}
func config()string{d,e:=os.UserConfigDir();if e!=nil{return ""};return filepath.Join(d,"Q8ROZ","server.txt")}
func control(parent uintptr,class,text string,style uint32,x,y,w,h int,id uintptr)uintptr{a,_,_:=cw.Call(0,ptr(class),ptr(text),uintptr(style),uintptr(x),uintptr(y),uintptr(w),uintptr(h),parent,id,inst,0);if font!=0{send.Call(a,0x30,font,1)};return a}
func button(parent uintptr,text string,x,y,w int,id uintptr){control(parent,"BUTTON",text,0x50010000,x,y,w,32,id)}
func request(base,key,path string,body []byte)(Snapshot,error){var s Snapshot;method:="GET";if body!=nil{method="POST"};r,e:=http.NewRequest(method,base+path,bytes.NewReader(body));if e!=nil{return s,e};r.Header.Set("Authorization","Bearer "+key);r.Header.Set("Content-Type","application/json");resp,e:=client.Do(r);if e!=nil{return s,fmt.Errorf("network or TLS error")};defer resp.Body.Close();if resp.StatusCode!=200{return s,fmt.Errorf("server HTTP %d",resp.StatusCode)};if body==nil{e=json.NewDecoder(io.LimitReader(resp.Body,4<<20)).Decode(&s);if e==nil&&!s.DemoOnly{e=fmt.Errorf("server is not DEMO ONLY")}};return s,e}
func refresh(action string,on bool){if busy||base==""||password==""{return};busy=true;address,key,g:=base,password,generation;go func(){var err error;if action!=""{b,_:=json.Marshal(map[string]bool{"enabled":on});_,err=request(address,key,"/empire/bots/"+url.PathEscape(action),b)};var s Snapshot;if err==nil{s,err=request(address,key,"/empire/status",nil)};mu.Lock();pending=result{s,err,g};mu.Unlock();u32.NewProc("PostMessageW").Call(hwnd,updateMsg,0,0)}()}
func connect(){raw:=strings.TrimRight(strings.TrimSpace(get(serverEdit)),"/");p:=get(pwEdit);a,e:=url.Parse(raw);if e!=nil||a.Scheme!="https"||a.Hostname()==""||a.User!=nil||a.Fragment!=""||a.RawQuery!=""||a.Path!=""||len(p)<12{set(statusText,"Enter HTTPS service origin and EMPIRE_PASSWORD (12+ characters).");return};if busy{return};generation++;base,password=raw,p;set(pwEdit,"");path:=config();if path!=""{_=os.MkdirAll(filepath.Dir(path),0700);_=os.WriteFile(path,[]byte(raw),0600)};set(statusText,"Connecting...");refresh("",false)}
func render(s Snapshot){name:="No market";if s.Asset!=nil{name=s.Asset.Name};set(statusText,"DEMO ONLY | EO: "+s.Status+" | "+name);idx,_,_:=send.Call(botList,0x188,0,0);selected:="";if idx<uintptr(len(current)){selected=current[idx].Name};current=s.Bots;send.Call(botList,0x184,0,0);for i,b:=range current{state:="STOPPED";if b.Enabled{state="RUNNING"};if !b.Configured{state+=" / KEY MISSING"};line:=fmt.Sprintf("%s   |   %s   |   $%.2f   |   W:%d L:%d P:%d   |   %s",b.Name,state,b.Balance,b.Counts["WIN"],b.Counts["LOSS"],b.Counts["PENDING"],b.Provider);send.Call(botList,0x180,0,ptr(line));if b.Name==selected{send.Call(botList,0x186,uintptr(i),0)}};if len(current)>0&&selected==""{send.Call(botList,0x186,0,0)};send.Call(tradeList,0x184,0,0);for _,t:=range s.Trades{line:=fmt.Sprintf("%s  |  %s  |  %s  |  %s  |  %s  |  $%.2f",time.Unix(t.Target,0).Local().Format("01-02 15:04"),t.Bot,t.Name,t.Direction,t.Result,t.Pnl);send.Call(tradeList,0x180,0,ptr(line))}}
func selected(on bool){idx,_,_:=send.Call(botList,0x188,0,0);if idx<uintptr(len(current)){refresh(current[idx].Name,on)}}
func browser(){if base!=""{sh32.NewProc("ShellExecuteW").Call(hwnd,ptr("open"),ptr(base),0,0,1)}}
func wnd(h uintptr,msg uint32,w,l uintptr)uintptr{switch msg{
case 1:
 font,_,_=syscall.NewLazyDLL("gdi32.dll").NewProc("GetStockObject").Call(17)
 control(h,"STATIC","Q8 ROZ / AI EMPIRE  |  Windows Control Center",0x50000000,20,14,850,25,0)
 control(h,"STATIC","Railway HTTPS URL",0x50000000,20,49,150,23,0)
 saved,_:=os.ReadFile(config());serverEdit=control(h,"EDIT",string(saved),0x50810080,175,45,680,26,101)
 control(h,"STATIC","Server password",0x50000000,20,83,150,22,0)
 pwEdit=control(h,"EDIT","",0x508100A0,175,80,450,26,102);button(h,"Connect",640,77,105,103);button(h,"Logout",750,77,105,104)
 statusText=control(h,"STATIC","Disconnected | DEMO ONLY",0x50000000,20,119,840,25,0)
 button(h,"Start all",20,155,130,105);button(h,"Stop all",160,155,130,106);button(h,"Start selected",300,155,140,107);button(h,"Stop selected",450,155,140,108);button(h,"Full chart / web",600,155,255,109)
 control(h,"STATIC","AI agents / virtual balances",0x50000000,20,202,830,22,0)
 botList=control(h,"LISTBOX","",0x50A10101,20,226,835,158,110)
 control(h,"STATIC","Recent paper observations (not broker settlement)",0x50000000,20,396,830,23,0)
 tradeList=control(h,"LISTBOX","",0x50A10101,20,420,835,204,111)
 u32.NewProc("SetTimer").Call(h,1,5000,0);return 0
case 0x0111:
 switch w&0xffff{case 103:connect();case 104:generation++;base="";password="";current=nil;set(statusText,"Disconnected | DEMO ONLY");send.Call(botList,0x184,0,0);send.Call(tradeList,0x184,0,0);case 105:refresh("all",true);case 106:refresh("all",false);case 107:selected(true);case 108:selected(false);case 109:browser()};return 0
case 0x0113:refresh("",false);return 0
case updateMsg:mu.Lock();r:=pending;mu.Unlock();busy=false;if r.gen!=generation{return 0};if r.err!=nil{set(statusText,"Connection error: "+r.err.Error())}else{render(r.snapshot)};return 0
case 2:u32.NewProc("KillTimer").Call(h,1);u32.NewProc("PostQuitMessage").Call(0);return 0
};r,_,_:=u32.NewProc("DefWindowProcW").Call(h,uintptr(msg),w,l);return r}
func main(){runtime.LockOSThread();inst,_,_=k32.NewProc("GetModuleHandleW").Call(0);cursor,_,_:=u32.NewProc("LoadCursorW").Call(0,32512);name:=wide("Q8ROZEmpireNative");c:=wc{Size:uint32(unsafe.Sizeof(wc{})),Proc:syscall.NewCallback(wnd),Instance:inst,Cursor:cursor,Background:16,Class:name};a,_,_:=u32.NewProc("RegisterClassExW").Call(uintptr(unsafe.Pointer(&c)));if a==0{return};hwnd,_,_=cw.Call(0,uintptr(unsafe.Pointer(name)),ptr("Q8 ROZ AI EMPIRE | DEMO"),0x00CA0000,0x80000000,0x80000000,900,690,0,0,inst,0);if hwnd==0{return};u32.NewProc("ShowWindow").Call(hwnd,5);u32.NewProc("UpdateWindow").Call(hwnd);var m message;for{r,_,_:=u32.NewProc("GetMessageW").Call(uintptr(unsafe.Pointer(&m)),0,0,0);if int32(r)<=0{break};u32.NewProc("TranslateMessage").Call(uintptr(unsafe.Pointer(&m)));u32.NewProc("DispatchMessageW").Call(uintptr(unsafe.Pointer(&m)))}}
