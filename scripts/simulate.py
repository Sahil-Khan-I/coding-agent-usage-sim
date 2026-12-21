"""Generate an HTML and JSON report containing only synthetic data."""
import argparse
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from scripts import scan_usage
from tests.fixtures import build_fixture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=Path("synthetic-report"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        fake_home = Path(tmp)
        build_fixture(fake_home, datetime.now(scan_usage.LOCAL_TZ))
        with patch.object(Path, "home", return_value=fake_home), patch.dict(os.environ, {"APPDATA": ""}):
            report = scan_usage.generate_report()
    report.pop("submission", None)
    report["synthetic"] = True
    html = scan_usage.render_html(report).replace(
        "<body>", '<body><p style="padding:12px;text-align:center;font-weight:bold">Synthetic test data</p>', 1
    )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "coding-agent-report.html").write_text(html, encoding="utf-8")
    (args.out_dir / "coding-agent-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Generated synthetic report for {len(report['agents'])} agents in {args.out_dir}")


if __name__ == "__main__":
    main()
