//go:build windows

package main

import (
 "net/url"
 "os"
 "path/filepath"
 "runtime"
 "strings"
 "syscall"
 "unsafe"
)

var user32 = syscall.NewLazyDLL("user32.dll")
var kernel32 = syscall.NewLazyDLL("kernel32.dll")
var shell32 = syscall.NewLazyDLL("shell32.dll")
var createWindow = user32.NewProc("CreateWindowExW")
var defWindow = user32.NewProc("DefWindowProcW")
var send = user32.NewProc("SendMessageW")
var edit uintptr
var instance uintptr
var font uintptr

type windowClass struct {
 Size, Style uint32
 WndProc uintptr
 ClsExtra, WndExtra int32
 Instance, Icon, Cursor, Background uintptr
 Menu, Class *uint16
 IconSmall uintptr
}
type point struct{ X,Y int32 }
type message struct { Window uintptr; Message uint32; WParam,LParam uintptr; Time uint32; Point point; Private uint32 }
func wide(s string) *uint16 { p,_:=syscall.UTF16PtrFromString(s); return p }
func ptr(s string) uintptr { return uintptr(unsafe.Pointer(wide(s))) }
func dialog(hwnd uintptr,s string) {user32.NewProc("MessageBoxW").Call(hwnd,ptr(s),ptr("Q8 ROZ AI EMPIRE"),0x30)}
func config() string { d,e:=os.UserConfigDir(); if e!=nil{return ""}; return filepath.Join(d,"Q8ROZ","server.txt") }
func control(parent uintptr, class,text string, style uint32,x,y,w,h int,id uintptr) uintptr {
 a,_,_:=createWindow.Call(0,ptr(class),ptr(text),uintptr(style),uintptr(x),uintptr(y),uintptr(w),uintptr(h),parent,id,instance,0)
 if font!=0 {send.Call(a,0x30,font,1)};return a
}
func openDashboard(hwnd uintptr){
 buf:=make([]uint16,2048);user32.NewProc("GetWindowTextW").Call(edit,uintptr(unsafe.Pointer(&buf[0])),uintptr(len(buf)))
 raw:=strings.TrimSpace(syscall.UTF16ToString(buf));u,e:=url.Parse(raw)
 if e!=nil||u.Scheme!="https"||u.Hostname()==""||u.User!=nil||u.Fragment!=""||u.RawQuery!="" {dialog(hwnd,"Enter the HTTPS Railway service URL (without a password, query, or fragment).");return}
 path:=config();if path!=""{_ =os.MkdirAll(filepath.Dir(path),0700);_ =os.WriteFile(path,[]byte(raw),0600)}
 r,_,_:=shell32.NewProc("ShellExecuteW").Call(hwnd,ptr("open"),ptr(raw),0,0,1)
 if r<=32 {dialog(hwnd,"Could not open the dashboard in your browser.")}
}
func wndProc(hwnd uintptr,msg uint32,w,l uintptr) uintptr {
 switch msg {
 case 0x0001:
  font,_,_=syscall.NewLazyDLL("gdi32.dll").NewProc("GetStockObject").Call(17)
  control(hwnd,"STATIC","Q8 ROZ  /  AI EMPIRE",0x50000000,24,20,480,24,0)
  control(hwnd,"STATIC","DEMO ONLY - Railway dashboard",0x50000000,24,50,480,22,0)
  control(hwnd,"STATIC","HTTPS service URL:",0x50000000,24,88,460,24,0)
  saved,_:=os.ReadFile(config());edit=control(hwnd,"EDIT",string(saved),0x50810080,24,114,470,28,101)
  control(hwnd,"BUTTON","Open control dashboard",0x50010001,24,160,470,42,102)
  control(hwnd,"STATIC","The dashboard opens in your browser. No API keys are stored here.",0x50000000,24,220,480,40,0)
  return 0
 case 0x0111:if w&0xffff==102{openDashboard(hwnd);return 0}
 case 0x0002:user32.NewProc("PostQuitMessage").Call(0);return 0
 }
 r,_,_:=defWindow.Call(hwnd,uintptr(msg),w,l);return r
}
func main(){
 runtime.LockOSThread()
 instance,_,_=kernel32.NewProc("GetModuleHandleW").Call(0)
 cursor,_,_:=user32.NewProc("LoadCursorW").Call(0,32512)
 name:=wide("Q8ROZEmpireLauncher")
 wc:=windowClass{Size:uint32(unsafe.Sizeof(windowClass{})),WndProc:syscall.NewCallback(wndProc),Instance:instance,Cursor:cursor,Background:16,Class:name}
 a,_,_:=user32.NewProc("RegisterClassExW").Call(uintptr(unsafe.Pointer(&wc)));if a==0{return}
 hwnd,_,_:=createWindow.Call(0,uintptr(unsafe.Pointer(name)),ptr("Q8 ROZ AI EMPIRE | DEMO"),0x00CA0000,0x80000000,0x80000000,550,330,0,0,instance,0)
 if hwnd==0{return};user32.NewProc("ShowWindow").Call(hwnd,5);user32.NewProc("UpdateWindow").Call(hwnd)
 var m message
 for {r,_,_:=user32.NewProc("GetMessageW").Call(uintptr(unsafe.Pointer(&m)),0,0,0);if int32(r)<=0{break};user32.NewProc("TranslateMessage").Call(uintptr(unsafe.Pointer(&m)));user32.NewProc("DispatchMessageW").Call(uintptr(unsafe.Pointer(&m)))}
}
