using System;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Diagnostics;
using System.Speech.Synthesis;

internal static class RelaySetup
{
    private const string Version = "__PACKAGE_VERSION__";
    private static void Speak(string text)
    {
        try { using (var s = new SpeechSynthesizer()) { s.Speak(text); } } catch {}
    }
    private static void Extract(string target)
    {
        if (Directory.Exists(target) || File.Exists(target))
            throw new IOException("The destination already exists: " + target);
        Directory.CreateDirectory(target);
        string root = Path.GetFullPath(target).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        using (Stream blob = Assembly.GetExecutingAssembly().GetManifestResourceStream("relay.payload.zip"))
        using (var zip = new ZipArchive(blob, ZipArchiveMode.Read))
        {
            foreach (ZipArchiveEntry entry in zip.Entries)
            {
                string dest = Path.GetFullPath(Path.Combine(root, entry.FullName));
                if (!dest.StartsWith(root, StringComparison.OrdinalIgnoreCase))
                    throw new IOException("Invalid package entry.");
                if (String.IsNullOrEmpty(entry.Name)) { Directory.CreateDirectory(dest); continue; }
                Directory.CreateDirectory(Path.GetDirectoryName(dest));
                using (Stream input = entry.Open())
                using (FileStream output = new FileStream(dest, FileMode.CreateNew, FileAccess.Write))
                    input.CopyTo(output);
            }
        }
        foreach (string f in new[] {"relay.exe", "relay-cli.exe", "_internal\\python312.dll", "models\\piper\\en_US-ljspeech-medium.onnx"})
            if (!File.Exists(Path.Combine(root, f))) throw new IOException("Package is incomplete: " + f);
    }
    private static int Main(string[] args)
    {
        try
        {
            Console.Title = "Relay Setup " + Version;
            if (args.Length == 2 && args[0] == "--extract-to")
            {
                Extract(Path.GetFullPath(args[1]));
                Console.WriteLine("EXTRACTION_OK");
                return 0;
            }
            if (args.Length != 0) throw new ArgumentException("Unknown setup argument.");
            Console.WriteLine("RELAY " + Version + " - Windows x64 installer");
            Console.WriteLine("Extracting Relay, including the offline speech models...");
            Speak("Installing Relay. Please wait.");
            string baseDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Relay");
            Directory.CreateDirectory(baseDir);
            string target = Path.Combine(baseDir, "app-" + Version);
            if (Directory.Exists(target))
                target += "-" + DateTime.UtcNow.ToString("yyyyMMddHHmmssfff");
            Extract(target);
            string cli = Path.Combine(target,"relay-cli.exe");
            var start = new ProcessStartInfo(cli, "--install") { WorkingDirectory = target, UseShellExecute = false, CreateNoWindow = true };
            using (Process proc = Process.Start(start))
            {
                if (!proc.WaitForExit(60000)) { proc.Kill(); throw new IOException("Shortcut registration timed out."); }
                if (proc.ExitCode != 0) throw new IOException("Shortcut registration failed; exit " + proc.ExitCode);
            }
            Console.WriteLine("Relay installed successfully. Press Ctrl+Alt+R to start Relay.");
            Speak("Relay installed successfully. Press Control Alt R to start Relay.");
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine("Relay setup failed: " + ex.Message);
            if (args.Length == 0) { Speak("Relay setup failed. Please contact support."); Console.WriteLine("Press Enter to close."); Console.ReadLine(); }
            return 1;
        }
    }
}

