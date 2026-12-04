// Служба Windows для веб-приложения «Учёт поставок сырья».
// Запускает uvicorn как дочерний процесс и корректно останавливает его.
// Сборка: csc /target:exe /out:MilkService.exe MilkService.cs /r:System.ServiceProcess.dll

using System;
using System.Diagnostics;
using System.IO;
using System.ServiceProcess;

public class MilkService : ServiceBase
{
    private Process _child;
    private string _root = @"C:\moloko";
    private string _log = @"C:\moloko\logs\service.log";

    public MilkService()
    {
        ServiceName = "MilkSupply";
    }

    protected override void OnStart(string[] args)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(_log));
        var python = Path.Combine(_root, @".venv\Scripts\python.exe");
        var info = new ProcessStartInfo
        {
            FileName = python,
            Arguments = "-m uvicorn app.main:app --host 0.0.0.0 --port 8000",
            WorkingDirectory = _root,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };
        info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        info.EnvironmentVariables["PYTHONUTF8"] = "1";

        _child = new Process { StartInfo = info, EnableRaisingEvents = true };
        _child.OutputDataReceived += (s, e) => Write(e.Data);
        _child.ErrorDataReceived += (s, e) => Write(e.Data);
        _child.Start();
        _child.BeginOutputReadLine();
        _child.BeginErrorReadLine();
        Write("=== служба запущена, PID " + _child.Id + " ===");
    }

    protected override void OnStop()
    {
        try
        {
            if (_child != null && !_child.HasExited)
            {
                _child.Kill();
                _child.WaitForExit(10000);
            }
        }
        catch (Exception ex) { Write("остановка: " + ex.Message); }
        Write("=== служба остановлена ===");
    }

    private void Write(string line)
    {
        if (string.IsNullOrEmpty(line)) return;
        try
        {
            File.AppendAllText(_log, DateTime.Now.ToString("HH:mm:ss ") + line + Environment.NewLine, System.Text.Encoding.UTF8);
        }
        catch { }
    }

    public static void Main()
    {
        ServiceBase.Run(new MilkService());
    }
}
