@echo off
cd /d "%~dp0"
setlocal
set "fx=%windir%\Microsoft.NET\Framework64\v4.0.30319"
"%fx%\csc.exe" /nologo /optimize+ /out:.win\SkyBridge.exe /r:"%fx%\WPF\UIAutomationClient.dll" /r:"%fx%\WPF\UIAutomationTypes.dll" /r:"%fx%\WPF\WindowsBase.dll" /r:"%windir%\Microsoft.NET\assembly\GAC_MSIL\System.Speech\v4.0_4.0.0.0__31bf3856ad364e35\System.Speech.dll" /r:System.Web.Extensions.dll SkyBridge.cs
