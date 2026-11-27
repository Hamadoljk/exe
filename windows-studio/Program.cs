using System.Drawing;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Q8RozStudio;

internal static class Program
{
    [STAThread]
    private static void Main()
    {
        ApplicationConfiguration.Initialize();
        Application.Run(new StudioWindow());
    }
}

internal sealed class StudioWindow : Form
{
    private static readonly Uri Studio = new("https://loishere.up.railway.app/");
    private readonly WebView2 web = new();
    private readonly Panel overlay = new();
    private readonly Label title = new();
    private readonly Label detail = new();
    private readonly Button retry = new();
    private bool initializing;
    private byte[]? dashboard;

    internal StudioWindow()
    {
        Text = "Q8 ROZ | GPT- V16 • DEMO STUDIO";
        StartPosition = FormStartPosition.CenterScreen;
        WindowState = FormWindowState.Maximized;
        MinimumSize = new Size(850, 550);
        BackColor = Color.FromArgb(8, 8, 16);
        ForeColor = Color.FromArgb(248, 244, 239);
        Font = new Font("Segoe UI", 11);
        web.Dock = DockStyle.Fill;
        web.DefaultBackgroundColor = BackColor;
        Controls.Add(web);

        overlay.Dock = DockStyle.Fill;
        overlay.BackColor = BackColor;
        var center = new TableLayoutPanel
        {
            Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 5,
            Padding = new Padding(28), BackColor = BackColor
        };
        center.RowStyles.Add(new RowStyle(SizeType.Percent, 40));
        center.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        center.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        center.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        center.RowStyles.Add(new RowStyle(SizeType.Percent, 60));
        title.Text = "Q8 ROZ • GPT- V16";
        title.AutoSize = true;
        title.Font = new Font("Segoe UI", 26, FontStyle.Bold);
        title.ForeColor = Color.FromArgb(103, 228, 214);
        title.Anchor = AnchorStyles.None;
        detail.AutoSize = true;
        detail.MaximumSize = new Size(650, 0);
        detail.TextAlign = ContentAlignment.MiddleCenter;
        detail.Anchor = AnchorStyles.None;
        detail.Margin = new Padding(0, 20, 0, 20);
        detail.Text = "جاري الاتصال بخادم Railway…";
        retry.Text = "إعادة المحاولة / Retry";
        retry.AutoSize = true;
        retry.Padding = new Padding(15, 8, 15, 8);
        retry.Anchor = AnchorStyles.None;
        retry.FlatStyle = FlatStyle.Flat;
        retry.BackColor = Color.FromArgb(20, 38, 43);
        retry.ForeColor = ForeColor;
        retry.Visible = false;
        retry.Click += async (_, _) => await ConnectAsync();
        center.Controls.Add(title, 0, 1);
        center.Controls.Add(detail, 0, 2);
        center.Controls.Add(retry, 0, 3);
        overlay.Controls.Add(center);
        Controls.Add(overlay);
        overlay.BringToFront();
        Shown += async (_, _) => await ConnectAsync();
    }

    private static bool Allowed(string raw)
    {
        return Uri.TryCreate(raw, UriKind.Absolute, out var target)
            && target.Scheme == Uri.UriSchemeHttps
            && target.Host.Equals(Studio.Host, StringComparison.OrdinalIgnoreCase)
            && target.Port == Studio.Port && string.IsNullOrEmpty(target.UserInfo);
    }

    private void ShowStatus(string message, bool canRetry)
    {
        if (IsDisposed) return;
        detail.Text = message;
        retry.Visible = canRetry;
        overlay.Visible = true;
        overlay.BringToFront();
    }

    private async Task ConnectAsync()
    {
        if (initializing || IsDisposed) return;
        initializing = true;
        ShowStatus("جاري الاتصال بخادم Railway…", false);
        try
        {
            if (web.CoreWebView2 == null)
            {
                var path = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "Q8ROZ", "StudioWebViewV16");
                var env = await CoreWebView2Environment.CreateAsync(userDataFolder: path);
                await web.EnsureCoreWebView2Async(env);
                var core = web.CoreWebView2;
                using (var resource = typeof(StudioWindow).Assembly.GetManifestResourceStream("Q8RozStudio.Studio.html") ?? throw new InvalidOperationException("Missing bundled dashboard"))
                using (var buffer = new MemoryStream()) { resource.CopyTo(buffer); dashboard = buffer.ToArray(); }
                core.AddWebResourceRequestedFilter(Studio.AbsoluteUri, CoreWebView2WebResourceContext.Document);
                core.WebResourceRequested += (_, e) =>
                {
                    if (e.Request.Method == "GET" && e.Request.Uri == Studio.AbsoluteUri && dashboard != null)
                        e.Response = env.CreateWebResourceResponse(new MemoryStream(dashboard, false), 200, "OK", "Content-Type: text/html; charset=utf-8\r\nCache-Control: no-store");
                };
                core.Settings.AreDevToolsEnabled = false;
                core.Settings.AreDefaultContextMenusEnabled = false;
                core.Settings.IsStatusBarEnabled = false;
                core.Settings.IsBuiltInErrorPageEnabled = false;
                core.Settings.IsPasswordAutosaveEnabled = false;
                core.Settings.IsGeneralAutofillEnabled = false;
                core.NavigationStarting += (_, e) =>
                {
                    if (!Allowed(e.Uri)) e.Cancel = true;
                };
                core.NewWindowRequested += (_, e) =>
                {
                    e.Handled = true;
                    if (Allowed(e.Uri)) core.Navigate(e.Uri);
                };
                core.PermissionRequested += (_, e) =>
                {
                    e.State = CoreWebView2PermissionState.Deny;
                };
                core.NavigationCompleted += (_, e) =>
                {
                    if (e.IsSuccess) overlay.Visible = false;
                    else ShowStatus("تعذر تحميل الموقع. تحقق من الإنترنت وحالة Railway.\n" +
                                    "Unable to load the dashboard. " + e.WebErrorStatus, true);
                };
                core.ProcessFailed += (_, _) =>
                    ShowStatus("توقف محرك العرض. أغلق التطبيق وافتحه مرة أخرى.", false);
            }
            web.CoreWebView2.Navigate(Studio.AbsoluteUri);
        }
        catch (WebView2RuntimeNotFoundException)
        {
            ShowStatus("Microsoft Edge WebView2 Runtime مطلوب لتشغيل التطبيق.\n" +
                       "ثبته من موقع Microsoft الرسمي ثم اضغط إعادة المحاولة.", true);
        }
        catch (Exception ex)
        {
            ShowStatus("تعذر بدء محرك العرض / WebView initialization failed.\n" +
                       ex.GetType().Name, true);
        }
        finally { initializing = false; }
    }
}
