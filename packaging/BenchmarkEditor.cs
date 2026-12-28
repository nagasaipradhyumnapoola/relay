using System;
using System.IO;
using System.Text;
using System.Windows.Forms;
using System.Drawing;

// A disposable native Windows application. Its output file is an independent
// oracle of what the actual focused control receives. It knows nothing about
// Relay's model, plans or receipts, and never receives the expected text.
static class BenchmarkEditor {
    [STAThread]
    static void Main(string[] args) {
        if (args.Length != 1) return;
        string output = Path.GetFullPath(args[0]);
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        var form = new Form { Text = "Relay benchmark editor", Width=620, Height=420,
                              StartPosition=FormStartPosition.CenterScreen };
        var box = new TextBox { AccessibleName="Document text", Multiline=true, Dock=DockStyle.Fill,
                                Font=new Font("Segoe UI", 16), TabIndex=0 };
        File.WriteAllText(output, "", new UTF8Encoding(false));
        box.TextChanged += (sender, eventArgs) => File.WriteAllText(output, box.Text, new UTF8Encoding(false));
        form.Controls.Add(box);
        form.Shown += (sender,eventArgs) => box.Focus();
        form.Activated += (sender,eventArgs) => box.Focus();
        Application.Run(form);
    }
}
