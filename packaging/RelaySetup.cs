using System;
using System.IO;
using System.IO.Compression;
using System.Diagnostics;
using System.Speech.Synthesis;
using System.Security.Cryptography;
using System.Text;
using System.Reflection;

internal static class RelaySetup
{
    private const string Version = "__PACKAGE_VERSION__";
    private const string PayloadSHA = "__PAYLOAD_SHA256__";
    private static void Speak(string text)
    { try { using (var s = new SpeechSynthesizer()) { s.Speak(text); } } catch {} }

    // ZipArchive must see offsets relative to its own ZIP, not the preceding PE.
    private sealed class PayloadStream : Stream
    {
        private readonly Stream file; private readonly long start, size;
        private long pos;
        public PayloadStream(Stream f, long offset, long length) { file=f; start=offset; size=length; }
        public override bool CanRead { get { return true; } }
        public override bool CanSeek { get { return true; } }
        public override bool CanWrite { get { return false; } }
        public override long Length { get { return size; } }
        public override long Position { get { return pos; } set { Seek(value, SeekOrigin.Begin); } }
        public override int Read(byte[] buffer, int offset, int count) {
            int wanted = (int)Math.Min(count, size-pos); if (wanted<=0) return 0;
            file.Position=start+pos; int got=file.Read(buffer, offset, wanted); pos+=got; return got;
        }
        public override long Seek(long offset, SeekOrigin origin) {
            long next=origin==SeekOrigin.Begin?offset:origin==SeekOrigin.Current?pos+offset:size+offset;
            if (next<0 || next>size) throw new IOException("Invalid package seek.");
            pos=next; return pos;
        }
        public override void Flush() {}
        public override void SetLength(long x) { throw new NotSupportedException(); }
        public override void Write(byte[] b,int o,int c) { throw new NotSupportedException(); }
    }

    private static void Extract(string target)
    {
        if (Directory.Exists(target) || File.Exists(target))
            throw new IOException("The destination already exists: " + target);
        string root = Path.GetFullPath(target).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        using (var file = new FileStream(Assembly.GetExecutingAssembly().Location, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            file.Seek(-16, SeekOrigin.End);
            byte[] marker = new byte[8];
            if (file.Read(marker,0,8)!=8 || Encoding.ASCII.GetString(marker)!="RELAYZIP") throw new IOException("Missing installer payload.");
            byte[] lengthBytes=new byte[8]; if(file.Read(lengthBytes,0,8)!=8) throw new IOException("Invalid package.");
            long length=BitConverter.ToInt64(lengthBytes,0);
            long offset=file.Length-16-length;
            if (length<100*1024*1024 || offset<=0) throw new IOException("Invalid payload length.");
            using (var payload = new PayloadStream(file, offset, length))
            {
                using (var sha = SHA256.Create())
                {
                    string actual=BitConverter.ToString(sha.ComputeHash(payload)).Replace("-","").ToLowerInvariant();
                    if (!String.Equals(actual,PayloadSHA,StringComparison.OrdinalIgnoreCase)) throw new IOException("Installer integrity check failed. Redownload Relay.");
                }
                payload.Position=0;
                using (var zip = new ZipArchive(payload, ZipArchiveMode.Read))
                {
                    long needed=0; foreach(var entry in zip.Entries) needed+=entry.Length;
                    var drive=new DriveInfo(Path.GetPathRoot(root));
                    if(drive.AvailableFreeSpace < needed+256L*1024*1024) throw new IOException("Not enough free disk space to install Relay.");
                    Directory.CreateDirectory(target);
                    foreach (ZipArchiveEntry entry in zip.Entries)
                    {
                        string dest = Path.GetFullPath(Path.Combine(root, entry.FullName));
                        if (!dest.StartsWith(root, StringComparison.OrdinalIgnoreCase)) throw new IOException("Invalid package entry.");
                        if (String.IsNullOrEmpty(entry.Name)) { Directory.CreateDirectory(dest); continue; }
                        Directory.CreateDirectory(Path.GetDirectoryName(dest));
                        using (Stream input = entry.Open())
                        using (FileStream output = new FileStream(dest, FileMode.CreateNew, FileAccess.Write))
                            input.CopyTo(output,1024*1024);
                    }
                }
            }
        }
        foreach (string f in new[] {"relay.exe", "relay-cli.exe", "_internal/python312.dll",
                                   "models/piper/en_US-ljspeech-medium.onnx", "models/local/runtime/llama-server.exe",
                                   "models/local/Qwen3VL-2B-Instruct-Q4_K_M.gguf", "models/local/mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf"})
            if (!File.Exists(Path.Combine(root,f))) throw new IOException("Package is incomplete: " + f);
    }

    private static int Main(string[] args)
    {
        try
        {
            Console.Title = "Relay Setup " + Version;
            if (args.Length == 2 && args[0] == "--extract-to")
            { Extract(Path.GetFullPath(args[1])); Console.WriteLine("EXTRACTION_OK"); return 0; }
            if (args.Length != 0) throw new ArgumentException("Unknown setup argument.");
            Speak("Installing Relay and its private offline AI. No account or key is required. Please wait.");
            Console.WriteLine("RELAY " + Version + " - Windows x64 installer");
            Console.WriteLine("Verifying and extracting the complete offline speech and AI runtime...");
            string baseDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Relay");
            Directory.CreateDirectory(baseDir);
            string target = Path.Combine(baseDir, "app-" + Version);
            if (Directory.Exists(target)) target += "-" + DateTime.UtcNow.ToString("yyyyMMddHHmmssfff");
            Extract(target);
            var register = new ProcessStartInfo(Path.Combine(target,"relay-cli.exe"), "--install") {
                WorkingDirectory=target, UseShellExecute=false, CreateNoWindow=true };
            using (Process proc=Process.Start(register))
            {
                if(!proc.WaitForExit(60000)) { proc.Kill(); throw new IOException("Shortcut registration timed out."); }
                if(proc.ExitCode!=0) throw new IOException("Shortcut registration failed.");
            }
            Speak("Relay installed successfully. Starting Relay now.");
            Console.WriteLine("Relay installed. Starting the assistant.");
            Process.Start(new ProcessStartInfo(Path.Combine(target,"relay.exe"), "--start") {
                WorkingDirectory=target, UseShellExecute=false, CreateNoWindow=true });
            return 0;
        }
        catch(Exception ex) {
            Console.Error.WriteLine("Relay setup failed: "+ex.Message);
            if(args.Length==0) { Speak("Relay setup failed. "+ex.Message); Console.WriteLine("Press Enter to close."); Console.ReadLine(); }
            return 1;
        }
    }
}

