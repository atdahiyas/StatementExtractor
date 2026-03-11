import tkinter as tk
from tkinter import filedialog, messagebox
import subprocess
from pathlib import Path

ROOT = Path("/Users/Code/Desktop/PythonProject")
SCRIPT = ROOT / "extract_statements.py"
OUTPUT_DIR = ROOT / "outputs"
PYTHON = ROOT / ".venv" / "bin" / "python"


def run_extractor() -> None:
    files = filedialog.askopenfilenames(
        title="Select statements",
        filetypes=[("Statements", "*.pdf *.csv *.xlsx *.xls")],
    )
    if not files:
        return
    try:
        OUTPUT_DIR.mkdir(exist_ok=True)
        cmd = [str(PYTHON), str(SCRIPT), *files, "--output-dir", str(OUTPUT_DIR)]
        subprocess.run(cmd, check=True)
        messagebox.showinfo("Done", f"Output saved to {OUTPUT_DIR}")
    except Exception as exc:
        messagebox.showerror("Error", str(exc))


root = tk.Tk()
root.title("Statement Extractor")
root.geometry("360x140")

btn = tk.Button(root, text="Select Statements and Run", command=run_extractor, padx=20, pady=12)
btn.pack(padx=20, pady=30)

root.mainloop()
