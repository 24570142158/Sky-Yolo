using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Threading;
using Microsoft.Win32.SafeHandles;
using Zhuiguang.Interop;
using Json = System.Collections.Generic.Dictionary<string, object>;

namespace Zhuiguang.Services
{
    // All messages and response callbacks run on the owning UI dispatcher.
    internal sealed class YoloClient
    {
        private readonly Dispatcher dispatcher;
        private Process liveProcess;
        private SafeFileHandle workflowJob;
        private int sequence;

        public event Action<Json> EventReceived;
        public event Action<Json> RequestFailed;
        public event Action<string> Failed;
        public event Action<int> Exited;

        internal YoloClient(Dispatcher dispatcher)
        {
            this.dispatcher = dispatcher;
        }

        public bool IsStarted => liveProcess != null;

        private readonly JavaScriptSerializer json = new JavaScriptSerializer();
        private readonly Dictionary<string, Action<Json>> pending = new Dictionary<string, Action<Json>>();

        public void Start()
        {
            if (IsStarted) return;
            var process = new Process();
            try
            {
                var root = Path.GetDirectoryName(typeof(YoloClient).Assembly.Location);
                if (!File.Exists(Path.Combine(root, "desktop.py")))
                    throw new FileNotFoundException("找不到 standalone/desktop.py，请完整复制 YOLO 目录");
                var command = Environment.GetEnvironmentVariable("SKY_YOLO_PYTHON");
                var arguments = "-X utf8 -u -B desktop.py";
                if (!File.Exists(command))
                {
                    command = Environment.GetEnvironmentVariable("ComSpec") ?? "cmd.exe";
                    arguments = "/d /c conda run --no-capture-output -n yolo-sky python " + arguments;
                }
                process.StartInfo = new ProcessStartInfo
                {
                    FileName = command, Arguments = arguments,
                    WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true,
                    RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
                    StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
                };
                process.EnableRaisingEvents = true;
                process.OutputDataReceived += (sender, e) =>
                {
                    if (!string.IsNullOrWhiteSpace(e.Data)) dispatcher.BeginInvoke(new Action(() =>
                    {
                        if (process != liveProcess) return;
                        try { Receive(json.Deserialize<Json>(e.Data)); }
                        catch (Exception ex) { Failed?.Invoke("检测服务消息无效 · " + ex.Message); }
                    }));
                };
                process.ErrorDataReceived += (sender, e) =>
                {
                    if (!string.IsNullOrWhiteSpace(e.Data)) Debug.WriteLine(e.Data);
                };
                process.Exited += (sender, e) => dispatcher.BeginInvoke(new Action(() =>
                {
                    if (process != liveProcess) return;
                    var code = process.ExitCode;
                    ReleaseProcess(process);
                    Exited?.Invoke(code);
                }));
                if (!process.Start()) throw new InvalidOperationException("无法启动检测服务");
                liveProcess = process;
                workflowJob = ProcessJob.TryAttach(process.Handle);
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
            }
            catch
            {
                if (liveProcess == null) process.Dispose();
                else Shutdown();
                throw;
            }
        }

        public void Send(string method, object parameters = null, Action<Json> done = null)
        {
            if (liveProcess == null) return;
            var id = (++sequence).ToString();
            if (done != null) pending[id] = done;
            try
            {
                var request = new { type = "request", id, method, @params = parameters ?? new object() };
                var bytes = Encoding.UTF8.GetBytes(json.Serialize(request) + "\n");
                var input = liveProcess.StandardInput.BaseStream;
                input.Write(bytes, 0, bytes.Length);
                input.Flush();
            }
            catch (Exception ex)
            {
                pending.Remove(id);
                if (method != "system.shutdown") Failed?.Invoke("检测服务连接中断 · " + ex.Message);
            }
        }

        private void Receive(Json message)
        {
            if ((string)message["type"] != "response")
            {
                EventReceived?.Invoke(message);
                return;
            }

            var id = (string)message["id"];
            Action<Json> done = null;
            if (id != null)
            {
                pending.TryGetValue(id, out done);
                pending.Remove(id);
            }
            if ((bool)message["success"]) done?.Invoke((Json)message["result"]);
            else RequestFailed?.Invoke((Json)message["error"]);
        }

        public void Shutdown()
        {
            var process = liveProcess;
            if (process == null) return;
            try
            {
                if (!process.HasExited)
                {
                    Send("system.shutdown");
                    process.StandardInput.Close();
                    if (!process.WaitForExit(6000) && workflowJob == null)
                    {
                        using (var killer = Process.Start(new ProcessStartInfo("taskkill.exe", "/PID " + process.Id + " /T /F")
                            { UseShellExecute = false, CreateNoWindow = true })) killer?.WaitForExit(2000);
                    }
                }
            }
            catch (Exception error) { Debug.WriteLine(error); }
            finally
            {
                ReleaseProcess(process);
            }
        }

        private void ReleaseProcess(Process process)
        {
            liveProcess = null;
            pending.Clear();
            workflowJob?.Dispose();
            workflowJob = null;
            process.Dispose();
        }
    }
}
