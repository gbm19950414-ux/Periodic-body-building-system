import subprocess
import sys
from pathlib import Path

SCRIPTS = [
    "001_append_from_excel.py",
    "001.5_e1rm_export.py",
    "002_daily_report.py",
    "003_daily_eval_timeseries.py",
]

def run_script(script_path: Path):
    print(f"\n▶ Running: {script_path.name}")
    result = subprocess.run(
        [sys.executable, str(script_path)],
        capture_output=False,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Script failed: {script_path.name}")

def main():
    base_dir = Path(__file__).parent

    print("=== New workflow pipeline started ===")

    for script in SCRIPTS:
        script_path = base_dir / script
        if not script_path.exists():
            raise FileNotFoundError(f"Script not found: {script_path}")
        run_script(script_path)

    print("\n=== Pipeline finished successfully ===")

if __name__ == "__main__":
    main()