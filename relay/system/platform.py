"""Platform-selected native desktop observation and document source."""
import sys
if sys.platform=="darwin":
    from relay.macos.native import WindowInfo,foreground,list_windows,activate,document_text
else:
    from relay.system.windows import WindowInfo,foreground,list_windows,activate
    def document_text(limit=60000):
        from relay.perception.text import document_text as read
        return read(limit)
