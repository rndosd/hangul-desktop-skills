"""Focused release tests: pure HWPX guards and per-PC configuration. No COM."""
from pathlib import Path
import subprocess, sys

ROOT=Path(__file__).resolve().parents[1]
SKILL=ROOT/'plugins/hancom-desktop/skills/hwpx'
commands=[
    [sys.executable,'-X','utf8','-B',str(ROOT/'tests/test_assembly_registration.py')],
    [sys.executable,'-X','utf8','-B',str(ROOT/'tests/test_section_assembly.py')],
    [sys.executable,'-X','utf8','-B',str(ROOT/'tests/test_basic_forms.py')],
    [sys.executable,'-X','utf8','-B',str(ROOT/'tests/test_configuration_pair.py')],
    [sys.executable,'-X','utf8','-B',str(ROOT/'tests/test_portable_font.py')],
    [sys.executable,'-X','utf8','-B','-W','ignore',str(ROOT/'tests/test_layout_rules.py')],
    [sys.executable,'-X','utf8','-B',str(ROOT/'tests/test_rich_table.py')],
    [sys.executable,'-X','utf8','-B',str(SKILL/'scripts/candidate_runtime.py'),str(ROOT/'tests/test_fill_batches.py')],
    [sys.executable,'-X','utf8','-B',str(ROOT/'tests/test_sections.py')],
    [sys.executable,'-X','utf8','-B',str(SKILL/'tests/test_common_task_entry.py')],
    [sys.executable,'-X','utf8','-B',str(SKILL/'scripts/candidate_runtime.py'),str(SKILL/'tests/test_source_swap.py')],
    [sys.executable,'-X','utf8','-B',str(SKILL/'scripts/candidate_runtime.py'),str(SKILL/'scripts/test_safe_replace.py')],
    [sys.executable,'-X','utf8','-B',str(SKILL.parent/'hwpx-windows-finalize/scripts/test_hancom_completion_gate.py')],
    [sys.executable,'-X','utf8','-B',str(SKILL.parent/'hwpx-windows-finalize/scripts/test_native_assembly.py')],
    [sys.executable,'-X','utf8','-B',str(SKILL.parent/'hwpx-windows-finalize/scripts/test_native_rerun.py')],
]
for argv in commands:
    result=subprocess.run(argv,cwd=ROOT)
    if result.returncode:raise SystemExit(result.returncode)
