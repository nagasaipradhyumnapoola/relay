"""Small palette-attached settings dialog. No setup wizard or separate tab."""
from __future__ import annotations


def open_settings(root, save, current="local"):
    import tkinter as tk
    from tkinter import ttk
    from relay.llm.settings import PROVIDERS

    existing = getattr(root, "_relay_settings", None)
    if existing is not None and existing.winfo_exists():
        existing.lift()
        existing.focus_force()
        return
    panel = tk.Toplevel(root)
    root._relay_settings = panel
    panel.title("Relay Settings")
    panel.transient(root)
    panel.resizable(False, False)
    panel.attributes("-topmost", True)
    panel.protocol("WM_DELETE_WINDOW", panel.destroy)
    panel.bind("<Escape>", lambda _e: panel.destroy())
    body = ttk.Frame(panel, padding=14)
    body.grid(sticky="nsew")
    local = "Built-in (offline)"
    provider = tk.StringVar(value=current if current in PROVIDERS else local)
    ttk.Label(body, text="AI provider").grid(row=0, column=0, sticky="w")
    choice = ttk.Combobox(body, state="readonly", textvariable=provider, width=30,
                          values=(local, *PROVIDERS.keys()))
    choice.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(2, 8))
    key = tk.StringVar()
    url = tk.StringVar()
    model = tk.StringVar()
    key_label = ttk.Label(body, text="API key")
    key_entry = ttk.Entry(body, textvariable=key, show="•", width=32)
    url_label = ttk.Label(body, text="API base URL")
    url_entry = ttk.Entry(body, textvariable=url, width=32)
    model_label = ttk.Label(body, text="Model")
    model_entry = ttk.Entry(body, textvariable=model, width=32)
    status = tk.StringVar(value="No key needed for built-in AI.")
    status_label = ttk.Label(body, textvariable=status, wraplength=285)
    status_label.grid(row=9, column=0, columnspan=2, sticky="w", pady=(6, 5))

    def layout(_event=None):
        for widget in (key_label, key_entry, url_label, url_entry, model_label, model_entry):
            widget.grid_remove()
        if provider.get() != local:
            key_label.grid(row=2, column=0, sticky="w")
            key_entry.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(2, 6))
            if provider.get() == "Custom":
                url_label.grid(row=4, column=0, sticky="w")
                url_entry.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(2, 6))
                model_label.grid(row=6, column=0, sticky="w")
                model_entry.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(2, 6))
            status.set("External provider: requests leave your PC.")
        else:
            key.set("")
            status.set("No key needed for built-in AI.")
        panel.update_idletasks()
        x = min(max(0, root.winfo_rootx() + root.winfo_width() - panel.winfo_reqwidth()),
                panel.winfo_screenwidth() - panel.winfo_reqwidth())
        y = min(root.winfo_rooty() + root.winfo_height() + 5,
                panel.winfo_screenheight() - panel.winfo_reqheight())
        panel.geometry(f"+{x}+{max(0,y)}")

    def submit():
        name = "local" if provider.get() == local else provider.get()
        ok, message = save(name, key.get(), url.get(), model.get())
        status.set(message)
        if ok:
            key.set("")
            panel.after(850, panel.destroy)

    ttk.Button(body, text="Save", command=submit).grid(row=10, column=0, sticky="ew", padx=(0, 5))
    ttk.Button(body, text="Close", command=panel.destroy).grid(row=10, column=1, sticky="ew")
    body.columnconfigure(0, weight=1)
    body.columnconfigure(1, weight=1)
    panel.bind("<Return>", lambda _e: submit())
    choice.bind("<<ComboboxSelected>>", layout)
    layout()
    panel.lift()
    panel.focus_force()
    choice.focus_set()
