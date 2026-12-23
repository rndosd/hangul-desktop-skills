"""Run each HWPX test script in an isolated Python process."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / 'plugins/hancom-desktop/skills'
H = SKILLS / 'hwpx'
F = SKILLS / 'hwpx-windows-finalize'
DIRECTORIES = (ROOT / 'tests', H / 'scripts', H / 'tests', F / 'scripts')


def run(test):
    with TemporaryDirectory() as temp:
        cmd = [sys.executable, '-X', 'utf8', '-B']
        if test.name in {'test_format_check.py', 'test_fill_batches.py', 'test_source_swap.py', 'test_last_year.py',
                         'test_text_batch.py', 'test_swap_structure.py', 'test_safe_replace.py'}:
            cmd.append(H / 'scripts/candidate_runtime.py')
        cmd.append(test)
        if test.name == 'test_audit_hwpx_linebreaks.py':
            cmd.extend(['--work-dir', Path(temp) / 'audit'])
        # An empty home keeps an installed copy of the skill from standing in for this one.
        home = Path(temp) / 'home'
        home.mkdir()
        env = dict(os.environ, USERPROFILE=str(home), HOME=str(home), CODEX_HOME=str(home / '.codex'))
        return subprocess.run(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding='utf-8', errors='replace')


def main():
    tests = sorted(test for directory in DIRECTORIES for test in directory.glob('test_*.py') if test.is_file())
    if not tests:
        sys.exit('No test scripts found')
    failures = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        for test, result in zip(tests, pool.map(run, tests)):
            if result.returncode:
                failures += 1
                print(f'{test.relative_to(ROOT)} (exit {result.returncode})', result.stdout, sep='\n', flush=True)
    print(f'{len(tests) - failures}/{len(tests)} test scripts passed')
    return int(bool(failures))


if __name__ == '__main__':
    sys.exit(main())
