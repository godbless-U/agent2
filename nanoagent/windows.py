"""Explicit read-only Windows accessibility capture; never automatic polling."""
import ctypes, os, subprocess

def foreground():
    if os.name!='nt': return 0,''
    from ctypes import wintypes as w
    u=ctypes.windll.user32; u.GetForegroundWindow.restype=w.HWND; u.GetWindowTextW.argtypes=[w.HWND,w.LPWSTR,ctypes.c_int]
    hwnd=u.GetForegroundWindow(); buf=ctypes.create_unicode_buffer(512); u.GetWindowTextW(hwnd,buf,len(buf)); return int(hwnd or 0),buf.value

def read_window(hwnd,timeout):
    if os.name!='nt' or hwnd<=0: raise ValueError('Windows UI Automation only')
    # hwnd is strictly an integer. Never interpolate page text or user shell commands.
    script=r'''
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$root=[System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]::new(HANDLE))
$walker=[System.Windows.Automation.TreeWalker]::ControlViewWalker
$q=[System.Collections.Generic.Queue[System.Windows.Automation.AutomationElement]]::new()
$q.Enqueue($root);$i=0;$chars=0
while($q.Count -gt 0 -and $i -lt 350 -and $chars -lt 28000){
 $e=$q.Dequeue();$i++
 try {
  if(-not $e.Current.IsPassword){
   $line=$e.Current.Name
   $v=$null
   if($e.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern,[ref]$v)){$line += ' | '+$v.Current.Value}
   if($line.Length -gt 1500){$line=$line.Substring(0,1500)}
   if($line){[Console]::WriteLine($line);$chars+=$line.Length}
   $child=$walker.GetFirstChild($e);$n=0
   while($child -and $n -lt 100 -and $q.Count -lt 350){$q.Enqueue($child);$n++;$child=$walker.GetNextSibling($child)}
  }
 }catch{}
}
'''.replace('HANDLE',str(hwnd))
    r=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],capture_output=True,timeout=min(timeout,25),check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    text=r.stdout.decode('utf-8','replace').strip()
    return text[:40000]+'\n[UIA bounded read; some content may be unavailable.]'
